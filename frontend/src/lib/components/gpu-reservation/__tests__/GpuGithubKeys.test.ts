import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-reservation';
import { t as ti } from '$lib/i18n/ns/instance';
import type { GpuReservation, GpuGithubKeys as Keys, ResidentInstance } from '$lib/types/gpuReservation';
import { defaultResidentSelection } from '$lib/utils/gpuReservationWindow';

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_API_BASE: 'http://localhost:8000' } }));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error {} }));
// The volumes of a booking have their own test and requests.
vi.mock('../ResidentVolumeLoans.svelte', () => ({ default: () => {} }));
const track = vi.hoisted(() => vi.fn());
vi.mock('$lib/stores/gpuOperations.svelte', () => ({ gpuOperations: { track } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token-1', projectId: 'project-1', userId: 'user-1' }),
	canWrite: writable(true),
}));

import GpuAccessPanel from '../GpuAccessPanel.svelte';
import GpuResidentReservationForm from '../GpuResidentReservationForm.svelte';
import GpuSshKeysDialog from '../GpuSshKeysDialog.svelte';

const HOUR = 3_600_000;
const NOW = Math.floor(Date.now() / 300_000) * 300_000;
const iso = (offset: number) => new Date(NOW + offset).toISOString();
const PATH = '/api/v1/gpu-reservations/github-accounts';
const accounts = { accounts: [{ id: 583231, login: 'OctoCat', verified_at: iso(-HOUR) }] };
const found: Keys = {
	id: 583231, login: 'OctoCat', saved: true, skipped: ['ssh-dss'],
	keys: [
		{ key_type: 'ssh-ed25519', fingerprint: 'SHA256:laptop', comment: 'laptop' },
		{ key_type: 'ssh-rsa', fingerprint: 'SHA256:desktop', comment: null },
	],
};
const lane: ResidentInstance = { resident_id: 'lane-1', name: 'gpu-a', gpu_profile: 'H100', gpu_count: 1, status: 'ready', ready: true };

function reservation(overrides: Partial<GpuReservation> = {}): GpuReservation {
	return {
		reservation_id: 'res-own', mode: 'resident', resident_id: 'lane-1', gpu_profile: 'H100', gpu_count: 1,
		starts_at: iso(2 * HOUR), ends_at: iso(3 * HOUR), note: null, status: 'scheduled', revision: 'b'.repeat(32),
		instance_id: null, instance_request: null, last_error_code: null, running_after_end: false, can_manage: true,
		access: { user: 'alice', host: '203.0.113.7', command: null },
		ssh_access: {
			method: 'github', github_login: 'OctoCat', source: 'booking', skipped: ['ssh-dss'],
			keys: [{ key_type: 'ssh-ed25519', fingerprint: 'SHA256:laptop' }],
		},
		...overrides,
	};
}

function openBooking(editing: GpuReservation | null = null) {
	const onsaved = vi.fn();
	render(GpuResidentReservationForm, { props: {
		residents: [lane], reservations: editing ? [editing] : [], keypairs: [{ name: 'research-key', fingerprint: 'fixture', type: 'ssh' }],
		registeredKeys: [], onopenkeys: vi.fn(), onkeyregistered: vi.fn(), editing,
		draft: editing ? undefined : defaultResidentSelection(NOW + HOUR), loading: false, now: NOW, timezone: 'UTC',
		statusLabel: (status: string) => status, onsaved, oncancel: vi.fn(),
	} });
	return onsaved;
}

const source = () => screen.getByRole<HTMLInputElement>('radio', { name: ti('gpuReservation.github') });
const nameInput = () => screen.getByRole<HTMLInputElement>('textbox', { name: ti('gpuReservation.github') });
const save = () => screen.getByRole<HTMLButtonElement>('button', { name: t('reserve.save') });

beforeEach(() => {
	Object.values(api).forEach((mock) => mock.mockReset());
	api.get.mockResolvedValue(accounts);
});

describe('GitHub account as the access of a booking', () => {
	it('previews the keys of an account and sends only its name', async () => {
		api.post.mockResolvedValueOnce(found).mockResolvedValueOnce({});
		const onsaved = openBooking();
		await fireEvent.click(source());
		expect(save().disabled).toBe(true);
		await fireEvent.input(nameInput(), { target: { value: ' octocat ' } });
		await fireEvent.keyDown(nameInput(), { key: 'Enter' });
		await screen.findByText('ssh-ed25519 SHA256:laptop');
		expect(api.post).toHaveBeenCalledWith(PATH, { username: 'octocat' }, 'token-1', 'project-1');
		expect(screen.getByText('ssh-rsa SHA256:desktop')).toBeTruthy();
		expect(screen.getByText(t('github.found', { login: 'OctoCat', count: 2 }))).toBeTruthy();
		expect(screen.getByText(t('github.skipped', { types: 'ssh-dss' }))).toBeTruthy();
		await fireEvent.click(save());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		const body = api.post.mock.calls[1][1];
		expect(body).toMatchObject({ github_username: 'octocat', resident_id: 'lane-1' });
		expect(body).not.toHaveProperty('key_name');
		expect(body).not.toHaveProperty('ssh_public_key');
	});

	it('offers verified accounts and hides a preview that belongs to another name', async () => {
		api.post.mockResolvedValue(found);
		openBooking();
		await fireEvent.click(source());
		await fireEvent.click(await screen.findByRole('button', { name: '@OctoCat' }));
		expect(nameInput().value).toBe('OctoCat');
		await screen.findByText('ssh-ed25519 SHA256:laptop');
		await fireEvent.input(nameInput(), { target: { value: 'hubot' } });
		expect(screen.queryByText('ssh-ed25519 SHA256:laptop')).toBeNull();
	});

	it('refuses an invalid name before asking the server', async () => {
		openBooking();
		await fireEvent.click(source());
		await fireEvent.input(nameInput(), { target: { value: '-octo--cat' } });
		expect(screen.getByText(t('github.usernameInvalid'))).toBeTruthy();
		await fireEvent.keyDown(nameInput(), { key: 'Enter' });
		expect(save().disabled).toBe(true);
		expect(api.post).not.toHaveBeenCalled();
	});

	it.each(['rate_limited', 'unavailable', 'not_found', 'no_keys', 'unsupported', 'too_many'] as const)('explains %s in plain words', async (code) => {
		api.post.mockRejectedValue(new ApiError(422, `gpu_ssh_key_github_${code}`));
		openBooking();
		await fireEvent.click(source());
		await fireEvent.input(nameInput(), { target: { value: 'octocat' } });
		await fireEvent.click(screen.getByRole('button', { name: t('github.check') }));
		expect((await screen.findByRole('alert')).textContent).toContain(t(`error.gpu_ssh_key_github_${code}`));
	});

	it('keeps the account of an edited booking', async () => {
		api.put.mockResolvedValue({});
		const onsaved = openBooking(reservation());
		expect(source().checked).toBe(true);
		expect(nameInput().value).toBe('OctoCat');
		await fireEvent.click(save());
		await waitFor(() => expect(onsaved).toHaveBeenCalled());
		expect(api.put.mock.calls[0][1]).toMatchObject({ github_username: 'OctoCat' });
		expect(api.put.mock.calls[0][1]).not.toHaveProperty('key_name');
	});
});

describe('Access details of a GitHub booking', () => {
	const mount = (row: GpuReservation) => render(GpuAccessPanel, { props: { reservation: row, statusLabel: (status: string) => status, embedded: true } });

	it('shows the account, its keys and the types left out', () => {
		mount(reservation());
		expect(screen.getByText('GitHub @OctoCat')).toBeTruthy();
		expect(screen.getByText('ssh-ed25519 SHA256:laptop')).toBeTruthy();
		expect(screen.getByText(t('github.skipped', { types: 'ssh-dss' }))).toBeTruthy();
		expect(screen.queryByText(t('github.fallback'))).toBeNull();
	});

	it('says when GitHub could not be reached at the start', () => {
		const row = reservation({ status: 'active', starts_at: iso(-HOUR) });
		mount({ ...row, ssh_access: { ...row.ssh_access!, source: 'fallback' } });
		expect(screen.getByText(t('github.fallback'))).toBeTruthy();
	});

	it('explains why nothing was opened', () => {
		mount(reservation({ status: 'waiting_capacity', starts_at: iso(-HOUR), last_error_code: 'gpu_ssh_key_github_no_keys' }));
		expect(screen.getByText(t('github.waiting', { reason: t('error.gpu_ssh_key_github_no_keys') }))).toBeTruthy();
		expect(screen.queryByText(t('access.waiting'))).toBeNull();
	});

	it('still names the key of a booking without a GitHub account', () => {
		mount(reservation({ ssh_access: { method: 'key', keys: [{ key_type: 'ssh-ed25519', fingerprint: 'SHA256:pasted' }] } }));
		expect(screen.getByText(t('access.registeredKey'))).toBeTruthy();
		expect(screen.getByText('ssh-ed25519 SHA256:pasted')).toBeTruthy();
	});
});

describe('GitHub accounts in My SSH keys', () => {
	function openKeys() {
		render(GpuSshKeysDialog, { props: {
			registry: { keys: [], limit: 20 }, keypairs: [], loading: false, loadFailed: false,
			onclose: vi.fn(), onreload: vi.fn(), onadded: vi.fn(), onremoved: vi.fn(),
		} });
		return within(screen.getByRole('dialog', { name: t('keys.title') }));
	}

	it('saves and removes an account', async () => {
		api.get.mockResolvedValue({ accounts: [] });
		api.post.mockResolvedValue(found);
		api.delete.mockResolvedValue(undefined);
		const dialog = openKeys();
		await fireEvent.input(nameInput(), { target: { value: 'octocat' } });
		await fireEvent.click(dialog.getByRole('button', { name: t('github.save') }));
		await dialog.findByRole('button', { name: '@OctoCat' });
		await fireEvent.click(dialog.getByRole('button', { name: t('github.removeNamed', { login: 'OctoCat' }) }));
		expect(api.delete).toHaveBeenCalledWith(`${PATH}/583231`, 'token-1', 'project-1');
		await waitFor(() => expect(dialog.queryByRole('button', { name: '@OctoCat' })).toBeNull());
	});

	it('says when the account could not be stored or the list not loaded', async () => {
		api.get.mockRejectedValue(new ApiError(503, 'gpu_reservation_storage_unavailable'));
		api.post.mockResolvedValue({ ...found, saved: false });
		const dialog = openKeys();
		expect(await dialog.findByText(t('keys.loadFailed'))).toBeTruthy();
		await fireEvent.input(nameInput(), { target: { value: 'octocat' } });
		await fireEvent.click(dialog.getByRole('button', { name: t('github.save') }));
		expect(await dialog.findByText(t('error.gpu_reservation_storage_unavailable'))).toBeTruthy();
		expect(dialog.getByText('ssh-ed25519 SHA256:laptop')).toBeTruthy();
	});
});
