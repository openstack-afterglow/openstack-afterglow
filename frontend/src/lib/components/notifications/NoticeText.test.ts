import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { LOCALES } from '$lib/i18n/locales';
import type { AnnouncementUser } from '$lib/types/announcements';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'token', projectId: 'project' }) }));

import NoticeText from './NoticeText.svelte';

function notice(locales: string[]): AnnouncementUser {
	return {
		id: 7, created_at: '2026-12-30T00:00:00Z', created_by_username: 'Lumen', title: '월 사용 한도', body: '한국어 본문',
		severity: 'warning', starts_at: null, ends_at: null, is_read: false, locales,
	};
}
const texts = Object.fromEntries(LOCALES.map((locale) => [locale, { title: `title ${locale}`, body: `body ${locale}` }]));

describe('NoticeText', () => {
	beforeEach(() => get.mockReset());

	it('offers every supported language and shows the chosen one after one request', async () => {
		get.mockResolvedValue(texts);
		render(NoticeText, { notice: notice([...LOCALES]) });
		const select = screen.getByRole('combobox', { name: '알림 언어' });
		expect(select.querySelectorAll('option')).toHaveLength(LOCALES.length);
		expect(screen.getByText('한국어 본문')).toBeTruthy();
		expect(get).not.toHaveBeenCalled();

		await fireEvent.change(select, { target: { value: 'ja' } });
		expect((await screen.findByText('body ja')).parentElement?.lang).toBe('ja');
		await fireEvent.change(select, { target: { value: 'bn' } });
		expect(await screen.findByText('title bn')).toBeTruthy();
		await fireEvent.change(select, { target: { value: 'ko' } });
		expect(await screen.findByText('한국어 본문')).toBeTruthy();
		expect(get).toHaveBeenCalledExactlyOnceWith('/api/v1/announcements/7/translations', 'token', 'project', expect.anything());
	});

	it('keeps the text and says so when the other language cannot be loaded', async () => {
		get.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(texts);
		render(NoticeText, { notice: notice([...LOCALES]) });
		const select = screen.getByRole('combobox', { name: '알림 언어' });
		await fireEvent.change(select, { target: { value: 'en' } });
		expect(await screen.findByText(/다른 언어로 불러오지 못했습니다/)).toBeTruthy();
		expect(screen.getByText('한국어 본문')).toBeTruthy();
		await fireEvent.change(select, { target: { value: 'vi' } });
		expect(await screen.findByText('body vi')).toBeTruthy();
	});

	it('shows an administrator announcement as written', () => {
		render(NoticeText, { notice: notice([]) });
		expect(screen.queryByRole('combobox')).toBeNull();
		expect(screen.getByText('한국어 본문')).toBeTruthy();
	});
});
