import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get, writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn(), uploadWithProgress: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { ...mocks, withExperience() { return this; } },
	ApiError: class ApiError extends Error { status = 500; },
}));
vi.mock('$lib/stores/auth', async () => ({
	auth: writable({ token: 'token', projectId: 'project-a', userId: 'user', roles: [] as string[] }),
	authReady: writable(true), projectSwitching: writable(false), canWrite: writable(true),
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
	createAutoRefresh: () => ({ active: false, intervalSeconds: 30, intervalOptions: [15, 30, 60] }),
}));

import { auth } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/images-keys';
import { t as tc } from '$lib/i18n/ns/common';
import { resetWizard, wizard, wizardOpen } from '$lib/stores/wizard';
import { p2vImageProblem } from '$lib/utils/p2vImage';
import Page from '../../../../../routes/dashboard/compute/images/+page.svelte';

function rawDisk(): Uint8Array<ArrayBuffer> {
	const bytes = new Uint8Array(1024);
	bytes.set([0x55, 0xaa], 510);
	return bytes;
}

function qcow2(edit: (view: DataView) => void = () => {}): Uint8Array<ArrayBuffer> {
	const bytes = new Uint8Array(1024);
	const view = new DataView(bytes.buffer);
	view.setUint32(0, 0x514649fb);
	view.setUint32(4, 3);
	edit(view);
	return bytes;
}

describe('p2vImageProblem', () => {
	it.each([
		['raw disk', rawDisk(), 'raw', null],
		['single qcow2', qcow2(), 'qcow2', null],
		['partition or blank file', new Uint8Array(1024), 'raw', 'notWholeDisk'],
		['truncated file', new Uint8Array(10), 'raw', 'notWholeDisk'],
		['qcow2 declared as raw', qcow2(view => view.setUint16(510, 0x55aa)), 'raw', 'notWholeDisk'],
		['raw declared as qcow2', rawDisk(), 'qcow2', 'notQcow2'],
		['backing file', qcow2(view => view.setBigUint64(8, 512n)), 'qcow2', 'externalReference'],
		['external data file', qcow2(view => view.setUint32(76, 4)), 'qcow2', 'externalReference'],
	] as const)('%s', async (_name, bytes, format, expected) => {
		expect(await p2vImageProblem(new File([bytes], 'disk.img'), format)).toBe(expected);
	});
});

describe('images page P2V import', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		mocks.get.mockResolvedValue([]);
		auth.update(state => ({ ...state, projectId: 'project-a' }));
		resetWizard();
		wizardOpen.set(false);
		vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })));
	});
	afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

	async function openDialog() {
		render(Page);
		await fireEvent.click(screen.getByRole('button', { name: t('imagesPage.importP2v') }));
		return within(await screen.findByRole('dialog', { name: t('p2vImport.title') }));
	}

	async function fill(dialog: Awaited<ReturnType<typeof openDialog>>, bytes = rawDisk(), filename = 'web-server.raw') {
		await fireEvent.change(dialog.getByLabelText(t('p2vImport.fileLabel'), { exact: false }), {
			target: { files: [new File([bytes], filename)] },
		});
		await fireEvent.change(dialog.getByLabelText(t('p2vImport.firmwareLabel'), { exact: false }), { target: { value: 'uefi' } });
		await fireEvent.click(dialog.getByRole('checkbox'));
	}

	const submit = (dialog: Awaited<ReturnType<typeof openDialog>>) =>
		fireEvent.click(dialog.getByRole('button', { name: t('p2vImport.submit') }));

	it('uploads privately and hands the created image to the VM wizard', async () => {
		mocks.uploadWithProgress.mockReturnValue({ promise: Promise.resolve({ id: 'img-p2v' }), abort: vi.fn() });
		wizard.update(state => ({ ...state, step: 5, bootSource: 'volume', bootVolumeId: 'old', bootVolumeName: 'old' }));
		const dialog = await openDialog();
		// Visibility is not a choice in this dialog.
		expect(dialog.queryByLabelText(t('uploadModal.visibility'))).toBeNull();
		await fill(dialog);
		await submit(dialog);

		await waitFor(() => expect(mocks.uploadWithProgress).toHaveBeenCalledOnce());
		const [path, body, , token, projectId] = mocks.uploadWithProgress.mock.calls[0];
		expect(path).toBe('/api/v1/images');
		expect([token, projectId]).toEqual(['token', 'project-a']);
		const fields = Object.fromEntries([...(body as FormData)].filter(([key]) => key !== 'file'));
		expect(fields).toEqual({
			name: 'web-server:latest', disk_format: 'raw', visibility: 'private', hw_firmware_type: 'uefi', import_source: 'p2v',
		});

		await fireEvent.click(await screen.findByRole('button', { name: t('p2vImport.ready.createVm') }));
		expect(get(wizardOpen)).toBe(true);
		expect(get(wizard)).toMatchObject({
			step: 2, bootSource: 'image', imageId: 'img-p2v', imageName: 'web-server:latest', bootVolumeId: null,
		});
	});

	it('requires an explicit firmware choice and the offline-capture confirmation', async () => {
		const dialog = await openDialog();
		await fireEvent.change(dialog.getByLabelText(t('p2vImport.fileLabel'), { exact: false }), {
			target: { files: [new File([rawDisk()], 'web.raw')] },
		});
		await submit(dialog);
		expect(dialog.getByRole('alert').textContent).toContain(t('p2vImport.firmwareRequired'));
		await fireEvent.change(dialog.getByLabelText(t('p2vImport.firmwareLabel'), { exact: false }), { target: { value: 'bios' } });
		await submit(dialog);
		expect(dialog.getByRole('alert').textContent).toContain(t('p2vImport.confirmRequired'));
		expect(mocks.uploadWithProgress).not.toHaveBeenCalled();
	});

	it('refuses a partition-only file without starting the upload', async () => {
		const dialog = await openDialog();
		await fill(dialog, new Uint8Array(1024));
		await submit(dialog);
		await waitFor(() => expect(dialog.getByRole('alert').textContent).toContain(t('p2vImport.notWholeDisk')));
		expect(mocks.uploadWithProgress).not.toHaveBeenCalled();
	});

	it('does not offer an image imported into another project after a switch', async () => {
		const upload = Promise.withResolvers<{ id: string }>();
		mocks.uploadWithProgress.mockReturnValue({ promise: upload.promise, abort: vi.fn() });
		const dialog = await openDialog();
		await fill(dialog);
		await submit(dialog);
		await waitFor(() => expect(mocks.uploadWithProgress).toHaveBeenCalledOnce());
		auth.update(state => ({ ...state, projectId: 'project-b' }));
		upload.resolve({ id: 'img-a' });
		await new Promise(resolve => setTimeout(resolve, 0));
		expect(screen.queryByRole('button', { name: t('p2vImport.ready.createVm') })).toBeNull();
	});

	it('clears the form when canceled', async () => {
		const dialog = await openDialog();
		await fill(dialog);
		await fireEvent.click(dialog.getByRole('button', { name: tc('actions.cancel') }));
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		await fireEvent.click(screen.getByRole('button', { name: t('imagesPage.importP2v') }));
		const reopened = within(await screen.findByRole('dialog'));
		expect((reopened.getByRole('checkbox') as HTMLInputElement).checked).toBe(false);
		expect((reopened.getByLabelText(t('p2vImport.firmwareLabel'), { exact: false }) as HTMLSelectElement).value).toBe('');
	});
});
