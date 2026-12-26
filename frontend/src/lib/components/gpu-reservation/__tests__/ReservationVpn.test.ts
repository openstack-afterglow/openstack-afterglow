import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { VpnGateway, VpnOverview, VpnProfile, VpnResident } from '$lib/types/gpuVpn';

const mocks = vi.hoisted(() => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }, confirm: vi.fn(),
}));
vi.mock('$lib/api/client', () => ({ api: mocks.api }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/auth', async () => {
	const { derived, writable } = await import('svelte/store');
	const auth = writable({ token: 'session', projectId: 'project', userId: 'alice', sessionId: 's1', canWrite: true });
	return { auth, canWrite: derived(auth, ($auth) => $auth.canWrite), getAuthVerificationEpoch: () => 0 };
});

import { ApiError } from '$lib/api/errors';
import { t } from '$lib/i18n/ns/gpu-vpn';
import { auth } from '$lib/stores/auth';
import ReservationVpn from '../ReservationVpn.svelte';

const { api, confirm } = mocks;
const BASE = '/api/v1/gpu-reservations/vpn';
const KEY = 'PRIVATE-KEY-MATERIAL';
const resident = (values: Partial<VpnResident> = {}): VpnResident => ({
	resident_id: 'vm-a', name: 'vm-a', ready: true, enabled: true, required: true, manager_enabled: false, ports: [22],
	gateway_id: 'gw', network_known: true, access: 'active', address: '10.0.0.11', ssh_command: 'ssh alice@10.0.0.11', ...values,
});
const profile = (values: Partial<VpnProfile> = {}): VpnProfile => ({
	state: 'ready', last_error_code: null, resident_ids: ['vm-a'], active: true, can_download: true, downloaded: false, file_outdated: false, ...values,
});
const gateway = (values: Partial<VpnGateway> = {}): VpnGateway => ({
	gateway_id: 'gw', state: 'ready', last_error_code: null, unused: false, profile: profile(), ...values,
});
const overview = (values: Partial<VpnOverview> = {}): VpnOverview => ({
	available: true, private_only_available: true, can_manage: false, residents: [resident()], gateways: [gateway()], ...values,
});
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const title = () => screen.queryByRole('heading', { name: t('title') });

beforeEach(() => {
	vi.resetAllMocks();
	auth.update((state) => ({ ...state, token: 'session', userId: 'alice', canWrite: true }));
	api.get.mockResolvedValue(overview());
	confirm.mockResolvedValue(true);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it.each([
	['Waygate is off or too old', () => api.get.mockResolvedValue(overview({ available: false }))],
	['the status cannot be read', () => api.get.mockRejectedValue(new ApiError(500, 'boom'))],
	['the viewer has nothing to connect to', () => api.get.mockResolvedValue(overview({ residents: [], gateways: [] }))],
])('stays hidden when %s', async (_name, arrange) => {
	arrange();
	render(ReservationVpn);
	await waitFor(() => expect(api.get).toHaveBeenCalled());
	await tick();
	expect(title()).toBeNull();
});

it('says that a directly reachable instance needs no VPN', async () => {
	api.get.mockResolvedValue(overview({
		residents: [resident({ enabled: false, required: false, gateway_id: null, address: null, ssh_command: null })], gateways: [],
	}));
	render(ReservationVpn);
	expect(await screen.findByText(t('direct', { names: 'vm-a' }))).toBeTruthy();
	expect(screen.queryByRole('button')).toBeNull();
});

it('saves the only copy as a file and never renders the key', async () => {
	let saved: Blob | undefined;
	const create = vi.fn((blob: Blob) => { saved = blob; return 'blob:file'; });
	vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = vi.fn(); });
	const clicked: string[] = [];
	const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { clicked.push(this.download); });
	api.post.mockResolvedValue({ filename: 'agvpn-1.conf', config: `PrivateKey = ${KEY}` });
	const { container } = render(ReservationVpn);
	expect(await screen.findByText(t('profile.once'))).toBeTruthy();
	api.get.mockResolvedValue(overview({ gateways: [gateway({ profile: profile({ can_download: false, downloaded: true }) })] }));
	await fireEvent.click(button(t('profile.download')));
	expect(await screen.findByText(t('profile.downloaded'))).toBeTruthy();
	expect(api.post).toHaveBeenCalledExactlyOnceWith(`${BASE}/gateways/gw/profile/configuration`, {}, 'session', 'project',
		{ replayOnUnauthorized: false, cache: 'no-store' });
	expect(clicked).toEqual(['agvpn-1.conf']);
	expect(saved?.size).toBe(`PrivateKey = ${KEY}`.length);
	expect(container.innerHTML).not.toContain(KEY);
	expect(screen.queryByRole('button', { name: t('profile.download') })).toBeNull();
	click.mockRestore();
});

it('discards a file that arrives after another person signed in', async () => {
	const create = vi.fn();
	vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = vi.fn(); });
	const answer = Promise.withResolvers<{ filename: string; config: string }>();
	api.post.mockReturnValue(answer.promise);
	render(ReservationVpn);
	await screen.findByText('vm-a');
	await fireEvent.click(button(t('profile.download')));
	api.get.mockResolvedValue(overview({ residents: [resident({ resident_id: 'vm-b', name: 'vm-b' })], gateways: [gateway({ profile: null })] }));
	auth.update((state) => ({ ...state, userId: 'bob' }));
	answer.resolve({ filename: 'agvpn-1.conf', config: KEY });
	expect(await screen.findByText('vm-b')).toBeTruthy();
	expect(screen.queryByText('vm-a')).toBeNull();
	expect(create).not.toHaveBeenCalled();
});

it('reissues only after confirmation and explains an outdated file', async () => {
	api.get.mockResolvedValue(overview({ gateways: [gateway({ profile: profile({ can_download: false, downloaded: true, file_outdated: true }) })] }));
	api.post.mockResolvedValue(overview({ gateways: [gateway({ profile: profile({ state: 'working', can_download: false }) })] }));
	confirm.mockResolvedValueOnce(false);
	render(ReservationVpn);
	expect(await screen.findByText(t('profile.outdated'))).toBeTruthy();
	await fireEvent.click(button(t('profile.reissue')));
	expect(api.post).not.toHaveBeenCalled();
	await fireEvent.click(button(t('profile.reissue')));
	await waitFor(() => expect(api.post).toHaveBeenCalledWith(`${BASE}/gateways/gw/profile/reissue`, {}, 'session', 'project', { replayOnUnauthorized: false }));
	expect(confirm).toHaveBeenLastCalledWith(t('profile.reissueConfirm'), { confirmLabel: t('profile.reissue') });
});

it('applies a changed selection and blocks the download until it is applied', async () => {
	const residents = [resident(), resident({ resident_id: 'vm-b', name: 'vm-b', access: 'scheduled' })];
	api.get.mockResolvedValue(overview({ residents }));
	api.put.mockResolvedValue(overview({ residents, gateways: [gateway({ profile: profile({ resident_ids: ['vm-a', 'vm-b'] }) })] }));
	render(ReservationVpn);
	await fireEvent.click(await screen.findByRole('checkbox', { name: /vm-b/ }));
	expect(button(t('profile.download')).disabled).toBe(true);
	api.get.mockResolvedValue(overview({ residents, gateways: [gateway({ profile: profile({ resident_ids: ['vm-a', 'vm-b'] }) })] }));
	await fireEvent.click(button(t('apply')));
	await waitFor(() => expect(api.put).toHaveBeenCalledWith(`${BASE}/gateways/gw/profile`, { resident_ids: ['vm-a', 'vm-b'] }, 'session', 'project', { replayOnUnauthorized: false }));
	await waitFor(() => expect(screen.queryByRole('button', { name: t('apply') })).toBeNull());
	expect(button(t('profile.download')).disabled).toBe(false);
});

it.each([
	['unsupported', null, 'gateway.unsupported'],
	['failed', 'gpu_vpn_gateway_failed', 'gateway.failed'],
	['working', null, 'gateway.working'],
] as const)('offers no file while the gateway is %s', async (state, code, text) => {
	api.get.mockResolvedValue(overview({ gateways: [gateway({ state, last_error_code: code, profile: profile({ can_download: false, active: false }) })] }));
	render(ReservationVpn);
	expect(await screen.findByText(t(text))).toBeTruthy();
	expect(screen.queryByRole('button')).toBeNull();
});

it('prepares a gateway for a booked instance and localizes the refusal', async () => {
	api.get.mockResolvedValue(overview({ residents: [resident({ gateway_id: null })], gateways: [] }));
	api.post.mockRejectedValue(new ApiError(403, 'gpu_vpn_project_membership_required'));
	render(ReservationVpn);
	await fireEvent.click(await screen.findByRole('button', { name: `${t('gateway.prepare')} vm-a` }));
	expect(await screen.findByText(t('error.membership'))).toBeTruthy();
	expect(api.post).toHaveBeenCalledWith(`${BASE}/gateways`, { resident_id: 'vm-a' }, 'session', 'project', { replayOnUnauthorized: false });
	expect(document.body.textContent).not.toContain('gpu_vpn_');
});

it('is read-only without write permission', async () => {
	auth.update((state) => ({ ...state, canWrite: false }));
	render(ReservationVpn);
	await screen.findByText('vm-a');
	expect(screen.queryByRole('button')).toBeNull();
	expect((screen.getByRole('group') as HTMLFieldSetElement).disabled).toBe(true);
});

it('lets a manager change ports but not switch off a required VPN', async () => {
	api.get.mockResolvedValue(overview({ can_manage: true, residents: [resident({ access: null, ports: [22, 8888] })], gateways: [gateway({ profile: null })] }));
	api.put.mockResolvedValue(overview({ can_manage: true }));
	render(ReservationVpn);
	await fireEvent.click(await screen.findByRole('button', { name: t('manage.settingsFor', { name: 'vm-a' }) }));
	const dialog = within(await screen.findByRole('dialog'));
	expect((dialog.getByRole('checkbox') as HTMLInputElement).disabled).toBe(true);
	const ports = dialog.getByRole('textbox') as HTMLInputElement;
	expect(ports.value).toBe('8888');
	const save = dialog.getByRole('button', { name: t('manage.save') }) as HTMLButtonElement;
	for (const wrong of ['0', '70000', 'http', Array.from({ length: 11 }, (_, n) => 9000 + n).join()]) {
		await fireEvent.input(ports, { target: { value: wrong } });
		expect(save.disabled).toBe(true);
	}
	await fireEvent.input(ports, { target: { value: '8888, 6006' } });
	await fireEvent.click(save);
	await waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/v1/gpu-reservations/resident-instances/vm-a/vpn', { enabled: false, ports: [8888, 6006] },
		'session', 'project', { replayOnUnauthorized: false }));
});

it('lets a manager delete an unused gateway after confirmation', async () => {
	api.get.mockResolvedValue(overview({ can_manage: true, residents: [], gateways: [gateway({ unused: true, profile: null })] }));
	api.delete.mockResolvedValue(overview({ can_manage: true, residents: [], gateways: [] }));
	render(ReservationVpn);
	await fireEvent.click(await screen.findByRole('button', { name: t('manage.remove') }));
	await waitFor(() => expect(api.delete).toHaveBeenCalledWith(`${BASE}/gateways/gw`, 'session', 'project', { replayOnUnauthorized: false }));
	expect(confirm).toHaveBeenCalledWith(t('manage.removeConfirm'), { confirmLabel: t('manage.remove') });
});

it('lets a manager replace a gateway in use that stopped confirming its limits', async () => {
	api.get.mockResolvedValue(overview({
		can_manage: true, residents: [resident({ access: null })],
		gateways: [gateway({ state: 'unsupported', last_error_code: 'gpu_vpn_withdrawal_unconfirmed', profile: null })],
	}));
	render(ReservationVpn);
	expect(await screen.findByText(t('error.closing'))).toBeTruthy();
	expect(screen.getByText(t('gateway.unsupported'))).toBeTruthy();
	expect(button(t('manage.remove')).disabled).toBe(false);
});

it('explains an instance address that the gateway refused', async () => {
	api.get.mockResolvedValue(overview({ gateways: [gateway({ profile: profile({ last_error_code: 'gpu_vpn_destination_refused' }) })] }));
	render(ReservationVpn);
	expect(await screen.findByText(t('error.addressRefused'))).toBeTruthy();
	expect(document.body.textContent).not.toContain('gpu_vpn_');
});

it('looks again when the bookings change and faster while work is in progress', async () => {
	vi.useFakeTimers();
	api.get.mockResolvedValue(overview({ gateways: [gateway({ state: 'working', profile: null })] }));
	const { rerender, unmount } = render(ReservationVpn, { refreshKey: 'a' });
	await vi.advanceTimersByTimeAsync(0);
	expect(api.get).toHaveBeenCalledTimes(1);
	await rerender({ refreshKey: 'b' });
	await vi.advanceTimersByTimeAsync(0);
	expect(api.get).toHaveBeenCalledTimes(2);
	api.get.mockResolvedValue(overview());
	await vi.advanceTimersByTimeAsync(5000);
	expect(api.get).toHaveBeenCalledTimes(3);
	await vi.advanceTimersByTimeAsync(5000);
	expect(api.get).toHaveBeenCalledTimes(3);
	unmount();
	await vi.advanceTimersByTimeAsync(60_000);
	expect(api.get).toHaveBeenCalledTimes(3);
});
