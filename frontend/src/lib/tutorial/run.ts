import { get, writable } from 'svelte/store';
import { auth } from '$lib/stores/auth';
import { sessionScopeKey } from '$lib/utils/authSession';
import { fillNameFields, suggestName } from './naming';
import { createdKind, readCreated, readStates, removedResource, type CreatedResource, type ResourceKind } from './resources';
import { setTourRequestObserver } from './requestObserver';
import type { TourId } from './tours';

/**
 * Record of one tutorial run on real resources. It only watches answers to requests the page sends because the
 * person clicked: what was created, its state, and what was deleted. It keeps identifiers, names and states, never
 * secrets, and it sends nothing.
 */
export interface RealRun {
	tourId: TourId;
	/** Exact session scope (login, person, domain, project). Another scope never sees this run. */
	owner: string;
	project: string | null;
	resources: CreatedResource[];
	/** The `tutorial-` name this run puts into empty name fields. */
	suggestedName: string;
	/** The page was reloaded: page state that marked a created row is gone. */
	resumed: boolean;
}

export interface RunSummary {
	tourId: TourId;
	owner: string;
	project: string | null;
	resources: CreatedResource[];
	/** The window became too narrow to go on after a reload. */
	narrow?: boolean;
}

export type CreateFailure = { kind: ResourceKind; at: number; detail: string };

export const realRun = writable<RealRun | null>(null);
/** What the finished run leaves behind, shown until the person closes it. */
export const runSummary = writable<RunSummary | null>(null);

const RUN_KEY = 'afterglow_tour_run';
const SUMMARY_KEY = 'afterglow_tour_summary';
const pending = new Map<ResourceKind, number>();
let failure: CreateFailure | null = null;
let stopNaming: (() => void) | null = null;
const listeners = new Set<() => void>();

function store(key: string, value: unknown): void {
	try {
		if (value === null) sessionStorage.removeItem(key);
		else sessionStorage.setItem(key, JSON.stringify(value));
	} catch { /* the run still works; it cannot survive a reload */ }
}

function load<T extends { owner: string }>(key: string): T | null {
	try {
		const value = JSON.parse(sessionStorage.getItem(key) ?? 'null') as T | null;
		if (value && value.owner === currentOwner()) return value;
	} catch { /* damaged record */ }
	return null;
}

export function currentOwner(): string {
	return sessionScopeKey(get(auth));
}

export function onRunChange(listener: () => void): () => void {
	listeners.add(listener);
	return () => { listeners.delete(listener); };
}

function changed(): void {
	for (const listener of [...listeners]) listener();
}

function update(change: (resources: CreatedResource[]) => CreatedResource[]): void {
	realRun.update((run) => {
		if (!run) return run;
		const next = { ...run, resources: change(run.resources) };
		store(RUN_KEY, next);
		return next;
	});
	changed();
}

const same = (a: CreatedResource, kind: ResourceKind, id: string) => a.kind === kind && a.id === id;

export function recordCreated(resource: CreatedResource): void {
	update((rows) => rows.some((row) => same(row, resource.kind, resource.id))
		? rows.map((row) => same(row, resource.kind, resource.id) ? { ...row, status: resource.status ?? row.status } : row)
		: [...rows, resource]);
}

export function liveResource(kind: ResourceKind): CreatedResource | null {
	return get(realRun)?.resources.findLast((row) => row.kind === kind && !row.deleted) ?? null;
}

export function anyResource(kind: ResourceKind): boolean {
	return get(realRun)?.resources.some((row) => row.kind === kind) ?? false;
}

export function createPending(kind: ResourceKind): boolean {
	return (pending.get(kind) ?? 0) > 0;
}

export function createFailureSince(kind: ResourceKind, since: number): CreateFailure | null {
	return failure && failure.kind === kind && failure.at >= since ? failure : null;
}

function setPending(kind: ResourceKind, step: 1 | -1): void {
	pending.set(kind, Math.max(0, (pending.get(kind) ?? 0) + step));
	changed();
}

/** Creation that reports its progress as an event stream (instances, k3s clusters). */
async function followStream(response: Response, kind: ResourceKind, request: unknown): Promise<string | null> {
	const reader = response.body?.getReader();
	if (!reader) return 'HTTP';
	const decoder = new TextDecoder();
	let buffer = '';
	let created = false;
	let failed: string | null = null;
	for (;;) {
		const { done, value } = await reader.read();
		if (done) break;
		buffer += decoder.decode(value, { stream: true });
		const lines = buffer.split('\n');
		buffer = lines.pop() ?? '';
		for (const line of lines) {
			if (!line.startsWith('data:')) continue;
			let message: Record<string, unknown>;
			try { message = JSON.parse(line.slice(5)) as Record<string, unknown>; } catch { continue; }
			const failedStep = message.step === 'failed' || message.step === 'error';
			if (failedStep) failed = String(message.error ?? message.message ?? '').slice(0, 200) || 'HTTP';
			// An answer without an id is progress only: a request value must not stand in for the server's id.
			const id = message.instance_id ?? message.cluster_id;
			if (id) {
				const resource = readCreated(kind, message, request);
				if (resource) { created = true; recordCreated({ ...resource, status: null }); }
			}
		}
	}
	return created ? null : failed ?? 'HTTP';
}

function observeCreate(kind: ResourceKind, body: unknown): (response: Response | null) => void {
	let request: unknown = body;
	if (typeof body === 'string') { try { request = JSON.parse(body); } catch { /* not JSON */ } }
	const owner = get(realRun);
	setPending(kind, 1);
	return (response) => {
		const finish = (detail: string | null) => {
			if (get(realRun)?.owner === owner?.owner && detail) failure = { kind, at: Date.now(), detail };
			setPending(kind, -1);
		};
		if (!response) { finish('HTTP'); return; }
		if (!response.ok) { finish(`HTTP ${response.status}`); return; }
		const copy = response.clone();
		const stream = (copy.headers.get('content-type') ?? '').includes('event-stream');
		const read = stream
			? followStream(copy, kind, request)
			: copy.json().then((answer: unknown) => {
				const resource = readCreated(kind, answer, request);
				if (resource && get(realRun)) recordCreated(resource);
				return null;
			}).catch(() => {
				// Created, but the answer names nothing: use what the person asked for.
				const resource = readCreated(kind, null, request);
				if (resource && get(realRun)) recordCreated(resource);
				return null;
			});
		read.then(finish, () => finish('HTTP'));
	};
}

function observe({ method, path, body }: { method: string; path: string; body: unknown }) {
	const run = get(realRun);
	// A request of a scope that is already gone belongs to no run.
	if (!run || run.owner !== currentOwner()) return undefined;
	const kind = createdKind(method, path);
	if (kind) return observeCreate(kind, body);
	const removed = removedResource(method, path);
	if (removed) {
		return (response: Response | null) => {
			if (!response?.ok) return;
			update((rows) => rows.map((row) => same(row, removed.kind, removed.id) ? { ...row, deleted: true } : row));
		};
	}
	if (method !== 'GET' || !run.resources.some((row) => !row.deleted)) return undefined;
	return (response: Response | null) => {
		if (!response?.ok || !(response.headers.get('content-type') ?? '').includes('json')) return;
		const wanted = new Set(run.resources.filter((row) => !row.deleted).map((row) => row.id));
		void response.clone().json().then((answer: unknown) => {
			const states = readStates(answer, wanted);
			const rows = get(realRun)?.resources ?? [];
			if (!rows.some((row) => states.has(row.id) && states.get(row.id) !== row.status)) return;
			update((current) => current.map((row) => ({ ...row, status: states.get(row.id) ?? row.status })));
		}).catch(() => { /* the page shows the state itself */ });
	};
}

export function beginRun(tourId: TourId, resume: boolean): RealRun {
	const saved = resume ? load<RealRun>(RUN_KEY) : null;
	const run: RealRun = saved && saved.tourId === tourId
		? { ...saved, suggestedName: saved.suggestedName ?? suggestName(), resumed: true }
		: { tourId, owner: currentOwner(), project: get(auth).projectName, resources: [], suggestedName: suggestName(), resumed: false };
	pending.clear();
	failure = null;
	dismissSummary();
	realRun.set(run);
	store(RUN_KEY, run);
	setTourRequestObserver(observe);
	stopNaming?.();
	stopNaming = fillNameFields(run.suggestedName);
	return run;
}

/** Ends the record. With `list`, what was created and still exists is shown to the person. */
export function endRun({ list, always = false, narrow = false }: { list: boolean; always?: boolean; narrow?: boolean }): CreatedResource[] {
	const run = get(realRun);
	setTourRequestObserver(null);
	stopNaming?.();
	stopNaming = null;
	realRun.set(null);
	store(RUN_KEY, null);
	pending.clear();
	failure = null;
	if (!run) return [];
	const left = run.resources.filter((row) => !row.deleted);
	if (list && (left.length > 0 || always)) {
		const summary = { tourId: run.tourId, owner: run.owner, project: run.project, resources: run.resources, ...(narrow ? { narrow } : {}) };
		runSummary.set(summary);
		store(SUMMARY_KEY, summary);
	}
	return left;
}

export function hasSavedRun(tourId: TourId): boolean {
	return load<RealRun>(RUN_KEY)?.tourId === tourId;
}

/** After a reload: the closing list stays until the person closes it. */
export function restoreSummary(): void {
	if (get(runSummary) || get(realRun)) return;
	const saved = load<RunSummary>(SUMMARY_KEY);
	if (saved) runSummary.set(saved);
	else store(SUMMARY_KEY, null);
}

export function dismissSummary(): void {
	runSummary.set(null);
	store(SUMMARY_KEY, null);
}

export function forgetSavedRun(): void {
	store(RUN_KEY, null);
}
