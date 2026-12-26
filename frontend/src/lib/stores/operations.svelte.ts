import { get } from 'svelte/store';
import { api, getBaseUrl } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { siteConfig } from '$lib/config/site';
import { startedBy, type Outcome } from '$lib/operations/catalog';
import { onMutation, onRead, type MutationEvent } from '$lib/operations/events';
import { READERS, type ReaderName } from '$lib/operations/readers';
import { ACTIONS, FINAL_STATES, RESOURCE_TYPES, type Observation, type OperationAction, type OperationItem, type OperationState, type ResourceType, type Target } from '$lib/operations/types';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { setToastCover } from '$lib/stores/toast';

const STORAGE = 'afterglow_operations_v1';
const FIRST_POLL_MS = 2000;
const MAX_POLL_MS = 30_000;
/** An unanswered question is repeated less often, so that a service in trouble is not asked harder. */
const MAX_UNREADABLE_MS = 60_000;
/** Resources asked per round: a deletion of fifty volumes must not become fifty requests every few seconds. */
const READS_PER_ROUND = 5;
/** After this time the card says that it takes long; after the second one it stops looking. */
export const SLOW_AFTER_MS = 20 * 60_000;
export const WATCH_LIMIT_MS = 6 * 60 * 60_000;
/** Requests that follow each other this closely come from one action; no person confirms two dialogs so quickly. */
const SAME_ACTION_MS = 400;
/** A success message that appears this soon after a card would repeat it. */
const TOAST_COVER_MS = 1000;
/** Time for the dialog of the action to close, behind which the card may wait. */
const CARD_APPEARS_MS = 700;
const MAX_ENTRIES = 30;
const MAX_ITEMS = 200;
const MAX_NAMES = 2000;

export interface Operation {
	readonly id: string;
	readonly type: ResourceType;
	readonly action: OperationAction;
	readonly reader: ReaderName | null;
	readonly items: readonly OperationItem[];
	readonly startedAt: number;
	readonly finishedAt: number | null;
	/** Complete with the answer of the request; its card leaves sooner. */
	readonly instant: boolean;
	/** Steps that the service itself reports, by id. Empty when it reports none. */
	readonly steps: readonly string[];
	readonly step: string | null;
}
interface Entry extends Operation {
	readonly owner: string;
	/** Not stored: a stream belongs to the page that opened it. */
	readonly streaming: boolean;
	/** The page that opened the stream shows the same progress itself, so there is no card yet. */
	readonly attended: boolean;
	readonly nextAt: number;
	readonly wait: number;
	/** When the last request of the action was answered. */
	readonly joinedAt: number;
	/** Where the next round starts among the unfinished resources, so that all of them get their turn. */
	readonly cursor: number;
}

export interface StreamHandle {
	readonly id: string;
	update(change: { step?: string; percent?: number | null; resourceId?: string }): void;
	/** The service itself reported the end. */
	finish(observation: Observation): void;
	/** The page that showed the same progress has gone; from now on the card does. */
	release(): void;
	/** The stream broke before its end: from now on the provider is asked. */
	lose(): void;
}

const isFinal = (state: OperationState): boolean => FINAL_STATES.includes(state);
const open = (entry: Entry): boolean => entry.finishedAt === null;

function ownerKey(): string {
	const state = get(auth);
	return JSON.stringify([getBaseUrl(), state.sessionId, state.userId, state.identityDomainId, state.domainId, state.projectId]);
}
function available(): boolean {
	return !!get(auth).token && !!get(auth).projectId && get(authReady) && !get(projectSwitching) && !get(logoutInProgress);
}

/** Rebuilds a stored item field by field; anything unexpected in tab storage is dropped. */
function restoreItem(value: unknown): OperationItem | null {
	if (!value || typeof value !== 'object') return null;
	const raw = value as Record<string, unknown>;
	const target = raw.target as Record<string, unknown> | undefined;
	if (!target || typeof target.id !== 'string' || typeof raw.name !== 'string') return null;
	const state = raw.state as OperationState;
	if (![...FINAL_STATES, 'running', 'attention'].includes(state)) return null;
	const want = target.want && typeof target.want === 'object'
		? Object.fromEntries(Object.entries(target.want).filter(([, item]) => typeof item === 'string' || typeof item === 'number')) : undefined;
	const text = (key: string) => typeof raw[key] === 'string' ? raw[key] as string : null;
	return {
		target: { id: target.id, admin: target.admin === true, ...(typeof target.parent === 'string' ? { parent: target.parent } : {}), ...(want ? { want } : {}) },
		name: raw.name, state, status: text('status'), reason: text('reason') as OperationItem['reason'], detail: text('detail'), percent: null, readable: true,
	};
}
function restoreEntry(value: unknown): Entry | null {
	if (!value || typeof value !== 'object') return null;
	const raw = value as Record<string, unknown>;
	const reader = raw.reader ?? null;
	if (typeof raw.id !== 'string' || typeof raw.owner !== 'string' || typeof raw.startedAt !== 'number'
		|| !RESOURCE_TYPES.includes(raw.type as ResourceType) || !ACTIONS.includes(raw.action as OperationAction)
		|| (reader !== null && !Object.hasOwn(READERS, reader as string)) || !Array.isArray(raw.items)) return null;
	const items = raw.items.flatMap((item) => restoreItem(item) ?? []);
	if (!items.length || items.length !== raw.items.length) return null;
	const finishedAt = typeof raw.finishedAt === 'number' ? raw.finishedAt : null;
	return {
		id: raw.id, owner: raw.owner, type: raw.type as ResourceType, action: raw.action as OperationAction, reader: reader as ReaderName | null,
		items: finishedAt === null && reader === null ? items.map((item) => isFinal(item.state) ? item : { ...item, state: 'unknown', reason: 'lost' }) : items,
		startedAt: raw.startedAt, finishedAt: finishedAt ?? (reader === null ? Date.now() : null), instant: raw.instant === true,
		// The steps came from a stream that ended with the page; the provider only tells the state.
		steps: [], step: null, streaming: false, attended: false, nextAt: 0, wait: FIRST_POLL_MS, joinedAt: 0, cursor: 0,
	};
}

export function createOperations() {
	let entries = $state.raw<Entry[]>([]);
	let mounted = false;
	let restored = false;
	let signedIn = false;
	let shown = false;
	let coverUntil = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let reading: AbortController | null = null;
	let subscriptions: (() => void)[] = [];
	const names = new Map<string, string>();

	function save(): void {
		if (typeof sessionStorage === 'undefined') return;
		try {
			sessionStorage.setItem(STORAGE, JSON.stringify(entries.map(({ id, owner, type, action, reader, items, startedAt, finishedAt, instant }) =>
				({ id, owner, type, action, reader, items, startedAt, finishedAt, instant }))));
		} catch { /* The cards stay in memory when tab storage is off. */ }
	}
	function restore(): void {
		if (restored || typeof sessionStorage === 'undefined') return;
		restored = true;
		try {
			const saved: unknown = JSON.parse(sessionStorage.getItem(STORAGE) ?? '[]');
			if (!Array.isArray(saved)) return;
			const known = new Set(entries.map((entry) => entry.id));
			entries = [...saved.flatMap((value) => restoreEntry(value) ?? []).filter((entry) => !known.has(entry.id)), ...entries].slice(-MAX_ENTRIES);
		} catch { /* A broken value only loses the cards. */ }
	}

	const mine = (): Entry[] => {
		if (!available()) return [];
		const owner = ownerKey();
		return entries.filter((entry) => entry.owner === owner);
	};
	const watched = (): Entry[] => mine().filter((entry) => open(entry) && !entry.streaming && entry.reader);

	function put(entry: Entry): void {
		const items = entry.items;
		const finished = !entry.streaming && items.every((item) => isFinal(item.state));
		const next = { ...entry, finishedAt: finished ? entry.finishedAt ?? Date.now() : null };
		entries = entries.some((other) => other.id === next.id) ? entries.map((other) => other.id === next.id ? next : other)
			: trim([...entries, next]);
		save();
	}
	/** Over the limit the oldest finished operations go first; failures and running work stay as long as possible. */
	function trim(list: Entry[]): Entry[] {
		const excess = list.length - MAX_ENTRIES;
		if (excess <= 0) return list;
		const weight = (entry: Entry) => open(entry) ? 2 : entry.items.some((item) => item.state === 'failed') ? 1 : 0;
		const drop = new Set(list.map((entry, index) => ({ entry, index })).sort((a, b) => weight(a.entry) - weight(b.entry) || a.index - b.index)
			.slice(0, excess).map(({ entry }) => entry.id));
		return list.filter((entry) => !drop.has(entry.id));
	}

	function stop(): void {
		clearTimeout(timer);
		timer = undefined;
		reading?.abort();
		reading = null;
	}
	const hidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden';
	function schedule(): void {
		clearTimeout(timer);
		timer = undefined;
		if (!mounted || reading || hidden()) return;
		const waiting = watched();
		if (!waiting.length) return;
		timer = setTimeout(() => void read(), Math.max(0, Math.min(...waiting.map((entry) => entry.nextAt)) - Date.now()));
	}

	async function read(): Promise<void> {
		if (!mounted || reading || hidden()) return;
		const { token, projectId } = get(auth);
		if (!token || !projectId) return;
		const controller = new AbortController();
		reading = controller;
		const now = Date.now();
		let budget = READS_PER_ROUND;
		await Promise.all(watched().filter((entry) => entry.nextAt <= now).map(async (entry) => {
			const waiting = entry.items.filter((item) => !isFinal(item.state));
			const from = entry.cursor % waiting.length;
			const chosen = [...waiting.slice(from), ...waiting.slice(0, from)].slice(0, budget);
			budget -= chosen.length;
			if (!chosen.length) {
				entries = entries.map((other) => other.id === entry.id ? { ...other, nextAt: now + FIRST_POLL_MS } : other);
				return;
			}
			const answers = new Map(await Promise.all(chosen.map(async (item) =>
				[item, await observe(entry, item, token, projectId, controller.signal)] as const)));
			if (controller.signal.aborted) return;
			const current = entries.find((other) => other.id === entry.id);
			if (!current || !open(current)) return;
			const read = [...answers.values()];
			const moved = [...answers].some(([before, after]) => before.status !== after.status || before.state !== after.state);
			const longest = read.some((item) => item.readable) ? MAX_POLL_MS : MAX_UNREADABLE_MS;
			const wait = moved ? FIRST_POLL_MS : Math.min(current.wait * 1.5, longest);
			const pause = waiting.length > chosen.length ? FIRST_POLL_MS : read.every((item) => item.state === 'attention') ? MAX_POLL_MS : wait;
			put({ ...current, items: current.items.map((item) => answers.get(item) ?? item), wait, nextAt: Date.now() + pause, cursor: entry.cursor + chosen.length });
		}));
		if (controller.signal.aborted) return;
		reading = null;
		schedule();
	}
	async function observe(entry: Entry, item: OperationItem, token: string, projectId: string, signal: AbortSignal): Promise<OperationItem> {
		const now = Date.now();
		const target: Target = { ...item.target };
		let answer: Observation | null = null;
		try {
			answer = await READERS[entry.reader!]({
				action: entry.action, target, name: item.name, startedAt: entry.startedAt, now,
				get: (path) => api.get(path, token, projectId, { refresh: true, signal, suppressAuthRedirect: true }),
			});
		} catch (error) {
			// The tutorial has no provider behind most of its resources. Otherwise the last known state stays on the card.
			if (error instanceof ApiError && error.code === 'mockup.unsupported') answer = { state: 'accepted' };
		}
		const age = now - entry.startedAt;
		if (!answer || !isFinal(answer.state)) {
			if (age > WATCH_LIMIT_MS) return { ...item, target, readable: true, state: 'unknown', reason: 'lost' };
			if (answer?.state === 'running' && age > SLOW_AFTER_MS) answer = { ...answer, state: 'attention', reason: 'slow' };
		}
		if (!answer) return { ...item, target, readable: false };
		return { name: item.name, target, readable: true, status: null, reason: null, detail: null, percent: null, ...answer };
	}

	function learn(value: unknown): void {
		const groups = Array.isArray(value) ? [value] : value && typeof value === 'object' ? [[value], ...Object.values(value).filter(Array.isArray)] : [];
		for (const row of groups.flatMap((rows) => rows.slice(0, 500) as unknown[])) {
			if (!row || typeof row !== 'object') continue;
			const { id, name, floating_ip_address, access_to } = row as Record<string, unknown>;
			const label = [name, floating_ip_address, access_to].find((item) => typeof item === 'string' && item);
			if ((typeof id !== 'string' && typeof id !== 'number') || typeof label !== 'string') continue;
			names.delete(String(id));
			names.set(String(id), label);
		}
		for (const key of names.keys()) {
			if (names.size <= MAX_NAMES) break;
			names.delete(key);
		}
	}

	interface Begin { type: ResourceType; action: OperationAction; outcome: Outcome; items: { id: string; name?: string; target: Omit<Target, 'id'> }[] }
	function begin(started: Begin, sentAt: number, answeredAt: number): void {
		const reader = started.outcome === 'done' || started.outcome === 'accepted' ? null : started.outcome;
		const items: OperationItem[] = started.items.slice(0, MAX_ITEMS).map((item) => ({
			target: { ...item.target, id: item.id }, name: item.name || names.get(item.id) || item.id, readable: true,
			status: null, reason: null, detail: null, percent: null,
			state: reader ? 'running' : started.outcome as 'done' | 'accepted',
		}));
		const owner = ownerKey();
		const ids = new Set(items.map((item) => item.target.id).filter(Boolean));
		// What a person does next to the same resource replaces the older card about it.
		entries = entries.filter((entry) => entry.owner !== owner || entry.streaming || entry.type !== started.type
			|| !entry.items.every((item) => ids.has(item.target.id)));
		const group = entries.findLast((entry) => entry.owner === owner && !entry.streaming && entry.type === started.type
			&& entry.action === started.action && entry.reader === reader && sentAt - entry.joinedAt < SAME_ACTION_MS);
		if (group) {
			put({ ...group, items: [...group.items, ...items].slice(0, MAX_ITEMS), finishedAt: null, joinedAt: Math.max(group.joinedAt, answeredAt) });
		} else {
			put({
				id: crypto.randomUUID(), owner, type: started.type, action: started.action, reader, items, startedAt: sentAt, finishedAt: null,
				instant: !reader, steps: [], step: null, streaming: false, attended: false, wait: FIRST_POLL_MS, nextAt: answeredAt + FIRST_POLL_MS, joinedAt: answeredAt, cursor: 0,
			});
		}
		coverUntil = Date.now() + TOAST_COVER_MS;
		schedule();
	}

	function accept(event: MutationEvent): void {
		// A late answer to the previous account or project says nothing about the present one.
		if (!available() || (event.projectId !== undefined && event.projectId !== get(auth).projectId)) return;
		const started = startedBy(event);
		if (started) begin(started, event.sentAt, event.answeredAt);
	}

	/** Who is looking, or from where, changed: nothing of the old view may be asked or shown again. */
	function rescope(): void {
		stop();
		names.clear();
		coverUntil = 0;
		// A new array makes `list` re-evaluate the owner even when no entry changed.
		entries = [...entries];
		schedule();
	}
	function clear(): void {
		stop();
		names.clear();
		entries = [];
		save();
	}
	function remove(drop: (entry: Entry) => boolean): void {
		const next = entries.filter((entry) => !drop(entry));
		if (next.length === entries.length) return;
		entries = next;
		save();
		if (!watched().length) stop();
	}

	return {
		/** Only the current account's operations in the current project. */
		get list(): readonly Operation[] { void entries; return mine().filter((entry) => !entry.attended); },
		/** Follows a request that reports its own progress, such as the creation of an instance. */
		stream(started: { type: ResourceType; action: OperationAction; name: string; id?: string; admin?: boolean; reader?: ReaderName; steps?: readonly string[]; attended?: boolean }): StreamHandle {
			const id = crypto.randomUUID();
			const owner = ownerKey();
			const now = Date.now();
			if (available()) put({
				id, owner, type: started.type, action: started.action, reader: started.reader ?? null, startedAt: now, finishedAt: null, instant: false,
				items: [{ target: { id: started.id ?? '', admin: started.admin ?? false }, name: started.name, state: 'running', readable: true, status: null, reason: null, detail: null, percent: null }],
				steps: started.steps ?? [], step: started.steps?.[0] ?? null, streaming: true, attended: started.attended ?? false, wait: FIRST_POLL_MS, nextAt: now, joinedAt: 0, cursor: 0,
			});
			const change = (patch: (entry: Entry) => Partial<Entry>): void => {
				const entry = entries.find((other) => other.id === id);
				if (entry?.streaming) put({ ...entry, ...patch(entry) });
			};
			const only = (entry: Entry, patch: Partial<OperationItem>): OperationItem[] => entry.items.map((item) => ({ ...item, ...patch }));
			return {
				id,
				update: ({ step, percent, resourceId }) => change((entry) => ({
					step: step && entry.steps.includes(step) ? step : entry.step,
					items: only(entry, { ...(percent === undefined ? {} : { percent }), ...(resourceId ? { target: { ...entry.items[0].target, id: resourceId } } : {}) }),
				})),
				finish: (observation) => {
					change((entry) => ({ streaming: false, step: observation.state === 'done' ? entry.steps.at(-1) ?? null : entry.step, items: only(entry, { percent: null, ...observation }) }));
					if (observation.state === 'done') coverUntil = Date.now() + TOAST_COVER_MS;
				},
				release: () => {
					entries = entries.map((entry) => entry.id === id ? { ...entry, attended: false } : entry);
				},
				lose: () => {
					change((entry) => ({
						streaming: false, steps: [], step: null, nextAt: Date.now(),
						items: entry.reader ? only(entry, { percent: null, readable: false }) : only(entry, { state: 'unknown', reason: 'lost' }),
					}));
					schedule();
				},
			};
		},
		dismiss(id: string): void { remove((entry) => entry.id === id); },
		/** Failures stay until somebody has seen them and dismisses them. */
		clearFinished(): void {
			const owner = ownerKey();
			remove((entry) => entry.owner === owner && !open(entry) && !entry.items.some((item) => item.state === 'failed'));
		},
		refresh(id?: string): void {
			stop();
			entries = entries.map((entry) => !id || entry.id === id ? { ...entry, nextAt: 0, wait: FIRST_POLL_MS } : entry);
			schedule();
		},
		/** The dock tells whether its cards can be seen; a card behind a dialog does not replace a message. */
		setShown(value: boolean): void { shown = value; },
		mount(): () => void {
			if (mounted) return () => {};
			mounted = true;
			restore();
			subscriptions.push(onMutation(accept), onRead((value) => { if (available()) learn(value); }), setToastCover((show) => {
				if (Date.now() >= coverUntil) return false;
				coverUntil = 0;
				if (!shown) setTimeout(() => { if (!shown) show(); }, CARD_APPEARS_MS);
				return true;
			}));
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
			const visible = () => { if (hidden()) stop(); else schedule(); };
			document.addEventListener('visibilitychange', visible);
			subscriptions.push(() => document.removeEventListener('visibilitychange', visible));
			schedule();
			return () => {
				mounted = false;
				stop();
				for (const unsubscribe of subscriptions) unsubscribe();
				subscriptions = [];
			};
		},
	};
}

export const operations = createOperations();
