import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-resident';
import ResidentSharedVolumes from '../ResidentSharedVolumes.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api }));
const path = '/api/v1/gpu-reservations/resident-instances/vm/shared-volumes';
const member = (values = {}) => ({
	resident_id: 'vm', resident_name: 'gpu-1', here: true, step: 'mounted', status: 'ready', leaving: false,
	home_path: '~/data/sets', last_error_code: null, ...values,
});
const volume = (values = {}) => ({
	id: 'v1', name: 'sets', size_gb: 10, is_owner: true, formatted: true, step: 'ready', status: 'ready',
	last_error_code: null, members: [member()], ...values,
});
const ready = { ready: true, status: 'ready', step: 'ready', last_error_code: null };
const none = { ready: false, status: 'none', step: null, last_error_code: null };
const answer = (values = {}) => ({
	enabled: true, protected: true, node: ready, can_prepare: false, can_write: true, max_members: 8, volumes: [volume()], affected: [], ...values,
});
const view = () => render(ResidentSharedVolumes, { residentId: 'vm', token: 'test', projectId: 'project' });
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;

beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockResolvedValue(answer());
	api.post.mockResolvedValue({});
	api.delete.mockResolvedValue({});
});
afterEach(cleanup);

it('stays invisible while the feature is off, except for a volume that is left', async () => {
	api.get.mockResolvedValue(answer({ enabled: false, volumes: [] }));
	const { container, unmount } = view();
	await waitFor(() => expect(api.get).toHaveBeenCalled());
	expect(container.textContent?.trim()).toBe('');
	unmount();
	api.get.mockResolvedValue(answer({ enabled: false }));
	view();
	await screen.findByText('sets');
	expect(button(t('shared.add')).disabled).toBe(true);
	await fireEvent.click(button(t('shared.leave')));
	expect(api.post).toHaveBeenCalledWith(`${path}/v1/leave`, {}, 'test', 'project', expect.any(Object));
});

it('shows the home path, the members and both warnings', async () => {
	api.get.mockResolvedValue(answer({ volumes: [volume({ members: [member(), member({ resident_id: 'b', resident_name: 'gpu-2', here: false })] })] }));
	view();
	await screen.findByText('~/data/sets');
	expect(screen.getByText(/gpu-1.*gpu-2/)).toBeTruthy();
	expect(screen.getByText(t('shared.files'))).toBeTruthy();
	expect(screen.getByText(t('shared.risk'))).toBeTruthy();
	expect(screen.queryByRole('button', { name: t('shared.remove') })).toBeNull();
});

it('explains the use in order, with the labels of the buttons and commands for the own volume', async () => {
	view();
	const guide = (await screen.findByText(t('shared.guideTitle'))).closest('details') as HTMLElement;
	const steps = within(guide).getAllByRole('listitem', { hidden: true }).map(item => item.textContent ?? '');
	expect(steps).toHaveLength(7);
	[[0, 'prepare'], [1, 'add'], [2, 'join'], [5, 'leave'], [5, 'join'], [6, 'remove']].forEach(([step, label]) =>
		expect(steps[step as number]).toContain(t(`shared.${label}` as 'shared.join')));
	expect(steps[3]).toContain('~/data/sets/train-$(hostname).log');
	expect(steps[4]).toContain('flock result.lock');
});

it('creates a volume and explains a refusal', async () => {
	api.post.mockRejectedValueOnce(new ApiError(409, 'gpu_resident_volume_quota'));
	view();
	await screen.findByText('sets');
	await fireEvent.click(button(t('shared.add')));
	const dialog = await screen.findByRole('dialog', { name: t('shared.add') });
	const submit = within(dialog).getByRole('button', { name: t('shared.add') }) as HTMLButtonElement;
	await fireEvent.input(within(dialog).getByRole('textbox', { name: t('volumes.name') }), { target: { value: 'new' } });
	expect(submit.disabled).toBe(true);
	await fireEvent.input(within(dialog).getByRole('textbox', { name: t('volumes.size') }), { target: { value: '20' } });
	await fireEvent.click(submit);
	await within(dialog).findByText(t('volumes.quota'));
	await fireEvent.click(submit);
	expect(api.post).toHaveBeenLastCalledWith(path, { name: 'new', size_gb: 20 }, 'test', 'project', expect.any(Object));
});

it('attaches an existing volume and explains an attachment outside Afterglow', async () => {
	api.get.mockResolvedValue(answer({ volumes: [volume({ members: [member({ here: false, resident_name: 'gpu-2' })] })] }));
	api.post.mockRejectedValueOnce(new ApiError(409, 'gpu_shared_volume_outside_attachment'));
	view();
	await screen.findByText('sets');
	await fireEvent.click(button(t('shared.join')));
	expect(api.post).toHaveBeenCalledWith(`${path}/v1/join`, {}, 'test', 'project', expect.any(Object));
	await screen.findByText(t('shared.errorOutside'));
});

it('deletes only after the exact name', async () => {
	api.get.mockResolvedValue(answer({ volumes: [volume({ members: [member({ step: 'left', status: 'error', last_error_code: 'gpu_shared_volume_not_empty' })] })] }));
	view();
	await screen.findByText(t('shared.errorNotEmpty'));
	await fireEvent.click(button(t('shared.remove')));
	const dialog = await screen.findByRole('dialog', { name: t('shared.remove') });
	const submit = within(dialog).getByRole('button', { name: t('shared.remove') }) as HTMLButtonElement;
	expect(submit.disabled).toBe(true);
	await fireEvent.input(within(dialog).getByRole('textbox', { name: t('volumes.confirmation') }), { target: { value: 'sets' } });
	await fireEvent.click(submit);
	expect(api.delete).toHaveBeenCalledWith(`${path}/v1`, 'test', 'project', expect.objectContaining({ jsonBody: { confirmation: 'sets' } }));
});

it('sends a member to the manager and lets the manager prepare after confirming the bookings', async () => {
	api.get.mockResolvedValue(answer({ node: none, volumes: [] }));
	const { unmount } = view();
	await screen.findByText(t('shared.askManager'));
	expect(screen.queryByRole('button', { name: t('shared.prepare') })).toBeNull();
	unmount();
	const affected = [{ id: 'r1', user: 'resident_a', starts_at: '2026-12-26T00:00:00Z', ends_at: '2026-12-27T00:00:00Z' }];
	api.get.mockResolvedValue(answer({ node: none, volumes: [], can_prepare: true, affected }));
	view();
	await screen.findByText(t('shared.nodeNone'));
	await fireEvent.click(button(t('shared.prepare')));
	const dialog = await screen.findByRole('dialog', { name: t('shared.prepare') });
	const submit = within(dialog).getByRole('button', { name: t('shared.prepare') }) as HTMLButtonElement;
	expect(submit.disabled).toBe(true);
	await fireEvent.click(within(dialog).getByRole('checkbox', { name: t('resize.acknowledge') }));
	await fireEvent.click(submit);
	expect(api.post).toHaveBeenCalledWith(`${path}/node`, { allow_restart: false, affected_ids: ['r1'] }, 'test', 'project', expect.any(Object));
});

it('shows why an instance cannot be prepared', async () => {
	api.get.mockResolvedValue(answer({
		node: { ready: false, status: 'error', step: 'prepare', last_error_code: 'gpu_shared_volume_kernel_needed' }, can_prepare: true, volumes: [],
	}));
	view();
	await screen.findByText(t('shared.errorKernel'));
});

it.each([
	['no_connection', 'shared.errorConnection'], ['address_table', 'shared.errorAddressTable'],
	['peer_address_pending', 'shared.errorPeerPending'], ['address_missing', 'shared.errorAddressMissing'],
] as const)('names the cause of a failed mount and offers to attach again: %s', async (code, message) => {
	api.get.mockResolvedValue(answer({ volumes: [volume({
		members: [member({ step: 'left', status: 'error', home_path: null, last_error_code: `gpu_shared_volume_${code}` })],
	})] }));
	view();
	await screen.findByText(t(message));
	expect(button(t('shared.join')).disabled).toBe(false);
});

it.each([
	['other_network', 'shared.errorNetwork'], ['address_unknown', 'shared.errorAddressUnknown'],
	['address_in_use', 'shared.errorAddressInUse'],
] as const)('tells the manager why the address of an instance is refused: %s', async (code, message) => {
	api.get.mockResolvedValue(answer({
		node: { ready: false, status: 'error', step: 'prepare', last_error_code: `gpu_shared_volume_${code}` }, can_prepare: true, volumes: [],
	}));
	view();
	await screen.findByText(t(message));
	expect(button(t('shared.prepare')).disabled).toBe(false);
});

it('tells the person who uses the volume how to end the state of an earlier address list', async () => {
	api.get.mockResolvedValue(answer({
		node: { ready: false, status: 'error', step: 'ready', last_error_code: 'gpu_shared_volume_address_pending' },
	}));
	view();
	await screen.findByText(t('shared.errorAddressPending'));
	expect(screen.queryByText(t('shared.askManager'))).toBeNull();
	expect(button(t('shared.leave')).disabled).toBe(false);
});

it('refuses everything new without the storage protection, and still lets a member go', async () => {
	api.get.mockResolvedValue(answer({ protected: false, can_prepare: true }));
	view();
	await screen.findByText(t('shared.errorProtection'));
	expect(button(t('shared.add')).disabled).toBe(true);
	expect(screen.queryByRole('button', { name: t('shared.prepare') })).toBeNull();
	expect(screen.queryByRole('button', { name: t('shared.join') })).toBeNull();
	expect(button(t('shared.leave')).disabled).toBe(false);
	expect(screen.getByRole('link', { name: t('shared.learn') }).getAttribute('href')).toBe('/services/shared-storage/overview');
});

it.each([
	['fencing', 'fence', 'fencing'], ['fence_unknown_client', 'fence', 'fenceUnproven'], ['fence_unavailable', 'fence', 'fenceUnproven'],
	['fenced', 'fenced', 'fenced'], ['peer_stalled', 'mount', 'peerStalled'], ['guard_missing', 'mounted', 'guardMissing'],
	['guard_failed', 'mount', 'guardFailed'], ['peer_unguarded', 'mount', 'peerUnguarded'], ['client_unknown', 'identify', 'clientUnknown'],
] as const)('explains the state %s of a member', async (code, step, key) => {
	api.get.mockResolvedValue(answer({ volumes: [volume({ members: [member({ step, status: 'working', last_error_code: `gpu_shared_volume_${code}` })] })] }));
	view();
	expect((await screen.findAllByText(t(`shared.${key}`))).length).toBeGreaterThan(0);
});
