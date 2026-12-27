import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/common';
import { auth } from '$lib/stores/auth';
import { SNOOZE_MS } from '$lib/utils/noticeDismissals.svelte';
import NoticeToasts, { type Notice } from '../NoticeToasts.svelte';

const initial = get(auth);
const notice = (name: string, more: Partial<Notice> = {}): Notice => ({ kind: name, keys: [name], tone: 'info', lines: [name], ...more });
const signIn = (userId: string, sessionId: string) => auth.set({ ...initial, token: 'test', userId, sessionId });
const close = () => fireEvent.click(screen.getByRole('button', { name: t('toast.dismiss') }));

beforeEach(() => { localStorage.clear(); signIn('user', 'first'); });
afterEach(() => { cleanup(); vi.useRealTimers(); auth.set(initial); document.getElementById('toast-notices')?.remove(); });

describe('NoticeToasts', () => {
	it('hides a closed notice until the next sign-in', async () => {
		render(NoticeToasts, { notices: [notice('closed-one')] });
		await close();
		expect(screen.queryByText('closed-one')).toBeNull();
		signIn('user', 'second');
		expect(await screen.findByText('closed-one')).toBeTruthy();
	});

	it('mutes one kind for a week, for that user only', async () => {
		vi.useFakeTimers();
		render(NoticeToasts, { notices: [notice('weekly')] });
		await fireEvent.click(screen.getByRole('button', { name: t('notices.snooze') }));
		cleanup();
		signIn('user', 'second');
		render(NoticeToasts, { notices: [notice('weekly')] });
		expect(screen.queryByText('weekly')).toBeNull();
		cleanup();
		signIn('other', 'third');
		render(NoticeToasts, { notices: [notice('weekly')] });
		expect(screen.getByText('weekly')).toBeTruthy();
		cleanup();
		vi.advanceTimersByTime(SNOOZE_MS + 1);
		signIn('user', 'fourth');
		render(NoticeToasts, { notices: [notice('weekly')] });
		expect(screen.getByText('weekly')).toBeTruthy();
	});

	it('lists urgent notices first, never mutes them and does not silence another one', async () => {
		const ending = (id: string) => notice(`ending-${id}`, { urgent: true, tone: 'warning' });
		const view = render(NoticeToasts, { notices: [ending('a')] });
		expect(screen.queryByRole('button', { name: t('notices.snooze') })).toBeNull();
		expect(screen.getByRole('alert').textContent).toContain('ending-a');
		await close();
		await view.rerender({ notices: [notice('plain'), ending('a'), ending('b')] });
		expect(screen.queryByText('plain')).toBeNull();
		expect(screen.queryByText('ending-a')).toBeNull();
		expect(screen.getByRole('alert').textContent).toContain('ending-b');
	});

	it('does not stack endlessly and keeps actions on the notice', async () => {
		const onclick = vi.fn();
		render(NoticeToasts, { notices: ['one', 'two', 'three', 'four'].map((name) => notice(name, { actions: [{ label: `go ${name}`, onclick }] })) });
		expect(screen.queryByText('two')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: t('notices.more', { count: 3 }) }));
		expect(screen.getByText('four')).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: 'go one' }));
		expect(onclick).toHaveBeenCalledOnce();
	});

	it('joins the column of the global toasts', () => {
		const column = Object.assign(document.createElement('div'), { id: 'toast-notices' });
		document.body.append(column);
		const view = render(NoticeToasts, { notices: [notice('moved')] });
		expect(column.textContent).toContain('moved');
		view.unmount();
		expect(column.childElementCount).toBe(0);
	});
});
