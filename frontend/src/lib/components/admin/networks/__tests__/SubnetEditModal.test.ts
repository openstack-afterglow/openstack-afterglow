import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { setLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/admin-network';

const { patch, get } = vi.hoisted(() => ({ patch: vi.fn(), get: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { patch, get },
	ApiError: class ApiError extends Error {
		constructor(public status: number, message: string, public code?: string) { super(message); }
	},
}));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'tok', userId: 'u', projectId: 'p' }) }));
import { ApiError } from '$lib/api/client';
import SubnetEditModal from '../SubnetEditModal.svelte';
import SubnetIpInventory from '../SubnetIpInventory.svelte';
import { subnetFixture } from './subnetFixture';

const saveButton = () => screen.getByRole('button', { name: t('subnetEdit.save') }) as HTMLButtonElement;
function open() {
	const props = { subnet: subnetFixture, onClose: vi.fn(), onSaved: vi.fn() };
	render(SubnetEditModal, props);
	return props;
}
beforeEach(() => { patch.mockReset(); get.mockReset(); setLocale('en'); });

describe('SubnetEditModal', () => {
	it('cannot save without a change', () => {
		open();
		expect(saveButton().disabled).toBe(true);
	});

	it('sends only changed fields with the revision that was opened', async () => {
		patch.mockResolvedValueOnce(null);
		const { onSaved } = open();
		await fireEvent.input(screen.getByLabelText(`${t('subnetDetailPage.endIp')} 1`), { target: { value: '10.200.0.254' } });
		await fireEvent.click(screen.getByRole('button', { name: t('subnetEdit.addPool') }));
		await fireEvent.input(screen.getByLabelText(`${t('subnetDetailPage.startIp')} 2`), { target: { value: '10.200.0.3' } });
		await fireEvent.input(screen.getByLabelText(`${t('subnetDetailPage.endIp')} 2`), { target: { value: '10.200.0.5' } });
		await fireEvent.click(saveButton());
		await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
		expect(patch).toHaveBeenCalledWith('/api/v1/admin/subnets/sub-100', {
			allocation_pools: [{ start: '10.200.0.10', end: '10.200.0.254' }, { start: '10.200.0.3', end: '10.200.0.5' }],
			expected_revision: 7,
		}, 'tok', 'p');
	});

	it('removes the gateway with null and warns about connectivity', async () => {
		patch.mockResolvedValueOnce(null);
		open();
		expect(screen.queryByText(t('subnetEdit.warning'))).toBeNull();
		await fireEvent.input(screen.getByLabelText(t('subnetDetailPage.gatewayIp')), { target: { value: '' } });
		expect(screen.getByText(t('subnetEdit.warning'))).toBeTruthy();
		await fireEvent.click(saveButton());
		await waitFor(() => expect(patch).toHaveBeenCalled());
		expect(patch.mock.calls[0][1]).toEqual({ gateway_ip: null, expected_revision: 7 });
	});

	it.each([
		[new ApiError(409, 'raw', 'subnet_revision_conflict'), () => t('subnetEdit.conflict')],
		[new ApiError(409, 'Gateway ip in use by port p-1'), () => 'Gateway ip in use by port p-1'],
		[new ApiError(422, 'raw'), () => t('subnetEdit.invalid')],
		[new ApiError(502, 'raw', 'subnet_update_outcome_unknown'), () => t('subnetEdit.unknown')],
	])('keeps the form open and explains a failure (%#)', async (reason, expected) => {
		patch.mockRejectedValueOnce(reason);
		const { onSaved } = open();
		await fireEvent.input(screen.getByLabelText(t('subnetDetailPage.subnetName')), { target: { value: 'renamed' } });
		await fireEvent.click(saveButton());
		expect(await screen.findByText(expected())).toBeTruthy();
		expect(onSaved).not.toHaveBeenCalled();
		expect((screen.getByLabelText(t('subnetDetailPage.subnetName')) as HTMLInputElement).value).toBe('renamed');
	});

	it('opens from the detail page and reloads it after saving', async () => {
		get.mockResolvedValueOnce(subnetFixture).mockResolvedValueOnce({ ...subnetFixture, name: 'renamed', revision_number: 8 });
		patch.mockResolvedValueOnce(null);
		render(SubnetIpInventory, { subnetId: 'sub-100', standalone: true });
		await screen.findByText('sub-100');
		await fireEvent.click(screen.getByRole('button', { name: t('subnetEdit.action') }));
		await fireEvent.input(screen.getByLabelText(t('subnetDetailPage.subnetName')), { target: { value: 'renamed' } });
		await fireEvent.click(saveButton());
		await screen.findByText('renamed');
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(get).toHaveBeenLastCalledWith('/api/v1/admin/subnets/sub-100', 'tok', 'p', { refresh: true });
	});
});
