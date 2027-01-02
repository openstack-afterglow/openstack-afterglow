import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { auth, clearAuth, hasSessionMarker, logoutInProgress, setAuth } from '$lib/stores/auth';

const { goto, api, ApiError, beginSessionRevocation, endSessionRevocation } = vi.hoisted(() => ({
	goto: vi.fn(),
	api: {
		get: vi.fn(),
		delete: vi.fn(),
		post: vi.fn(),
	},
	ApiError: class ApiError extends Error {},
	beginSessionRevocation: vi.fn(() => Promise.resolve(null)),
	endSessionRevocation: vi.fn(),
}));

vi.mock('$app/navigation', () => ({ goto }));
vi.mock('$lib/api/client', () => ({ api, ApiError, beginSessionRevocation, endSessionRevocation }));

import SecuritySection from '../SecuritySection.svelte';

const session = {
	jti: 'session-1',
	origin_ip: '192.0.2.10',
	last_ip: '192.0.2.10',
	last_seen: 1_720_000_000,
	user_agent: 'test-browser',
	blacklisted: false,
};

describe('SecuritySection logout navigation', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		clearAuth();
		logoutInProgress.set(false);
		sessionStorage.clear();
		setAuth({
			token: 'token',
			userId: 'user',
			username: 'user',
			projectId: 'project',
			projectName: 'Project',
			accessExpiresAt: null,
			roles: [],
		});
		api.get.mockResolvedValue({ sessions: [session], count: 1 });
		api.delete.mockResolvedValue({});
		api.post.mockResolvedValue({});
		goto.mockResolvedValue(undefined);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it('shows browser major version, localized country and the current session', async () => {
		api.get.mockResolvedValue({ sessions: [{
			...session, browser_name: 'Chrome', browser_major: '142', os: 'macOS',
			device_type: 'desktop', country_code: 'KR', is_current: true,
		}], count: 1 });
		render(SecuritySection);
		await screen.findByText('Chrome 142 · macOS · desktop');
		expect(screen.getByText('대한민국 (KR)')).toBeTruthy();
		expect(screen.getByText('현재 세션')).toBeTruthy();
		expect((screen.getByRole('button', { name: '제거' }) as HTMLButtonElement).disabled).toBe(false);
	});

	it('keeps legacy sessions usable without browser or country metadata', async () => {
		api.get.mockResolvedValue({ sessions: [{ ...session, os: 'Windows', device_type: 'desktop' }], count: 1 });
		render(SecuritySection);
		await screen.findByText('Windows · desktop');
		expect(screen.getByText(session.origin_ip)).toBeTruthy();
		expect(screen.queryByText('현재 세션')).toBeNull();
		expect(screen.queryByText(/\(KR\)/)).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '제거' }));
		expect((screen.getByRole('button', { name: '확인' }) as HTMLButtonElement).disabled).toBe(false);
	});

	it('renders a generic browser and omits unavailable country metadata', async () => {
		api.get.mockResolvedValue({ sessions: [{
			...session, browser_name: 'unknown', browser_major: '', country_code: 'XX',
		}], count: 1 });
		render(SecuritySection);
		await screen.findByText('다른 브라우저');
		expect(screen.queryByText(/\(XX\)/)).toBeNull();
	});

	it('uses section headings, divider session rows and flat confirmation feedback', async () => {
		render(SecuritySection);
		await screen.findByText(session.origin_ip);
		expect(screen.getByRole('heading', { level: 2 }).classList.contains('text-sm')).toBe(true);
		const row = screen.getByText(session.origin_ip).closest('.border-t')!;
		expect(row.classList.contains('rounded-lg')).toBe(false);
		expect(row.classList.contains('border-line')).toBe(true);
		const logout = screen.getByRole('button', { name: '모든 위치에서 로그아웃' });
		expect(logout.classList.contains('btn-danger')).toBe(true);
		await fireEvent.click(logout);
		expect(screen.getByRole('alert').classList.contains('alert-flat')).toBe(true);
		expect(screen.getByRole('button', { name: '확인' }).classList.contains('btn-danger')).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: '취소' }));
		expect(screen.queryByRole('alert')).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
	});

	it('replaces history with the login page after removing the final session', async () => {
		api.get
			.mockResolvedValueOnce({ sessions: [session], count: 1 })
			.mockResolvedValueOnce({ sessions: [], count: 0 });
		render(SecuritySection);

		await waitFor(() => expect(screen.getByRole('button', { name: '제거' })).toBeTruthy());
		await fireEvent.click(screen.getByRole('button', { name: '제거' }));
		await fireEvent.click(screen.getByRole('button', { name: '확인' }));

		await waitFor(() => expect(get(auth).token).toBeNull());
		expect(get(logoutInProgress)).toBe(false);
		expect(goto).toHaveBeenCalledWith('/login', { replaceState: true });
	});

	it('clears browser credentials even when confirmed logout-all cannot reach the server', async () => {
		expect(hasSessionMarker()).toBe(true);
		api.post.mockRejectedValue(new Error('offline'));
		render(SecuritySection);

		await fireEvent.click(screen.getByRole('button', { name: '모든 위치에서 로그아웃' }));
		await fireEvent.click(screen.getByRole('button', { name: '확인' }));

		await waitFor(() => expect(get(auth).token).toBeNull());
		expect(hasSessionMarker()).toBe(false);
		expect(goto).not.toHaveBeenCalledWith('/login', expect.anything());
	});

});
