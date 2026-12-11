import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { t } from '$lib/i18n/ns/chat-settings';
import { t as commonT } from '$lib/i18n/ns/common';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { projectSwitching, type AuthState } from '$lib/stores/auth';
import { setVerifiedLumenActor } from '$lib/components/chat/__tests__/lumenPermissionFixture';
import Page from './+page.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn(), confirm: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: mocks.post, delete: mocks.delete },
	ApiError: class extends Error { constructor(public status: number, message: string) { super(message); } }
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));

const keysPath = '/api/v1/chat/service-keys';
const membersPath = `${keysPath}/member-keys`;
const policyPath = `${keysPath}/issuance-policy`;
const manager: AuthState = {
	token: 'browser-token', accessExpiresAt: null, userId: 'manager', username: 'Manager',
	projectId: 'project-1', projectName: 'Project', availableProjects: [], roles: [],
	isSystemAdmin: false, federated: false, domainId: 'domain-1', domainName: 'Current domain', isDomainManager: true
};
const usage = { month_credited_cost: '12.5', effective_monthly_credit_limit: '1000', last_used_at: null, revoked_at: null };
const service = {
	...usage, id: 29, name: 'Nightly job', key_prefix: 'service-prefix', key_kind: 'service', is_active: true,
	owner_domain_id: 'domain-1', created_domain_name: 'Research Lab', created_by_user_name: 'Hana Creator'
};
const member = {
	...usage, id: 9, name: 'Local CLI', key_prefix: 'personal-prefix', key_kind: 'personal', is_active: true,
	owner_domain_id: null, owner_user_id: 'hana', owner_user_name: 'Hana Member', expires_at: '2000-01-01T00:00:00Z'
};

function sections() {
	return {
		services: within(screen.getByRole('region', { name: t('apiKeys.serviceTitle') })),
		members: within(screen.getByRole('region', { name: t('keyInventory.memberTitle') }))
	};
}

async function openIssue() {
	const { services } = sections();
	await fireEvent.click(services.getByRole('button', { name: t('apiKeys.newServiceKey') }));
	return within(await screen.findByRole('dialog', { name: t('apiKeys.newServiceKey') }));
}

describe('Manager API key inventory', () => {
	beforeEach(() => {
		vi.resetAllMocks();
		initLocale('ko');
		setVerifiedLumenActor(manager);
		mocks.confirm.mockResolvedValue(true);
	});
	afterEach(cleanup);

	it('renders scoped service keys and read-only member metadata, including unknown names', async () => {
		mocks.get.mockImplementation(async (path) => {
			if (path === keysPath) return [service, { ...service, id: 30, owner_domain_id: 'foreign', name: 'Out of scope' }];
			if (path === membersPath) return [member, { ...member, id: 10, name: 'Revoked CLI', owner_user_name: null, revoked_at: '2001-01-01T00:00:00Z' }];
			throw new Error(`Unexpected GET ${path}`);
		});
		render(Page);
		const { services, members } = sections();
		await services.findByText('Hana Creator');
		expect(services.getByText('Nightly job')).toBeTruthy();
		expect(services.getByText('service-prefix…')).toBeTruthy();
		expect(services.getByText('생성 도메인: Research Lab')).toBeTruthy();
		expect(services.queryByText('Out of scope')).toBeNull();
		await members.findByText('Hana Member');
		expect(members.getByText('Local CLI')).toBeTruthy();
		expect(members.getByText(t('apiKeys.expired'))).toBeTruthy();
		expect(members.getByText(t('apiKeys.revoked'))).toBeTruthy();
		expect(members.getByText(commonT('quota.unknown'))).toBeTruthy();
		expect(members.getAllByText('12.5 / 1,000')).toHaveLength(2);
		expect(members.queryByRole('button')).toBeNull();
	});

	it('issues only service-policy scopes, shows a one-time secret and revokes only a service key', async () => {
		let rows: unknown[] = [];
		mocks.get.mockImplementation(async (path) => {
			if (path === keysPath) return rows;
			if (path === membersPath) return [];
			if (path === policyPath) return { allowed_scopes: ['models:read', 'decisions:write'], default_scopes: ['models:read', 'compat:completions:write'] };
			throw new Error(`Unexpected GET ${path}`);
		});
		mocks.post.mockImplementation(async () => { rows = [service]; return { key: 'service-secret-fixture' }; });
		mocks.delete.mockImplementation(async () => { rows = [{ ...service, is_active: false }]; });
		render(Page);
		const { services, members } = sections();
		await services.findByText(t('apiKeys.serviceEmpty'));
		await members.findByText(t('keyInventory.memberEmpty'));
		const dialog = await openIssue();
		const decisions = await dialog.findByRole('checkbox', { name: /decisions:write/ });
		expect(dialog.queryByText('compat:completions:write')).toBeNull();
		expect(dialog.getByText(t('apiKeys.toolsNotice'))).toBeTruthy();
		await fireEvent.input(dialog.getByLabelText(t('apiKeys.nameLabel')), { target: { value: 'Nightly job' } });
		await fireEvent.click(decisions);
		await fireEvent.click(dialog.getByRole('button', { name: t('apiKeys.serviceCreate') }));
		await screen.findByText('service-secret-fixture');
		expect(mocks.post).toHaveBeenCalledWith(keysPath, { name: 'Nightly job', scopes: ['models:read', 'decisions:write'] }, 'browser-token', 'project-1', expect.objectContaining({ replayOnUnauthorized: false }));
		await fireEvent.click(screen.getByRole('button', { name: t('apiKeys.done') }));
		expect(screen.queryByText('service-secret-fixture')).toBeNull();
		await fireEvent.click(await services.findByRole('button', { name: t('apiKeys.revoke') }));
		await services.findByText(t('apiKeys.revoked'));
		expect(mocks.delete).toHaveBeenCalledWith(`${keysPath}/29`, 'browser-token', 'project-1', expect.objectContaining({ replayOnUnauthorized: false }));
	});

	it('blocks a non-manager even if the user is a system administrator', async () => {
		setVerifiedLumenActor({ ...manager, isDomainManager: false, isSystemAdmin: true });
		render(Page);
		await screen.findByText(t('keyInventory.denied'));
		expect(mocks.get).not.toHaveBeenCalled();
	});

	it('clears visible service metadata when the member read is forbidden', async () => {
		const result = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path) => path === membersPath ? result.promise : Promise.resolve([service]));
		render(Page);
		await screen.findByText('Nightly job');
		result.reject(new ApiError(403, 'Forbidden'));
		await screen.findByText(t('keyInventory.denied'));
		expect(screen.queryByText('Nightly job')).toBeNull();
		expect(screen.queryByRole('button', { name: t('apiKeys.newServiceKey') })).toBeNull();
	});

	it('retries the failed section without refetching the healthy one', async () => {
		let failures = 1;
		mocks.get.mockImplementation(async (path) => {
			if (path === keysPath) return [service];
			if (failures-- > 0) throw new ApiError(503, 'Unavailable');
			return [member];
		});
		render(Page);
		const { services, members } = sections();
		await services.findByText('Hana Creator');
		await members.findByText(t('keyInventory.memberLoadFailed'));
		await fireEvent.click(members.getByRole('button', { name: t('apiKeys.guide.reload') }));
		await members.findByText('Hana Member');
		expect(mocks.get.mock.calls.filter(([path]) => path === keysPath)).toHaveLength(1);
	});

	it('drops late member metadata from a previous workspace', async () => {
		const result = Promise.withResolvers<unknown>();
		mocks.get.mockImplementation((path, _token, project) => path === membersPath && project === 'project-1' ? result.promise : Promise.resolve([]));
		render(Page);
		await screen.findByText(t('apiKeys.serviceEmpty'));
		projectSwitching.set(true);
		await tick();
		setVerifiedLumenActor({ ...manager, projectId: 'project-2', domainId: 'domain-2' });
		projectSwitching.set(false);
		await screen.findByText(t('keyInventory.memberEmpty'));
		result.resolve([member]);
		await tick();
		expect(screen.queryByText('Hana Member')).toBeNull();
	});
});
