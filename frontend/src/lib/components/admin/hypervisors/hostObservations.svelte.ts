import { api } from '$lib/api/client';
import { auth, authReady, projectSwitching } from '$lib/stores/auth';
import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
import type { HostHealthSnapshot } from '$lib/types/hostHealth';
import type { SourceState } from './hostInventory';
import { untrack } from 'svelte';
import { fromStore } from 'svelte/store';

/** Older observations never stand in for the current state of a host. */
const FRESH_MS = 30_000;

/**
 * Owns the measured half of the host table: the shared collector snapshot, polled at its own 10 second
 * cycle while the page's refresh control is on. Values survive a failed or stale poll only as identity;
 * `verified` is what allows a reading or a healthy status to be shown.
 */
export function createHostObservations(enabled: () => boolean) {
	const session = fromStore(auth);
	const ready = fromStore(authReady);
	const switching = fromStore(projectSwitching);
	const allowed = $derived(Boolean(session.current.token && session.current.isSystemAdmin && ready.current && !switching.current));
	// Renewing the same owner's token keeps the settled rows; another owner, project or role clears them.
	const scope = $derived(JSON.stringify([session.current.userId ?? null, session.current.projectId ?? null, allowed]));

	let stored = $state<HostHealthSnapshot | null>(null);
	let owner = $state('');
	let pending = $state(true);
	let failed = $state(false);
	let receivedAt = $state(0);
	let now = $state(Date.now());
	let run: ((fresh: boolean) => Promise<void>) | null = null;

	const snapshot = $derived(allowed && owner === scope ? stored : null);
	const age = $derived(snapshot?.collected_at ? now - Date.parse(snapshot.collected_at) : Number.POSITIVE_INFINITY);
	const verified = $derived(Boolean(snapshot?.enabled && !snapshot.stale && !failed && age >= -5_000 && age < FRESH_MS && now - receivedAt < FRESH_MS));
	const state = $derived<SourceState>(
		!ready.current || switching.current ? 'loading'
			: !allowed ? 'unavailable'
			: failed ? 'failed'
			: !snapshot ? 'loading'
			: !snapshot.enabled ? 'disabled'
			: verified ? 'current' : 'stale');

	$effect(() => {
		const context = scope;
		if (!allowed) { stored = null; pending = false; return; }
		stored = null;
		owner = context;
		failed = false;
		pending = true;
		let active = true;
		let running: Promise<void> | null = null;
		const load = (fresh: boolean): Promise<void> => {
			if (!active) return Promise.resolve();
			running ??= (async () => {
				try {
					const next = await api.get<HostHealthSnapshot>('/api/v1/admin/host-health', session.current.token ?? undefined, session.current.projectId ?? undefined, { refresh: fresh });
					if (!active) return;
					stored = next;
					receivedAt = now = Date.now();
					failed = false;
				} catch {
					if (active) failed = true;
				} finally {
					running = null;
					if (active) pending = false;
				}
			})();
			return running;
		};
		run = load;
		const clock = setInterval(() => { now = Date.now(); }, 5_000);
		// The request reads the token; tracking it here would restart the poll on every token renewal.
		void untrack(() => load(false));
		return () => {
			active = false;
			run = null;
			clearInterval(clock);
		};
	});
	createAutoRefresh(() => run?.(false), { storageKey: 'admin-host-health', defaultInterval: 10, invokeOnMount: false, enabled });

	return {
		get hosts() { return snapshot?.enabled ? snapshot.hosts : []; },
		get snapshot() { return snapshot; },
		get state() { return state; },
		get verified() { return verified; },
		/** The first answer, success or failure, has arrived. */
		get settled() { return !pending; },
		refresh: () => run?.(true) ?? Promise.resolve(),
	};
}
export type HostObservations = ReturnType<typeof createHostObservations>;
