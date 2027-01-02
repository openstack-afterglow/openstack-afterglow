import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), goto: vi.fn(async () => {}) }));
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get }, getBaseUrl: () => 'http://localhost:8000' }));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));

import { t } from '$lib/i18n/ns/gpu-operations';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as operationText } from '$lib/i18n/ns/operations';
import { auth, authReady, logoutInProgress, projectSwitching } from '$lib/stores/auth';
import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
import type { ResidentStatus } from '$lib/types/gpuReservation';
import OperationDock from '../OperationDock.svelte';

const PAGE = '/dashboard/compute/gpu-reservations';
const initialAuth = get(auth);
const status = (values: Partial<ResidentStatus>): Partial<ResidentStatus> => ({
	resident_id: 'one', name: 'Lab', status: 'provisioning', phase: 'creating', ssh: 'waiting', last_error_code: null, instance_id: null,
	created_at: new Date().toISOString(), check: { checked_at: null, state: 'unknown' }, ...values,
});
let answer: () => unknown;
const stack = () => screen.queryByRole('region', { name: operationText('label') });

beforeEach(() => {
	sessionStorage.clear();
	answer = () => ({ residents: [status({})] });
	mocks.goto.mockClear();
	mocks.get.mockReset().mockImplementation(async () => answer());
	auth.set({ ...initialAuth, token: 't', sessionId: 's', userId: 'u', projectId: 'p' });
	authReady.set(true);
	projectSwitching.set(false);
	logoutInProgress.set(false);
});
afterEach(() => {
	for (const entry of gpuOperations.list) gpuOperations.dismiss(entry.id);
	cleanup();
	authReady.set(false);
	auth.set(initialAuth);
});

describe('progress card', () => {
	it('takes no room without an operation', () => {
		render(OperationDock);
		expect(stack()).toBeNull();
	});

	it('shows name, step, count and time without a percentage and opens the instance', async () => {
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab', residentId: 'one' });
		const card = within(await screen.findByRole('article', { name: `${t('dock.title.create')}: Lab` }));
		expect(await card.findByText(t('step.creating'))).toBeTruthy();
		expect(card.getByText(t('dock.position', { current: 2, total: 5 }))).toBeTruthy();
		expect(card.getByText(t('dock.elapsed', { minutes: 0, seconds: 0 }))).toBeTruthy();
		expect(stack()!.textContent).not.toMatch(/%/);
		const line = card.getByRole('status');
		expect(line.getAttribute('aria-live')).toBe('polite');
		await fireEvent.click(card.getByRole('link', { name: t('dock.open') }));
		expect(mocks.goto).toHaveBeenCalledWith(`${PAGE}?tab=manage&resident=one`);
	});

	it('collapses to the present state and can be dismissed', async () => {
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		await screen.findByText(t('step.creating'));
		const toggle = screen.getByRole('button', { name: t('dock.collapse') });
		expect(toggle.getAttribute('aria-expanded')).toBe('true');
		await fireEvent.click(toggle);
		expect(screen.getByRole('button', { name: t('dock.expand') }).getAttribute('aria-expanded')).toBe('false');
		expect(screen.getByText(t('step.creating'))).toBeTruthy();
		expect(screen.queryByText(t('dock.position', { current: 2, total: 5 }))).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: `${t('dock.dismiss')}: Lab` }));
		await waitFor(() => expect(stack()).toBeNull());
	});

	it('keeps several operations small: only the newest is open until the person decides otherwise', async () => {
		answer = () => ({ residents: [status({}), status({ resident_id: 'two', name: 'Second' })] });
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		gpuOperations.track({ id: 'two', kind: 'create', name: 'Second' });
		const card = async (name: string) => within(await screen.findByRole('article', { name: `${t('dock.title.create')}: ${name}` }));
		const first = await card('Lab');
		expect(first.getByRole('button', { name: t('dock.expand') })).toBeTruthy();
		expect(await first.findByText(t('step.creating'))).toBeTruthy();
		expect((await card('Second')).getByRole('button', { name: t('dock.collapse') })).toBeTruthy();
		await fireEvent.click(first.getByRole('button', { name: t('dock.expand') }));
		expect(first.getByText(t('dock.position', { current: 2, total: 5 }))).toBeTruthy();
	});

	it('explains a failure and the next step', async () => {
		answer = () => ({ residents: [status({ status: 'error', phase: 'booting', instance_id: 'srv', last_error_code: 'gpu_resident_instance_build_failed' })] });
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		expect(await screen.findByText(t('dock.failed', { step: t('step.booting') }))).toBeTruthy();
		expect(screen.getByText(t('reason.build'))).toBeTruthy();
		expect(screen.getByText(t('action.recreate'))).toBeTruthy();
		expect(stack()!.textContent).not.toContain('gpu_resident_');
	});

	it('explains an instance that stays in "starting" because SSH cannot connect', async () => {
		answer = () => ({ residents: [status({ status: 'starting', phase: 'ssh', ssh: 'failed', instance_id: 'srv',
			last_error_code: 'gpu_resident_management_ssh_unavailable', created_at: new Date(Date.now() - 10 * 60_000).toISOString() })] });
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		expect(await screen.findByText(t('dock.attention', { step: t('step.connecting') }))).toBeTruthy();
		expect(screen.getByText(t('reason.ssh'))).toBeTruthy();
		expect(screen.getByText(t('action.ssh'))).toBeTruthy();
	});

	it('says when the state cannot be read and stops looking active', async () => {
		answer = () => { throw new Error('offline'); };
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		expect(await screen.findByText(t('dock.unreadable'))).toBeTruthy();
		expect(stack()!.innerHTML).not.toContain('animate-pulse');
		answer = () => ({ residents: [status({})] });
		await fireEvent.click(screen.getByRole('button', { name: t('dock.retry') }));
		expect(await screen.findByText(t('step.creating'))).toBeTruthy();
	});

	it('shows the blocker of a retrying booking without declaring it stalled', async () => {
		answer = () => ({ status: 'waiting_capacity', mode: 'resident', starts_at: new Date(Date.now() - 1000).toISOString(),
			last_error_code: 'gpu_resident_previous_booking_cleanup', vpn_required: false, access: null });
		render(OperationDock);
		gpuOperations.track({ id: 'b1', kind: 'booking', name: 'Lab' });
		expect(await screen.findByText(tr('error.gpu_resident_previous_booking_cleanup'))).toBeTruthy();
		expect(screen.getByText(t('step.preparing'))).toBeTruthy();
		expect(screen.queryByText(t('dock.attention', { step: t('step.preparing') }))).toBeNull();
	});

	it('gives the SSH command of a booking and leads to the VPN when it is needed', async () => {
		const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
		const writeText = vi.fn().mockResolvedValue(undefined);
		Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
		Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
		try {
			answer = () => ({ status: 'active', mode: 'resident', starts_at: new Date(Date.now() - 1000).toISOString(), last_error_code: null, vpn_required: true, access: { command: 'ssh me@10.0.0.2' } });
			render(OperationDock);
			gpuOperations.track({ id: 'b1', kind: 'booking', name: 'Lab' });
			expect(await screen.findByText('ssh me@10.0.0.2')).toBeTruthy();
			await fireEvent.click(screen.getByRole('button', { name: t('dock.copy') }));
			expect(writeText).toHaveBeenCalledWith('ssh me@10.0.0.2');
			expect(await screen.findByText(t('dock.copied'))).toBeTruthy();
			expect(screen.getByRole('link', { name: t('dock.openVpn') }).getAttribute('href')).toBe(`${PAGE}?tab=vpn`);
		} finally {
			if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard);
			else Reflect.deleteProperty(navigator, 'clipboard');
			Reflect.deleteProperty(window, 'isSecureContext');
		}
	});

	it('says when a later booking starts instead of spinning', async () => {
		const startsAt = new Date(Date.now() + 5 * 3_600_000).toISOString();
		answer = () => ({ status: 'scheduled', mode: 'resident', starts_at: startsAt, last_error_code: null, vpn_required: false, access: null });
		render(OperationDock);
		gpuOperations.track({ id: 'b1', kind: 'booking', name: 'Lab', startsAt });
		await waitFor(() => expect(document.querySelector('[data-state="scheduled"]')).toBeTruthy());
		expect(stack()!.innerHTML).not.toContain('animate-pulse');
	});

	it('gives way to the wizard that shows the same progress, and hides with the session', async () => {
		render(OperationDock);
		gpuOperations.track({ id: 'one', kind: 'create', name: 'Lab' });
		await screen.findByText(t('step.creating'));
		const release = gpuOperations.hold();
		await waitFor(() => expect(stack()).toBeNull());
		release();
		await waitFor(() => expect(stack()).toBeTruthy());
		projectSwitching.set(true);
		await waitFor(() => expect(stack()).toBeNull());
	});
});
