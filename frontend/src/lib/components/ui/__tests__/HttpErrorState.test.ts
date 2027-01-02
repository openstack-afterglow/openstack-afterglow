import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { initLocale } from '$lib/i18n/runtime.svelte';
import HttpErrorState from '../HttpErrorState.svelte';

afterEach(() => {
	cleanup();
	initLocale('ko');
	vi.restoreAllMocks();
});

describe('HttpErrorState', () => {
	it('explains a missing page with home as the primary action and no reference code', () => {
		initLocale('ko');
		render(HttpErrorState, { status: 404, homeHref: '/dashboard' });

		expect(screen.getByRole('heading', { level: 1, name: '페이지를 찾을 수 없습니다' })).toBeTruthy();
		expect(screen.getByRole('main')).toBeTruthy();
		expect(screen.getByText('404')).toBeTruthy();
		expect(screen.queryByText('참조 코드')).toBeNull();
		expect(screen.getByRole('link', { name: '홈으로 이동' }).getAttribute('href')).toBe('/dashboard');
		expect(screen.getByRole('button', { name: '이전 페이지로' })).toBeTruthy();
	});

	it('offers sign-in for 401 instead of a retry that would fail again', () => {
		initLocale('en');
		render(HttpErrorState, { status: 401, homeHref: '/', loginHref: '/login' });

		expect(screen.getByRole('heading', { level: 1, name: 'Sign-in required' })).toBeTruthy();
		expect(screen.getByRole('link', { name: 'Sign in' }).getAttribute('href')).toBe('/login');
		expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
	});

	it('shows the reference code of an unexpected fault and retries by reloading', async () => {
		initLocale('en');
		const reload = vi.fn();
		vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, reload });
		render(HttpErrorState, { status: 500, errorId: '0a1b2c3d4e5f', homeHref: '/dashboard', layout: 'embedded' });

		expect(screen.getByText('0a1b2c3d4e5f')).toBeTruthy();
		expect(screen.getByText('If the problem continues, share this reference with your administrator.')).toBeTruthy();
		expect(screen.queryByRole('main')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
		expect(reload).toHaveBeenCalledOnce();
	});

	it('goes home from "back" when there is no history to return to', async () => {
		initLocale('en');
		const assign = vi.fn();
		vi.spyOn(window, 'location', 'get').mockReturnValue({ ...window.location, assign });
		vi.spyOn(window.history, 'length', 'get').mockReturnValue(1);
		render(HttpErrorState, { status: 403, homeHref: '/admin' });

		await fireEvent.click(screen.getByRole('button', { name: 'Go back' }));
		expect(assign).toHaveBeenCalledWith('/admin');
	});
});
