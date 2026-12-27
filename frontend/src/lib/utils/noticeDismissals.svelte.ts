/**
 * What a person closed. "Closed" lasts for the current sign-in; "snoozed" mutes one kind of notice
 * for a week. Both are kept per user in this browser.
 */
export const SNOOZE_MS = 7 * 86_400_000;
const closedKey = (user: string) => `afterglow:notice-closed:${user}`;
const snoozeKey = (user: string) => `afterglow:notice-snooze:${user}`;

export interface NoticeOwner { userId: string | null; sessionId?: string }

let revision = $state(0);
// Keeps the choice for this page when storage is unavailable or full.
const memory = new Map<string, unknown>();

function read<T>(key: string): T | undefined {
	try {
		const raw = localStorage.getItem(key);
		if (raw) return JSON.parse(raw) as T;
		return undefined;
	} catch {
		return memory.get(key) as T | undefined;
	}
}

function write(key: string, value: unknown): void {
	memory.set(key, value);
	try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* kept in memory */ }
	revision += 1;
}

function closed(owner: NoticeOwner): string[] {
	const saved = read<{ session?: string; keys?: unknown }>(closedKey(owner.userId ?? ''));
	return saved?.session === (owner.sessionId ?? '') && Array.isArray(saved.keys) ? saved.keys as string[] : [];
}

const snoozes = (owner: NoticeOwner) => read<Record<string, number>>(snoozeKey(owner.userId ?? '')) ?? {};

export function noticeHidden(owner: NoticeOwner, kind: string, key: string): boolean {
	void revision;
	return (snoozes(owner)[kind] ?? 0) > Date.now() || closed(owner).includes(key);
}

export function closeNotice(owner: NoticeOwner, keys: string[]): void {
	write(closedKey(owner.userId ?? ''), { session: owner.sessionId ?? '', keys: [...new Set([...closed(owner), ...keys])] });
}

export function snoozeNotice(owner: NoticeOwner, kind: string): void {
	write(snoozeKey(owner.userId ?? ''), { ...snoozes(owner), [kind]: Date.now() + SNOOZE_MS });
}
