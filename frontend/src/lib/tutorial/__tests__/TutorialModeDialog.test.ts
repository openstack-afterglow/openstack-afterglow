import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const startTour = vi.hoisted(() => vi.fn(async () => true));
vi.mock('../engine', () => ({ startTour }));
vi.mock('../status', () => ({ recordTutorialStatus: vi.fn() }));

import TutorialModeDialog from '../TutorialModeDialog.svelte';
import { chooseTourMode, tourChoice } from '../launch';
import { authReady, exitMockAuth, setLoginAuth } from '$lib/stores/auth';

const radio = (value: string) => document.querySelector<HTMLInputElement>(`input[value="${value}"]`)!;

function signIn(isSystemAdmin = false) {
	exitMockAuth();
	setLoginAuth({ token: 'live', userId: 'u1', username: 'kim', projectId: 'p1', projectName: 'lab', roles: ['member'], isSystemAdmin });
	authReady.set(true);
}

beforeEach(() => {
	localStorage.clear();
	startTour.mockClear();
	signIn();
});

afterEach(() => {
	tourChoice.set(null);
	exitMockAuth();
	authReady.set(false);
});

describe('TutorialModeDialog', () => {
	it('offers real resources first, says that they stay, and starts on this page', async () => {
		chooseTourMode('volume');
		render(TutorialModeDialog);
		expect(radio('real').checked).toBe(true);
		expect(document.body.textContent).toContain('lab');
		expect(document.querySelectorAll('input[type="radio"]')[0]).toBe(radio('real'));
		await fireEvent.click(screen.getByRole('button', { name: '시작' }));
		expect(startTour).toHaveBeenCalledExactlyOnceWith('volume');
		expect(get(tourChoice)).toBeNull();
	});

	it('opens practice in its own tab, starts nothing real here, and remembers the choice', async () => {
		chooseTourMode('volume');
		const { unmount } = render(TutorialModeDialog);
		await fireEvent.click(radio('practice'));
		const link = screen.getByRole('link', { name: '시작' });
		expect(link.getAttribute('target')).toBe('_blank');
		expect(link.getAttribute('href')).toBe('/dashboard/volumes?tutorial=on&tour=volume');
		link.addEventListener('click', (event) => event.preventDefault());
		await fireEvent.click(link);
		await waitFor(() => expect(get(tourChoice)).toBeNull());
		expect(startTour).not.toHaveBeenCalled();
		unmount();
		chooseTourMode('keypairs');
		render(TutorialModeDialog);
		expect(radio('practice').checked).toBe(true);
	});

	it('keeps a platform tour practice-only and says why', () => {
		signIn(true);
		chooseTourMode('admin-projects');
		render(TutorialModeDialog);
		expect(radio('real').disabled).toBe(true);
		expect(radio('practice').checked).toBe(true);
		expect(document.getElementById(radio('real').getAttribute('aria-describedby')!)!.textContent!.trim().length).toBeGreaterThan(20);
	});
});
