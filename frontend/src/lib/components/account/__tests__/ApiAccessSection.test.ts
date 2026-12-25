import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ send: vi.fn(), confirm: vi.fn(), download: vi.fn(), logout: vi.fn() }));
vi.mock('$lib/api/adminCredentials', () => ({ credentialRequest: mocks.send }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/utils/downloadBlob', () => ({ downloadBlobAs: mocks.download }));
vi.mock('$lib/utils/logout', () => ({ startLogout: mocks.logout }));

import { acceptAuthVerification, auth, authReady, getAuthVerificationEpoch, projectSwitching } from '$lib/stores/auth';
import { t } from '$lib/i18n/ns/account';
import ApiAccessSection from '../ApiAccessSection.svelte';

const BASE = '/api/v1/profile/credentials';
const SECRET = 'ONE-TIME-VALUE';
const initialAuth = get(auth);
const role = { id: 'member-id', name: 'member' };
const application = (id: string, name: string, extra = {}) => ({ id, project_id: 'lab', name, description: '', expires_at: null, unrestricted: false, roles: [role], access_rules: [], ...extra });
let applications: unknown[], keys: unknown[], endpoints: Record<string, unknown>, confirmation: Record<string, unknown>;
const writeText = vi.fn();

beforeEach(() => {
	vi.resetAllMocks();
	applications = [application('app-1', 'ci', { unrestricted: true })];
	keys = [{ id: 'key-1', project_id: 'lab', access: 'agw1', name: 'mine', created_at: '2026-12-01T00:00:00Z', deletable: true }, { id: 'key-2', project_id: 'lab', access: '0f3a', name: '', created_at: null, deletable: false }];
	endpoints = { auth_url: 'https://id.example.com/v3', region: 'R', s3_url: 'https://s3.example.com' };
	confirmation = { recent: true, recent_until: 1, method: 'password', code_required: false };
	mocks.send.mockImplementation(async (path: string, _actor: unknown, method = 'GET') => {
		if (path.endsWith('/options')) return {
			blocked: null, context: { user_id: 'me', project_id: 'lab', project_name: 'Lab', roles: [role] }, services: ['compute'], endpoints,
			enabled: { applications: true, access_keys: true }, confirmation, limits: { applications: 20, access_keys: 10, access_rules: 20, default_days: 90 },
		};
		if (method === 'POST') return path.endsWith('/applications') ? { ...application('app-new', 'fresh'), secret: SECRET } : { ...(keys[0] as object), id: 'key-new', access: 'agwnew', secret: SECRET };
		if (method === 'DELETE') return undefined;
		return { items: path.endsWith('/applications') ? applications : keys };
	});
	mocks.confirm.mockResolvedValue(true);
	Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } }); writeText.mockResolvedValue(undefined);
	auth.set({ ...initialAuth, token: 'token', userId: 'me', projectId: 'lab', domainId: 'home', identityDomainId: 'home' });
	acceptAuthVerification(getAuthVerificationEpoch(), {}); authReady.set(true); projectSwitching.set(false);
});
afterEach(() => { cleanup(); auth.set(initialAuth); authReady.set(false); });

const section = (kind: 'application' | 'key') => within(screen.getByRole('region', { name: t(`apiAccess.${kind}.title`) }));
/** jsdom has no Blob.text(). */
const textOf = (blob: Blob) => new Promise<string>(resolve => {
	const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsText(blob);
});
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
async function openForm(kind: 'application' | 'key') {
	render(ApiAccessSection);
	await waitFor(() => expect(button(t(`apiAccess.${kind}.create`)).disabled).toBe(false));
	await fireEvent.click(button(t(`apiAccess.${kind}.create`)));
	const dialog = within(await screen.findByRole('dialog'));
	await waitFor(() => expect((dialog.getByRole('button', { name: t('apiAccess.form.submit') }) as HTMLButtonElement)).toBeTruthy());
	return dialog;
}
async function issue(kind: 'application' | 'key') {
	const dialog = await openForm(kind);
	await fireEvent.input(dialog.getAllByRole('textbox')[0], { target: { value: 'fresh' } });
	await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.form.submit') }));
	await screen.findByText(SECRET);
	return within(screen.getByRole('dialog'));
}

describe('lists', () => {
	it('marks a wide credential and does not offer to delete a key that another tool made', async () => {
		render(ApiAccessSection);
		expect(await section('application').findByText(t('apiAccess.unrestricted'))).toBeTruthy();
		const managed = (await section('key').findByText(t('apiAccess.key.managed'))).closest('tr')!;
		expect((within(managed).getByRole('button', { name: t('keypairs.delete') }) as HTMLButtonElement).disabled).toBe(true);
		const own = section('key').getByText('mine').closest('tr')!;
		expect((within(own).getByRole('button', { name: t('keypairs.delete') }) as HTMLButtonElement).disabled).toBe(false);
	});
	it('says "none" only for a list that was read', async () => {
		applications = [];
		const respond = mocks.send.getMockImplementation()!;
		mocks.send.mockImplementation(async (path: string, ...rest: unknown[]) => { if (path.endsWith('/access-keys')) throw new Error('offline'); return respond(path, ...rest); });
		render(ApiAccessSection);
		expect(screen.queryByText(t('apiAccess.application.empty'))).toBeNull();
		await screen.findByText(t('apiAccess.application.empty'));
		await screen.findByText(t('apiAccess.notConfirmed'));
		expect(screen.queryByText(t('apiAccess.key.empty'))).toBeNull();
	});
	it('deletes after the question only', async () => {
		render(ApiAccessSection); await section('application').findByText('ci');
		mocks.confirm.mockResolvedValueOnce(false);
		await fireEvent.click(section('application').getByRole('button', { name: t('keypairs.delete') }));
		expect(mocks.send.mock.calls.some(call => call[2] === 'DELETE')).toBe(false);
		await fireEvent.click(section('application').getByRole('button', { name: t('keypairs.delete') }));
		await waitFor(() => expect(section('application').queryByText('ci')).toBeNull());
		expect(mocks.send.mock.calls.find(call => call[2] === 'DELETE')![0]).toBe(`${BASE}/applications/app-1`);
	});
	it('deletes nothing when the project changed while the question was open', async () => {
		render(ApiAccessSection); await section('application').findByText('ci');
		mocks.confirm.mockImplementationOnce(async () => { auth.update(state => ({ ...state, projectId: 'other' })); return true; });
		await fireEvent.click(section('application').getByRole('button', { name: t('keypairs.delete') }));
		await waitFor(() => expect(mocks.confirm).toHaveBeenCalled());
		expect(mocks.send.mock.calls.some(call => call[2] === 'DELETE')).toBe(false);
	});
});

describe('the one-time secret', () => {
	it('can be copied and saved as files, survives Escape, and is gone after closing', async () => {
		const dialog = await issue('application');
		await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.issued.copy', { label: t('apiAccess.issued.secret') }) }));
		expect(writeText).toHaveBeenCalledWith(SECRET); await dialog.findByText(t('apiAccess.issued.copied', { label: t('apiAccess.issued.secret') }));
		for (const file of ['clouds.yaml', 'openrc.sh']) await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.issued.download', { file }) }));
		expect(mocks.download.mock.calls.map(call => call[1])).toEqual(['clouds.yaml', 'openrc.sh']);
		expect(await textOf(mocks.download.mock.calls[0][0] as Blob)).toContain(SECRET);
		await fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
		expect(screen.getByText(SECRET)).toBeTruthy();
		await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.issued.done') }));
		await waitFor(() => expect(document.body.innerHTML).not.toContain(SECRET));
		expect(location.href + JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage })).not.toContain(SECRET);
	});
	it('offers an AWS profile for an S3 key', async () => {
		const dialog = await issue('key');
		await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.issued.download', { file: 'aws-config' }) }));
		expect(await textOf(mocks.download.mock.calls[0][0] as Blob)).toContain('endpoint_url = https://s3.example.com');
	});
	it('explains that no file can work without a public address', async () => {
		endpoints = { auth_url: null, region: '', s3_url: null };
		const dialog = await issue('application');
		expect(dialog.getByText(t('apiAccess.issued.noAuthUrl'))).toBeTruthy();
		expect(dialog.queryByRole('button', { name: t('apiAccess.issued.download', { file: 'clouds.yaml' }) })).toBeNull();
	});
	it('tells how to copy by hand when the browser refuses', async () => {
		writeText.mockRejectedValue(new Error('denied'));
		const dialog = await issue('key');
		await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.issued.copy', { label: t('apiAccess.key.access') }) }));
		await dialog.findByText(t('apiAccess.issued.copyFailed'));
	});
});

describe('the form', () => {
	it('warns about no expiry and about the dangerous choice', async () => {
		const dialog = await openForm('application');
		await fireEvent.change(dialog.getByRole('combobox', { name: new RegExp(t('apiAccess.expiry')) }), { target: { value: 'never' } });
		expect(await dialog.findByText(t('apiAccess.form.neverWarning'))).toBeTruthy();
		const wide = dialog.getByRole('checkbox', { name: t('apiAccess.form.unrestricted'), hidden: true }) as HTMLInputElement;
		expect(wide.checked).toBe(false);
		await fireEvent.click(wide);
		expect(await dialog.findByText(t('apiAccess.form.unrestrictedWarning'))).toBeTruthy();
	});
	it('asks for the password after an old sign-in', async () => {
		confirmation = { recent: false, recent_until: null, method: 'password', code_required: true };
		const dialog = await openForm('key');
		const field = await dialog.findByLabelText(new RegExp(t('apiAccess.proof.password')));
		expect(field.getAttribute('type')).toBe('password');
		expect(dialog.getAllByRole('textbox')).toHaveLength(2);
	});
	it('sends a federated person to a new sign-in instead of asking for a password', async () => {
		confirmation = { recent: false, recent_until: null, method: 'sign_in', code_required: false };
		const dialog = await openForm('application');
		expect(await dialog.findByText(t('apiAccess.proof.signIn'))).toBeTruthy();
		expect((dialog.getByRole('button', { name: t('apiAccess.form.submit') }) as HTMLButtonElement).disabled).toBe(true);
		await fireEvent.click(dialog.getByRole('button', { name: t('apiAccess.proof.signOut') }));
		expect(mocks.logout).toHaveBeenCalledTimes(1);
	});
});
