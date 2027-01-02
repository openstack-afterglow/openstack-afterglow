import { getContext, setContext } from 'svelte';
import { readable, writable } from 'svelte/store';
import type { BookingLoginWindow } from '$lib/types/gpuReservation';

export interface BookingNotice {
	reservation_id: string;
	starts_at: string;
	ends_at: string;
	gpu_profile: string;
	gpu_count: number;
	compute: { vcpus: number; ram_mb: number } | null;
	ssh_command: string | null;
	instance_name?: string | null;
	access?: { user: string; host: string; command: string } | null;
	vpn_required: boolean;
	login_window?: BookingLoginWindow;
}

export const BOOKING_POLL_MS = 60_000;
const KEY = Symbol('booking-notices');
type Owner = { user: string; session?: string; project?: string; domain?: string };
const storageKey = (user: string) => `afterglow.booking-dismissals.${user}`;

/** An ended booking stays listed while its login is still open. */
const lastUse = (row: BookingNotice) =>
	Math.max(Date.parse(row.ends_at), row.login_window?.phase === 'post' && row.login_window.ends_at ? Date.parse(row.login_window.ends_at) : 0);

export function createBookingNotices(load: (signal: AbortSignal) => Promise<{ items: BookingNotice[] }>) {
	const visible = writable<BookingNotice[]>([]);
	// Every unexpired row, including ones dismissed on the dashboard: connection details stay reachable.
	const current = writable<BookingNotice[]>([]);
	let owner: Owner | null = null;
	let rows: BookingNotice[] = [];
	let dismissed = new Set<string>();
	let request: AbortController | undefined;
	let lastPoll = -Infinity;
	let expiry: ReturnType<typeof setTimeout> | undefined;

	function publish() {
		clearTimeout(expiry);
		const now = Date.now();
		rows = rows.filter(row => lastUse(row) > now).map(row => {
			const cutoff = row.login_window?.ends_at;
			return cutoff && Date.parse(cutoff) <= now && row.access ? { ...row, access: null, ssh_command: null } : row;
		});
		const items = rows.filter(row => !dismissed.has(row.reservation_id));
		visible.set(items);
		current.set(rows);
		if (rows.length) {
			const next = Math.min(...rows.flatMap(row => {
				const cutoff = row.login_window?.ends_at;
				return row.access && cutoff ? [lastUse(row), Date.parse(cutoff)] : [lastUse(row)];
			}));
			expiry = setTimeout(publish, Math.min(next - now, 2_147_483_647));
		}
	}

	async function refresh() {
		if (!owner || document.visibilityState === 'hidden' || request || Date.now() - lastPoll < BOOKING_POLL_MS) return;
		lastPoll = Date.now();
		const pending = request = new AbortController();
		try {
			const result = await load(pending.signal);
			if (request !== pending) return;
			rows = result.items;
			publish();
		} catch {
			// Do not announce a background error or keep offering unverified connection details.
			if (request === pending) {
				rows = [];
				publish();
			}
		} finally {
			if (request === pending) request = undefined;
		}
	}

	/** A page that shows connection details reads again on entry instead of waiting for the poll. */
	function reload() {
		lastPoll = -Infinity;
		return refresh();
	}

	function setOwner(next: Owner | null) {
		if (owner?.user === next?.user && owner?.session === next?.session
			&& owner?.project === next?.project && owner?.domain === next?.domain) return;
		owner = next;
		request?.abort();
		request = undefined;
		lastPoll = -Infinity;
		rows = [];
		dismissed = new Set();
		if (next) {
			try {
				const saved: unknown = JSON.parse(localStorage.getItem(storageKey(next.user)) ?? '[]');
				if (Array.isArray(saved)) dismissed = new Set(saved.filter((id): id is string => typeof id === 'string').slice(-128));
			} catch { /* Browser storage is optional. */ }
		}
		publish();
		void refresh();
	}

	function dismiss(id: string) {
		if (!owner || !rows.some(row => row.reservation_id === id)) return;
		dismissed.add(id);
		try {
			localStorage.setItem(storageKey(owner.user), JSON.stringify([...dismissed].slice(-128)));
		} catch { /* Keep the in-memory dismissal. */ }
		publish();
	}

	function start() {
		const timer = setInterval(refresh, BOOKING_POLL_MS);
		document.addEventListener('visibilitychange', refresh);
		return () => {
			clearInterval(timer);
			document.removeEventListener('visibilitychange', refresh);
			setOwner(null);
		};
	}

	return { visible, current, setOwner, refresh, reload, dismiss, start };
}

export function provideBookingNotices(feed: ReturnType<typeof createBookingNotices>) {
	return setContext(KEY, feed);
}

export function useBookingNotices() {
	return getContext<ReturnType<typeof createBookingNotices> | undefined>(KEY) ?? {
		visible: readable<BookingNotice[]>([]), current: readable<BookingNotice[]>([]),
		dismiss: (_id: string) => {}, reload: async () => {},
	};
}
