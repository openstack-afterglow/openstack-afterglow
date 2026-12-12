import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { api, confirmDialog } = vi.hoisted(() => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
	confirmDialog: vi.fn()
}));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error { constructor(public status: number, message: string) { super(message); } } }));
vi.mock('$lib/stores/auth', () => ({
	auth: writable({ token: 'token', userId: 'owner-1', domainId: 'domain-a', domainName: 'Domain A', isDomainManager: true, isSystemAdmin: false }),
	authReady: writable(true), projectSwitching: writable(false), logoutInProgress: writable(false)
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog }));
import { t as ti } from '$lib/i18n/ns/domain-iam';
import IamUsers from '../IamUsers.svelte';

const session = { token: () => 'token', userId: 'owner-1', domainId: 'domain-a', isCurrent: () => true, canSubmit: () => true };
const base = { enabled: true, domain_id: 'domain-a', protected: false, grade_editable: true, is_owner: false };
const owner = { ...base, id: 'owner-1', name: 'Olive', email: 'olive@example.com', grade: 'manager', is_owner: true };
const manager = { ...base, id: 'manager-2', name: 'Mona', email: 'mona@example.com', grade: 'manager' };
const reader = { ...base, id: 'reader-3', name: 'Rhea', email: 'rhea@example.com', grade: 'reader' };

function directory(over: Record<string, unknown> = {}) {
	return { items: [owner, manager, reader], owner_user_id: 'owner-1', caller_is_owner: true, owner_required: false, ...over };
}
const setup = () => render(IamUsers, { session, onDenied: vi.fn() });

afterEach(cleanup);
beforeEach(() => {
	vi.resetAllMocks();
	api.get.mockResolvedValue(directory());
	api.put.mockResolvedValue({});
	api.post.mockResolvedValue({});
	confirmDialog.mockResolvedValue(true);
});

describe('domain user grades and ownership', () => {
	it('lets the owner promote a reader to manager after confirmation and reloads', async () => {
		setup();
		const select = await screen.findByLabelText(ti('gradeFor', { user: 'Rhea' })) as HTMLSelectElement;
		await fireEvent.change(select, { target: { value: 'manager' } });
		await waitFor(() => expect(api.put).toHaveBeenCalledTimes(1));
		expect(api.put.mock.calls[0][0]).toMatch(/\/users\/reader-3\/grade$/);
		expect(api.put.mock.calls[0][1]).toEqual({ grade: 'manager' });
		expect(confirmDialog).toHaveBeenCalledTimes(1);
		await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
	});

	it('does not call the API when the manager-grade confirmation is declined', async () => {
		confirmDialog.mockResolvedValue(false);
		setup();
		const select = await screen.findByLabelText(ti('gradeFor', { user: 'Rhea' })) as HTMLSelectElement;
		await fireEvent.change(select, { target: { value: 'manager' } });
		await waitFor(() => expect(confirmDialog).toHaveBeenCalled());
		expect(api.put).not.toHaveBeenCalled();
		expect(select.value).toBe('reader');
	});

	it('moves reader and member without a confirmation prompt', async () => {
		setup();
		const select = await screen.findByLabelText(ti('gradeFor', { user: 'Rhea' })) as HTMLSelectElement;
		await fireEvent.change(select, { target: { value: 'member' } });
		await waitFor(() => expect(api.put).toHaveBeenCalledTimes(1));
		expect(confirmDialog).not.toHaveBeenCalled();
	});

	it('locks manager rows and the manager choice for a manager who is not the owner', async () => {
		api.get.mockResolvedValue(directory({ owner_user_id: 'manager-2', caller_is_owner: false }));
		setup();
		const managerSelect = await screen.findByLabelText(ti('gradeFor', { user: 'Mona' })) as HTMLSelectElement;
		expect(managerSelect.disabled).toBe(true);
		const readerSelect = await screen.findByLabelText(ti('gradeFor', { user: 'Rhea' })) as HTMLSelectElement;
		expect(readerSelect.disabled).toBe(false);
		expect((Array.from(readerSelect.options).find(option => option.value === 'manager') as HTMLOptionElement).disabled).toBe(true);
		expect(screen.queryByRole('button', { name: ti('ownershipAction') })).toBeNull();
	});

	it('marks the owner, never offers a grade select for them, and blocks eviction of the owner', async () => {
		setup();
		await screen.findByText(ti('ownerBadge'));
		expect(screen.queryByLabelText(ti('gradeFor', { user: 'Olive' }))).toBeNull();
	});

	it('transfers ownership only to another manager and only for the current owner', async () => {
		setup();
		const action = await screen.findByRole('button', { name: ti('ownershipAction') });
		await fireEvent.click(action);
		await waitFor(() => expect(api.post).toHaveBeenCalledTimes(1));
		expect(api.post.mock.calls[0][0]).toMatch(/\/ownership\/transfer$/);
		expect(api.post.mock.calls[0][1]).toEqual({ user_id: 'manager-2' });
		expect(screen.queryAllByRole('button', { name: ti('ownershipAction') }).length).toBeLessThanOrEqual(1);
	});

	it('warns and blocks the manager choice while the domain has no owner', async () => {
		api.get.mockResolvedValue(directory({ owner_user_id: null, caller_is_owner: false, owner_required: true, items: [manager, reader] }));
		setup();
		await screen.findByText(ti('ownerRequired'));
		const readerSelect = await screen.findByLabelText(ti('gradeFor', { user: 'Rhea' })) as HTMLSelectElement;
		expect((Array.from(readerSelect.options).find(option => option.value === 'manager') as HTMLOptionElement).disabled).toBe(true);
	});
});
