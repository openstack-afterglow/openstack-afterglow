import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { t as tcommon } from '$lib/i18n/ns/common';
import { t as te } from '$lib/i18n/ns/gpu-external';
import { t } from '$lib/i18n/ns/gpu-leave';
import { auth } from '$lib/stores/auth';
import type { ResidentInstance } from '$lib/types/gpuReservation';
import type { DisconnectPreview, DisconnectStatus } from '$lib/types/residentLeave';
import ResidentDisconnect from '../ResidentDisconnect.svelte';
import ResidentDisconnectStatus from '../ResidentDisconnectStatus.svelte';
import ResidentLeave from '../ResidentLeave.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn() }));
vi.mock('$lib/api/client', async () => ({ api, ApiError: (await import('$lib/api/errors')).ApiError }));
const path = '/api/v1/gpu-reservations/resident-instances/metal/disconnect';
const KEY = `ssh-ed25519 ${'A'.repeat(68)}`;
const initialAuth = get(auth);
const server: ResidentInstance = { resident_id: 'metal', name: 'metal', management: 'external', gpu_profile: '', gpu_count: 0, status: 'ready', ready: true };
const seen: DisconnectPreview = {
	resident_id: 'metal', kind: 'external', confirmation_name: 'metal', disconnecting: false, reachable: true, error_code: null, can_abandon: false,
	blockers: [], management_account: 'agm_1a2b3c4d5e', management: 'delete', management_reason: null, accounts: ['ag-alice', 'ag-bob'],
	logins: ['person1'], login_user: null, needs_key: false, private_only: false, shared_volumes: false, packages: false,
	cleanup_command: 'sudo bash -s -- manual', bookings: [],
};
const booking = { id: 'b1', user: 'ag-alice', status: 'active', starts_at: '2026-12-26T00:00:00Z', ends_at: '2026-12-26T02:00:00Z', access_open: true };
let preview: DisconnectPreview;
const onchanged = vi.fn();

beforeEach(() => {
	vi.resetAllMocks();
	preview = seen;
	auth.set({ ...initialAuth, token: 'test', projectId: 'gpu', availableProjects: [{ id: 'gpu', name: 'GPU lanes' }], userId: 'manager' });
	api.get.mockImplementation(async () => preview);
	api.post.mockResolvedValue({});
});
afterEach(() => { cleanup(); auth.set(initialAuth); });

async function open(changes: Partial<DisconnectPreview> = {}, resident = server) {
	preview = { ...seen, ...changes };
	render(ResidentDisconnect, { resident, onchanged });
	const dialog = within(await screen.findByRole('dialog', { name: t('disconnect.title', { name: 'metal' }) }));
	const field = new RegExp(`^${tcommon('confirmText.label')}`);
	await dialog.findByLabelText(field);
	const button = (name: string) => dialog.getByRole('button', { name }) as HTMLButtonElement;
	const box = (name: string) => dialog.getByRole('checkbox', { name }) as HTMLInputElement;
	const input = () => dialog.getByLabelText(field) as HTMLInputElement;
	return { dialog, button, box, input, type: (value: string) => fireEvent.input(input(), { target: { value } }) };
}

describe('disconnecting a server that answers', () => {
	it('lists what goes and what stays, and keeps the homes unless told otherwise', async () => {
		const { dialog, button, box, type } = await open();
		expect(dialog.getByText(t('disconnect.external'))).toBeTruthy();
		for (const text of [
			t('removes.accounts', { count: 2, accounts: 'ag-alice, ag-bob' }), t('removes.settings'), t('removes.management', { account: seen.management_account }),
			t('keeps.homes', { count: 2 }), t('keeps.existing'),
		]) expect(dialog.getByText(text)).toBeTruthy();
		// Nothing of a cloud belongs to an external server.
		expect(dialog.queryByText(t('removes.cloud'))).toBeNull();
		expect(dialog.queryByText(t('keeps.instance'))).toBeNull();
		expect(box(t('homes.option', { count: 2 })).checked).toBe(false);
		await type('Metal');
		expect(button(t('action.disconnect')).disabled).toBe(true);
		await type('metal');
		await fireEvent.click(button(t('action.disconnect')));
		await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith(path, { confirmation: 'metal', delete_homes: false }, 'test', 'gpu'));
		await waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
		expect(api.delete).not.toHaveBeenCalled();
		expect(screen.queryByRole('dialog')).toBeNull();
	});

	it('asks for the name again before homes are deleted', async () => {
		const { dialog, button, box, input, type } = await open();
		await type('metal');
		await fireEvent.click(box(t('homes.option', { count: 2 })));
		expect(input().value).toBe('');
		expect(button(t('action.disconnect')).disabled).toBe(true);
		expect(dialog.getByText(t('homes.warning'))).toBeTruthy();
		expect(dialog.getByText(t('removes.homes', { count: 2 }))).toBeTruthy();
		expect(dialog.queryByText(t('keeps.homes', { count: 2 }))).toBeNull();
		await type('metal');
		await fireEvent.click(button(t('action.disconnect')));
		await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith(path, { confirmation: 'metal', delete_homes: true }, 'test', 'gpu'));
	});

	it('gives every reason that stands in the way and does not send anything', async () => {
		const { dialog, button, type } = await open({ blockers: ['bookings', 'package_running', 'data_attached'], bookings: [booking] });
		for (const text of [t('blocker.bookings'), t('blocker.package_running'), t('blocker.data_attached')]) expect(dialog.getByText(text)).toBeTruthy();
		await type('metal');
		expect(button(t('action.disconnect')).disabled).toBe(true);
	});

	it('says that an account from before stays, and why', async () => {
		const { dialog } = await open({ management: 'keep', management_reason: 'existing', accounts: [] });
		expect(dialog.getByText(t('removes.key', { account: seen.management_account }))).toBeTruthy();
		expect(dialog.getByText(t('reason.existing'))).toBeTruthy();
		expect(dialog.queryByRole('checkbox')).toBeNull();
	});

	it('shows a refusal, reads everything again and forgets the name', async () => {
		const { dialog, button, input, type } = await open();
		await type('metal');
		api.post.mockImplementationOnce(async () => {
			preview = { ...seen, blockers: ['bookings'], bookings: [booking] };
			throw new ApiError(409, 'gpu_resident_disconnect_bookings');
		});
		await fireEvent.click(button(t('action.disconnect')));
		await waitFor(() => expect(dialog.getAllByText(t('blocker.bookings'))).toHaveLength(2));
		expect(input().value).toBe('');
		expect(onchanged).not.toHaveBeenCalled();
	});
});

describe('disconnecting an instance of this cloud', () => {
	const instance: ResidentInstance = { ...server, management: 'managed', project_id: 'gpu', instance_id: 'server' };

	it('says that the instance and its disks stay', async () => {
		const { dialog } = await open({ kind: 'managed', private_only: true }, instance);
		for (const text of [t('disconnect.internal'), t('removes.cloud'), t('keeps.instance'), t('privateOnly')]) expect(dialog.getByText(text)).toBeTruthy();
	});

	it('needs a key when nobody but Afterglow could log in afterwards', async () => {
		const { dialog, button, type } = await open({ kind: 'managed', logins: [], needs_key: true, login_user: 'ubuntu' }, instance);
		await type('metal');
		expect(button(t('action.disconnect')).disabled).toBe(true);
		const key = dialog.getByRole('textbox', { name: new RegExp(t('key.label', { account: 'ubuntu' })) });
		await fireEvent.input(key, { target: { value: 'not a key' } });
		expect(button(t('action.disconnect')).disabled).toBe(true);
		await fireEvent.input(key, { target: { value: `${KEY} me@home\n` } });
		await fireEvent.click(button(t('action.disconnect')));
		await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith(path, { confirmation: 'metal', delete_homes: false, ssh_public_key: `${KEY} me@home` }, 'test', 'gpu'));
	});

	it('is refused when there is no account for such a key', async () => {
		const { dialog, button, type } = await open({ kind: 'managed', logins: [], needs_key: true, login_user: null }, instance);
		expect(dialog.getByText(t('key.none'))).toBeTruthy();
		await type('metal');
		expect(button(t('action.disconnect')).disabled).toBe(true);
	});
});

describe('a server that cannot be reached', () => {
	it('is let go only after agreeing, with what stays and the command that cleans it', async () => {
		const { dialog, button, box, type } = await open({ reachable: false, error_code: 'gpu_external_unreachable', can_abandon: true, blockers: ['bookings'], bookings: [booking] });
		expect(dialog.getByText(te('removal.management', { account: seen.management_account }))).toBeTruthy();
		expect(dialog.getByText(te('removal.open', { accounts: 'ag-alice' }))).toBeTruthy();
		expect(dialog.getByText('sudo bash -s -- manual')).toBeTruthy();
		await type('metal');
		expect(button(t('abandon.submit')).disabled).toBe(true);
		await fireEvent.click(box(te('removal.force')));
		await type('metal');
		await fireEvent.click(button(t('abandon.submit')));
		await waitFor(() => expect(api.post).toHaveBeenCalledExactlyOnceWith(`${path}/abandon`, { confirmation: 'metal', booking_ids: ['b1'] }, 'test', 'gpu'));
	});

	it('still waits for what cannot end together with it', async () => {
		const { dialog, button, box, type } = await open({ reachable: false, can_abandon: true, blockers: ['bookings', 'resizing'] });
		expect(dialog.getByText(t('blocker.resizing'))).toBeTruthy();
		expect(dialog.queryByText(t('blocker.bookings'))).toBeNull();
		await fireEvent.click(box(te('removal.force')));
		await type('metal');
		expect(button(t('abandon.submit')).disabled).toBe(true);
	});
});

describe('progress and result', () => {
	const show = (status: Partial<DisconnectStatus>, props = {}) => {
		api.get.mockResolvedValue({ state: 'running', error_code: null, name: 'metal', step: 'clean', report: null, ...status });
		return render(ResidentDisconnectStatus, { residentId: 'metal', management: 'external', token: 'test', projectId: 'gpu', ...props });
	};

	it('shows the step and a problem while it goes on', async () => {
		show({ step: 'finish', error_code: 'gpu_resident_disconnect_login_remains' });
		expect(await screen.findByText(new RegExp(t('step.finish')))).toBeTruthy();
		expect(screen.getByText(t('error.login_remains'))).toBeTruthy();
	});

	it('shows where the homes are now', async () => {
		show({ state: 'done', step: null, abandoned: false, report: {
			removed: [{ what: 'account', name: 'ag-alice' }], kept: [{ what: 'home', name: 'ag-alice', path: '/home/afterglow-kept/ag-alice.1007' }],
			logins: ['person1', 'person2'], management: 'delete', reason: null,
		} });
		expect(await screen.findByText(t('result.done', { name: 'metal' }))).toBeTruthy();
		expect(screen.getByText(/\/home\/afterglow-kept\/ag-alice\.1007/)).toBeTruthy();
		expect(screen.getByText(t('result.managementRemoved'))).toBeTruthy();
		expect(screen.getByText(t('result.logins', { accounts: 'person1, person2' }))).toBeTruthy();
	});

	it('does not report the final cleanup as verified by a refused login', async () => {
		show({ state: 'done', step: null, guest_cleanup_unverified: true, report: {
			removed: [{ what: 'account', name: 'ag-alice' }], kept: [], logins: null, management: 'delete', reason: null,
		} });
		expect(await screen.findByText(t('result.guestUnverified'))).toBeTruthy();
		expect(screen.getByText(t('item.account', { name: 'ag-alice' }))).toBeTruthy();
		expect(screen.queryByText(t('result.managementRemoved'))).toBeNull();
	});

	it('does not claim a clean server after it was let go', async () => {
		show({ state: 'done', step: null, abandoned: true, report: { removed: [{ what: 'account', name: 'ag-alice' }], kept: [], logins: null, management: 'delete', reason: null } });
		expect(await screen.findByText(t('abandon.done', { name: 'metal' }))).toBeTruthy();
		expect(screen.queryByText(t('result.managementRemoved'))).toBeNull();
	});

	it('shows nothing for something that never was', async () => {
		api.get.mockRejectedValue(new ApiError(404, 'gpu_resident_not_found'));
		const { container } = render(ResidentDisconnectStatus, { residentId: 'metal', token: 'test', projectId: 'gpu' });
		await waitFor(() => expect(api.get).toHaveBeenCalledOnce());
		expect(container.textContent?.trim()).toBe('');
	});
});

describe('the two ways on the detail page', () => {
	it.each([['managed', 2], ['linked', 1], ['external', 1]] as const)('a %s one has %i', async (management, count) => {
		render(ResidentLeave, { resident: { ...server, management }, projects: [], onchanged });
		expect(screen.getAllByRole('button')).toHaveLength(count);
		expect(screen.getByRole('button', { name: t('action.disconnect') })).toBeTruthy();
		expect(screen.queryByRole('button', { name: t('action.delete') }) !== null).toBe(count === 2);
		await fireEvent.click(screen.getByRole('button', { name: t('action.disconnect') }));
		const dialog = within(await screen.findByRole('dialog', { name: t('disconnect.title', { name: 'metal' }) }));
		await fireEvent.click(dialog.getByRole('button', { name: tcommon('actions.cancel') }));
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		expect(api.post).not.toHaveBeenCalled();
	});
});
