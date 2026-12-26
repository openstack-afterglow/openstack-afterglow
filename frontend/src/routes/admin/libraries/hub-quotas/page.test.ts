import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { ApiError } from '$lib/api/errors';
import { getLocale, initLocale } from '$lib/i18n/runtime.svelte';
import Page from './+page.svelte';

vi.mock('$lib/api/client', async () => ({
	ApiError: (await import('$lib/api/errors')).ApiError,
	api: { get: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const originalLocale = getLocale();
const root = '/api/v1/admin/palimpsest/image-quota';
const limits = { max_images: '0', max_chain_bytes: '9223372036854775807', max_source_bytes: null };
const defaults = { items: [
	{ ...limits, tier: 'free', visibility: 'public', source: 'seed' },
	{ ...limits, tier: 'free', visibility: 'internal', source: 'stored' },
] };
let overridden: boolean;

beforeEach(() => {
	initLocale('en');
	overridden = false;
	vi.mocked(api.get).mockReset().mockImplementation(async path => {
		if (path === `${root}/policies`) return defaults;
		if (path === `${root}/usage/user/User-A`) return { ...limits, tier: 'free', visibility: 'public', source: overridden ? 'override' : 'tier' };
		if (path === `${root}/usage/project/Project-A`) return { ...limits, tier: 'paid', visibility: 'internal', source: 'tier' };
		throw new Error('unexpected URL');
	});
	vi.mocked(api.put).mockReset().mockImplementation(async () => { overridden = true; return { ok: true }; });
	vi.mocked(api.delete).mockReset().mockImplementation(async () => { overridden = false; return { ok: true }; });
});
afterEach(() => { cleanup(); initLocale(originalLocale); });

async function lookup(label: string, value: string) {
	const input = screen.getByLabelText(label);
	await fireEvent.input(input, { target: { value } });
	await fireEvent.submit(input.closest('form')!);
}

it('separates exact Keystone subjects and offers no project-private or deployment edit', async () => {
	render(Page);
	await screen.findByText('Free · Hub seed default');
	expect(screen.getByRole('heading', { name: 'Public publication · per Keystone user' })).toBeTruthy();
	expect(screen.getByRole('heading', { name: 'Internal publication · per Keystone project' })).toBeTruthy();
	expect(screen.getByText(/does not expose a project-private quota/)).toBeTruthy();
	expect(screen.getByText(/No authoritative live values or edit controls/)).toBeTruthy();
	expect(screen.getAllByRole('button', { name: 'Edit tier default' })).toHaveLength(2);
	await lookup('Keystone user ID', '../wrong-scope');
	await screen.findByText(/Enter an exact Keystone ID/);
	expect(api.get).toHaveBeenCalledTimes(1);
	await lookup('Keystone user ID', 'User-A');
	await screen.findByText('Effective limits — User-A');
	await lookup('Keystone project ID', 'Project-A');
	await screen.findByText('Effective limits — Project-A');
	expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).toEqual([
		`${root}/policies`, `${root}/usage/user/User-A`, `${root}/usage/project/Project-A`,
	]);
});

it('validates exact numbers, saves a user override, and resets by DELETE then re-reads', async () => {
	render(Page);
	await screen.findByText('Free · Hub seed default');
	await lookup('Keystone user ID', 'User-A');
	await screen.findByText('Free · Inherited tier default');
	await fireEvent.click(screen.getByRole('button', { name: 'Set override' }));
	let dialog = within(screen.getByRole('dialog'));
	const input = dialog.getByLabelText('Per-image chain limit (bytes)');
	const apply = dialog.getByRole('button', { name: 'Apply limits' }) as HTMLButtonElement;
	await fireEvent.input(input, { target: { value: '9223372036854775808' } });
	expect(apply.disabled).toBe(true);
	await fireEvent.input(input, { target: { value: limits.max_chain_bytes } });
	await fireEvent.click(apply);
	await screen.findByText('Free · Active override');
	expect(api.put).toHaveBeenCalledWith(`${root}/overrides/user/User-A/public`, limits, undefined, undefined,
		expect.objectContaining({ replayOnUnauthorized: false }));
	await fireEvent.click(screen.getByRole('button', { name: 'Reset to tier default' }));
	dialog = within(screen.getByRole('dialog'));
	expect(api.delete).not.toHaveBeenCalled();
	await fireEvent.click(dialog.getByRole('button', { name: 'Remove override' }));
	await screen.findByText('Free · Inherited tier default');
	expect(api.delete).toHaveBeenCalledWith(`${root}/overrides/user/User-A/public`, undefined, undefined, expect.anything());
	expect(screen.queryByRole('button', { name: 'Reset to tier default' })).toBeNull();
});

it('edits the project tier default without writing an override', async () => {
	render(Page);
	await screen.findByText('Free · Hub seed default');
	await fireEvent.click(screen.getAllByRole('button', { name: 'Edit tier default' })[1]);
	const dialog = within(screen.getByRole('dialog'));
	await fireEvent.click(dialog.getByRole('button', { name: 'Apply limits' }));
	await waitFor(() => expect(api.put).toHaveBeenCalledWith(`${root}/policies/free/internal`, limits,
		undefined, undefined, expect.anything()));
});

it('shows unavailable and denied states without guessed defaults', async () => {
	vi.mocked(api.get).mockRejectedValueOnce(new ApiError(503, 'not for display'));
	render(Page);
	await screen.findByText(/Could not read live quotas/);
	expect(screen.queryByRole('button', { name: 'Edit tier default' })).toBeNull();
	vi.mocked(api.get).mockRejectedValueOnce(new ApiError(403, 'not for display'));
	await lookup('Keystone project ID', 'Project-A');
	await screen.findByText(/require a current human system administrator session/);
	expect(screen.queryByText('not for display')).toBeNull();
});
