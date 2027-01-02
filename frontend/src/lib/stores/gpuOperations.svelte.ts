import { get } from 'svelte/store';
import { api, getBaseUrl } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { siteConfig } from '$lib/config/site';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import type { OwnGpuReservation, ResidentStatus, ResidentStatusResponse } from '$lib/types/gpuReservation';
import {
	BOOKING_STEPS, CREATE_STEPS, LINK_STEPS, residentStalled, residentStep, type OperationStep,
} from '$lib/utils/residentState';

const STORAGE = 'afterglow_gpu_operations_v1';
const POLL_MS = 4000;
/** Nothing moves without a person or the service being back: look less often. */
const SLOW_POLL_MS = 30_000;
const MAX_ENTRIES = 20;
/** A booking that starts later than this is finished for the card: it only says when it starts. */
export const BOOKING_WAIT_MS = 10 * 60_000;

/** `attention`: the server reports a blocker; keep watching for recovery. */
export type GpuOperationState = 'running' | 'attention' | 'done' | 'scheduled' | 'failed' | 'gone';

export interface GpuOperation {
	readonly id: string;
	readonly kind: 'create' | 'link' | 'booking';
	readonly name: string;
	readonly startedAt: number;
	readonly step: OperationStep;
	readonly state: GpuOperationState;
	readonly code: string | null;
	/** False when the last question to the server failed, so the shown step may be outdated. */
	readonly readable: boolean;
	readonly finishedAt: number | null;
	readonly residentId: string | null;
	readonly instanceId: string | null;
	readonly startsAt: string | null;
	readonly command: string | null;
	readonly vpnRequired: boolean;
}

interface Entry extends GpuOperation { readonly owner: string }

const KINDS: readonly string[] = ['create', 'link', 'booking'];
const STATES: readonly string[] = ['running', 'attention', 'done', 'scheduled', 'failed', 'gone'];
const RESIDENT_STATUS = '/api/v1/gpu-reservations/resident-instances/status';

export function operationSteps(kind: GpuOperation['kind']): readonly OperationStep[] {
	return kind === 'booking' ? BOOKING_STEPS : kind === 'link' ? LINK_STEPS : CREATE_STEPS;
}

function ownerKey(): string {
	const state = get(auth);
	return JSON.stringify([getBaseUrl(), state.sessionId, state.userId, state.identityDomainId, state.domainId, state.projectId]);
}

function available(): boolean {
	return !!get(auth).token && !!get(auth).projectId && get(authReady) && !get(projectSwitching) && !get(logoutInProgress);
}

export function observeResident(row: ResidentStatus | undefined, now: number): Partial<Entry> {
	if (!row || row.status === 'removing') return { state: 'gone', finishedAt: now, code: null };
	const step = residentStep(row.phase, Boolean(row.management && row.management !== 'managed'));
	const base = { step, code: row.last_error_code ?? null, instanceId: row.instance_id ?? null };
	if (row.status === 'ready') return { ...base, step: 'ready', state: 'done', code: null, finishedAt: now };
	if (row.status === 'error') return { ...base, state: 'failed', finishedAt: now };
	return { ...base, state: residentStalled(row, now) || row.check.state === 'stale' ? 'attention' : 'running' };
}

export function observeBooking(row: OwnGpuReservation, now: number): Partial<Entry> {
	const base = {
		code: row.last_error_code, startsAt: row.starts_at, instanceId: row.mode === 'on_demand' ? row.instance_id : null,
		command: row.access?.command ?? null, vpnRequired: row.vpn_required,
	};
	const done = { ...base, finishedAt: now };
	if (row.status === 'failed') return { ...done, state: 'failed' };
	if (['cancelled', 'completed', 'closed'].includes(row.status)) return { ...done, code: null, state: 'gone' };
	if (row.status === 'active' && row.access?.command) return { ...done, code: null, step: 'ready', state: 'done' };
	const wait = Date.parse(row.starts_at) - now;
	if (wait > BOOKING_WAIT_MS) return { ...done, step: 'waiting', state: 'scheduled' };
	if (wait > 0) return { ...base, step: 'waiting', state: 'running' };
	return { ...base, step: 'preparing', state: row.last_error_code ? 'attention' : 'running' };
}

/** Rebuilds a stored entry field by field; anything unexpected in tab storage is dropped. */
function restoreEntry(value: unknown): Entry | null {
	if (!value || typeof value !== 'object') return null;
	const raw = value as Record<string, unknown>;
	const text = (key: string): string | null => typeof raw[key] === 'string' ? raw[key] as string : null;
	const id = text('id');
	const owner = text('owner');
	const kind = text('kind');
	const state = text('state');
	const step = text('step');
	if (!id || !owner || !kind || !KINDS.includes(kind) || !state || !STATES.includes(state) || typeof raw.startedAt !== 'number') return null;
	const steps = operationSteps(kind as Entry['kind']);
	if (!step || !steps.includes(step as OperationStep)) return null;
	return {
		id, owner, kind: kind as Entry['kind'], state: state as GpuOperationState, step: step as OperationStep,
		name: text('name') ?? '', startedAt: raw.startedAt, code: text('code'), readable: true,
		finishedAt: typeof raw.finishedAt === 'number' ? raw.finishedAt : null,
		residentId: text('residentId'), instanceId: text('instanceId'), startsAt: text('startsAt'), command: text('command'),
		vpnRequired: raw.vpnRequired === true,
	};
}

export function createGpuOperations() {
	let entries = $state.raw<Entry[]>([]);
	let holders = $state(0);
	let mounted = false;
	let restored = false;
	let signedIn = false;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let reading: AbortController | null = null;
	let subscriptions: (() => void)[] = [];

	function save(): void {
		if (typeof sessionStorage === 'undefined') return;
		try {
			sessionStorage.setItem(STORAGE, JSON.stringify(entries));
		} catch { /* The cards stay in memory when tab storage is off. */ }
	}

	function restore(): void {
		if (restored || typeof sessionStorage === 'undefined') return;
		restored = true;
		try {
			const saved: unknown = JSON.parse(sessionStorage.getItem(STORAGE) ?? '[]');
			if (!Array.isArray(saved)) return;
			const known = new Set(entries.map((entry) => entry.id));
			entries = [...entries, ...saved.flatMap((value) => restoreEntry(value) ?? []).filter((entry) => !known.has(entry.id))].slice(-MAX_ENTRIES);
		} catch { /* A broken value only loses the cards. */ }
	}

	const mine = (): Entry[] => {
		if (!available()) return [];
		const owner = ownerKey();
		return entries.filter((entry) => entry.owner === owner);
	};
	const pending = (): Entry[] => mine().filter((entry) => entry.finishedAt === null);

	function apply(id: string, patch: Partial<Entry>): void {
		entries = entries.map((entry) => entry.id === id && entry.finishedAt === null ? { ...entry, readable: true, ...patch } : entry);
	}

	function stop(): void {
		clearTimeout(timer);
		timer = undefined;
		reading?.abort();
		reading = null;
	}

	/** When a booking that is still far off has to be watched again, or null. */
	const wakeAt = (entry: Entry): number | null =>
		entry.kind === 'booking' && entry.state === 'scheduled' && entry.startsAt ? Date.parse(entry.startsAt) - BOOKING_WAIT_MS : null;

	/** A booking made ahead of time is finished business only until its start comes near. */
	function wake(now: number): void {
		const owner = mine();
		const due = new Set(owner.filter((entry) => { const at = wakeAt(entry); return at !== null && at <= now; }).map((entry) => entry.id));
		if (due.size) entries = entries.map((entry) => due.has(entry.id) ? { ...entry, state: 'running', finishedAt: null } : entry);
	}

	function schedule(delay?: number): void {
		clearTimeout(timer);
		timer = undefined;
		if (mounted) wake(Date.now());
		const waiting = mounted ? pending() : [];
		if (!waiting.length) {
			const next = mounted ? Math.min(...mine().flatMap((entry) => wakeAt(entry) ?? [])) : Infinity;
			if (Number.isFinite(next)) timer = setTimeout(() => schedule(0), Math.max(0, next - Date.now()));
			return;
		}
		const slow = waiting.every((entry) => entry.state === 'attention' || entry.step === 'waiting' || !entry.readable);
		timer = setTimeout(() => void read(), delay ?? (slow ? SLOW_POLL_MS : POLL_MS));
	}

	async function read(): Promise<void> {
		if (!mounted || reading) return;
		wake(Date.now());
		const waiting = pending();
		if (!waiting.length) return schedule();
		const { token, projectId } = get(auth);
		if (!token || !projectId) return;
		const controller = new AbortController();
		reading = controller;
		const options = { refresh: true, signal: controller.signal };
		const instances = waiting.filter((entry) => entry.kind !== 'booking');
		const bookings = waiting.filter((entry) => entry.kind === 'booking');
		await Promise.all([
			(async () => {
				if (!instances.length) return;
				try {
					const answer = await api.get<ResidentStatusResponse>(RESIDENT_STATUS, token, projectId, options);
					if (controller.signal.aborted) return;
					const now = Date.now();
					for (const entry of instances) apply(entry.id, observeResident(answer.residents.find((row) => row.resident_id === entry.id), now));
				} catch {
					if (!controller.signal.aborted) for (const entry of instances) apply(entry.id, { readable: false });
				}
			})(),
			...bookings.map(async (entry) => {
				try {
					const row = await api.get<OwnGpuReservation>(`/api/v1/gpu-reservations/${encodeURIComponent(entry.id)}`, token, projectId, options);
					if (!controller.signal.aborted) apply(entry.id, observeBooking(row, Date.now()));
				} catch (caught) {
					if (controller.signal.aborted) return;
					apply(entry.id, caught instanceof ApiError && caught.status === 404
						? { state: 'gone', finishedAt: Date.now() } : { readable: false });
				}
			}),
		]);
		if (controller.signal.aborted) return;
		reading = null;
		save();
		schedule();
	}

	/** Who is looking, or from where, changed: nothing of the old view may be asked or shown again. */
	function rescope(): void {
		stop();
		// A new array makes `list` re-evaluate the owner even when no entry changed.
		entries = [...entries];
		schedule(0);
	}

	function clear(): void {
		stop();
		entries = [];
		save();
	}

	return {
		/** Only the current account's operations in the current project. */
		get list(): readonly GpuOperation[] { void entries; return mine(); },
		find(id: string): GpuOperation | null { void entries; return mine().find((entry) => entry.id === id) ?? null; },
		/** True while a wizard shows the same progress itself; the small cards must not cover its footer. */
		get held(): boolean { return holders > 0; },
		hold(): () => void {
			holders += 1;
			let held = true;
			return () => { if (held) holders -= 1; held = false; };
		},
		/** Call only after the server accepted the request. */
		track(operation: Pick<GpuOperation, 'id' | 'kind' | 'name'> & Partial<Pick<GpuOperation, 'residentId' | 'startsAt'>>): void {
			if (!available()) return;
			const entry: Entry = {
				residentId: null, startsAt: null, ...operation, owner: ownerKey(), startedAt: Date.now(),
				step: operationSteps(operation.kind)[0], state: 'running', code: null, readable: true, finishedAt: null,
				instanceId: null, command: null, vpnRequired: false,
			};
			entries = [...entries.filter((other) => other.id !== entry.id), entry].slice(-MAX_ENTRIES);
			save();
			stop();
			schedule(0);
		},
		dismiss(id: string): void {
			entries = entries.filter((entry) => entry.id !== id);
			save();
			if (!pending().length) stop();
		},
		refresh(): void { stop(); schedule(0); },
		mount(): () => void {
			if (mounted) return () => {};
			mounted = true;
			restore();
			const watch = (subscribe: (run: () => void) => () => void): void => {
				let first = true;
				subscriptions.push(subscribe(() => { if (first) first = false; else rescope(); }));
			};
			let owner = ownerKey();
			subscriptions.push(auth.subscribe((state) => {
				if (state.token) signedIn = true;
				// Before the session is restored there is no token yet; that is not a sign-out.
				else if (signedIn || get(authReady)) { signedIn = false; owner = ownerKey(); clear(); return; }
				const next = ownerKey();
				if (next === owner) return; // A rotated token keeps the same view.
				owner = next;
				rescope();
			}));
			watch((run) => authReady.subscribe(run));
			watch((run) => projectSwitching.subscribe(run));
			watch((run) => logoutInProgress.subscribe(run));
			let base = getBaseUrl();
			subscriptions.push(siteConfig.subscribe(() => {
				if (getBaseUrl() === base) return;
				base = getBaseUrl();
				owner = ownerKey();
				rescope();
			}));
			schedule(0);
			return () => {
				mounted = false;
				stop();
				for (const unsubscribe of subscriptions) unsubscribe();
				subscriptions = [];
			};
		},
	};
}

export const gpuOperations = createGpuOperations();
