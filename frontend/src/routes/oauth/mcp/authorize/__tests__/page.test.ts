import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { pendingMcpConsentTicket } from '$lib/utils/mcpConsent';
import { initLocale, intlLocale } from '$lib/i18n/runtime.svelte';
import { t } from '$lib/i18n/ns/public-entry';
import { t as commonT } from '$lib/i18n/ns/common';
import type { McpConsentProject } from '$lib/utils/mcpConsentPermissions';
import type * as ExperienceModule from '$lib/utils/experience';
import { ApiError } from '$lib/api/client';
const experience = vi.hoisted(() => ({
	begin: vi.fn(), applied: vi.fn(), discarded: vi.fn(), message: vi.fn(), state: vi.fn(), record: vi.fn(),
}));

const { api, auth, projectSwitching, goto, page, setAuth, domainAuthState } = vi.hoisted(() => {
	function store<T>(initial: T) {
		let value = initial;
		const subscribers = new Set<(next: T) => void>();
		return {
			subscribe(run: (next: T) => void) {
				subscribers.add(run);
				run(value);
				return () => subscribers.delete(run);
			},
			set(next: T) {
				value = next;
				for (const run of subscribers) run(value);
			},
		};
	}
	return {
		api: { get: vi.fn(), post: vi.fn() },
		auth: store<{ token: string | null; userId: string | null; projectId: string | null; availableDomains?: { id: string; name: string }[] }>({ token: null, userId: null, projectId: null }),
		projectSwitching: store(false),
		goto: vi.fn(),
		page: store({ url: new URL('http://localhost/oauth/mcp/authorize'), data: {} }),
		setAuth: vi.fn(),
		domainAuthState: vi.fn(),
	};
});

vi.mock('$app/navigation', () => ({ goto }));
vi.mock('$app/state', async () => (await import('../../../../../__mocks__/sveltekit/store-page.svelte')).storePage(() => ({ page })));
vi.mock('$lib/api/client', () => ({ api, ApiError: class ApiError extends Error { constructor(_status: number, detail: string) { super(detail); } } }));
vi.mock('$lib/stores/auth', () => ({ auth, projectSwitching, setAuth }));
vi.mock('$lib/utils/authSession', () => ({ domainAuthState }));
vi.mock('$lib/utils/experience', async importOriginal => {
	const actual = await importOriginal<typeof ExperienceModule>();
	return {
		...actual, beginExperienceAction: experience.begin, experienceApplied: experience.applied,
		beginExperienceLoad: experience.begin,
		experienceDiscarded: experience.discarded, experienceMessage: experience.message,
		experienceState: experience.state, recordExperience: experience.record,
	};
});

import Page from '../+page.svelte';

const ticket = 'A'.repeat(43);
const otherTicket = 'B'.repeat(43);
const actor = { token: 'token-a', userId: 'user-a', projectId: 'project-a' };
const details = {
	client_id: 'desktop-client', client_name: 'Desktop MCP',
	redirect_uri: 'https://client.example.test/callback',
	scopes: ['mcp:read'], grant_deadline: '2026-12-31T23:59:59Z',
};
const projects: McpConsentProject[] = [
	{
		id: 'project-a', name: 'Current project', can_write: true,
		service_permissions: {
			drover: ['drover-inventory_reader', 'drover-access_user', 'drover-clusters_editor'],
			palimpsest: ['palimpsest-download_user'],
			waygate: [],
			lumen: ['lumen-inventory_reader', 'lumen-history_reader', 'lumen-chat_user', 'lumen-tools_user'],
		},
		service_errors: {},
	},
	{
		id: 'project-b', name: 'Second project', can_write: false,
		service_permissions: {
			drover: [], palimpsest: ['palimpsest-inventory_reader', 'palimpsest-publish_editor'],
			waygate: ['waygate-inventory_reader', 'waygate-connect_user'], lumen: ['lumen-keys_editor'],
		},
		service_errors: {},
	},
];
const getOptions = { refresh: true, suppressAuthRedirect: true, signal: expect.any(AbortSignal) };
const assign = vi.fn();

function deferred<T>() {
	let resolve!: (value: T) => void;
	let reject!: (reason: unknown) => void;
	const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
	return { promise, resolve, reject };
}
function setTicket(value: string) {
	page.set({ url: new URL(`http://localhost/oauth/mcp/authorize?ticket=${value}`), data: {} });
}
function defaultGets(scopes = ['mcp:read'], available = projects, capability: Record<string, unknown> = { ongoing_supported: true }) {
	api.get.mockImplementation((path: string) => Promise.resolve(path === '/api/v1/auth/mcp-projects?preview=true' ? available : { ...details, scopes, ...capability }));
}
function approveButton() { return screen.getByRole('button', { name: t('mcpConsent.actions.allowRead') }) as HTMLButtonElement; }
function operation(id: string, op: 'read' | 'create' | 'update') {
	return screen.getByRole('checkbox', { name: new RegExp(`${id} ${t(`mcpConsent.operations.${op}`)}$`) }) as HTMLInputElement;
}
function checkbox(id: string) { return operation(id, 'read'); }
function column(op: 'read' | 'create' | 'update') {
	return screen.getByRole('checkbox', { name: t('mcpConsent.operations.selectAll', { operation: t(`mcpConsent.operations.${op}`) }) }) as HTMLInputElement;
}
function ongoingCheckbox() { return screen.getByRole('checkbox', { name: t('mcpConsent.duration.ongoingLabel') }) as HTMLInputElement; }
function finiteDescription() {
	const deadline = new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'long', timeStyle: 'short' }).format(new Date(details.grant_deadline));
	return t('mcpConsent.duration.finite', { deadline });
}
async function loaded() {
	await fireEvent.click(await screen.findByRole('button', { name: commonT('pagination.next') }));
	await screen.findByRole('heading', { name: t('mcpConsent.operations.label') });
}
function preview() { return within(screen.getByRole('region', { name: t('mcpConsent.preview.title') })); }
function projectPreview(id: string) { return within(preview().getByRole('listitem', { name: new RegExp(id) })); }
async function allow(id: string, ...ops: ('read' | 'create' | 'update')[]) {
	for (const op of ops) await fireEvent.click(operation(id, op));
}
function expectDecision(decision: 'approve' | 'deny', body: unknown, token: string, projectId: string) {
	expect(api.post).toHaveBeenCalledWith(`/api/v1/auth/mcp-oauth/consents/${ticket}/${decision}`,
		body, token, projectId, { signal: expect.any(AbortSignal), suppressAuthRedirect: true, cache: 'no-store' });
}

const transitions = ['token', 'user', 'project', 'logout', 'switching', 'ticket', 'aba', 'token-aba', 'project-aba', 'ticket-aba', 'switch-aba'] as const;
type Transition = typeof transitions[number];
function transition(kind: Transition) {
	if (kind === 'token') auth.set({ ...actor, token: 'token-b' });
	else if (kind === 'user') auth.set({ ...actor, userId: 'user-b' });
	else if (kind === 'project') auth.set({ ...actor, projectId: 'project-b' });
	else if (kind === 'logout') auth.set({ token: null, userId: null, projectId: null });
	else if (kind === 'switching') projectSwitching.set(true);
	else if (kind === 'ticket') setTicket(otherTicket);
	else if (kind === 'ticket-aba') { setTicket(otherTicket); setTicket(ticket); }
	else if (kind === 'switch-aba') { projectSwitching.set(true); projectSwitching.set(false); }
	else if (kind === 'token-aba') { auth.set({ ...actor, token: 'token-b' }); auth.set(actor); }
	else if (kind === 'project-aba') { auth.set({ ...actor, projectId: 'project-b' }); auth.set(actor); }
	else {
		auth.set({ ...actor, userId: 'user-b' });
		auth.set(actor);
	}
}

describe('MCP OAuth consent route', () => {
	beforeEach(() => {
		vi.resetAllMocks();
		experience.applied.mockResolvedValue(undefined);
		initLocale('ko');
		sessionStorage.clear();
		auth.set(actor);
		projectSwitching.set(false);
		setTicket(ticket);
		defaultGets();
		api.post.mockImplementation((_path: string, body: { ongoing?: boolean }) => Promise.resolve({
			redirect_uri: 'https://client.example.test/approved', effective_ongoing: body.ongoing === true,
		}));
		// jsdom's Location.assign is non-configurable. Preserve the real Window for
		// DOM APIs and storage while observing only this route's external redirect.
		const realWindow = window;
		vi.stubGlobal('window', new Proxy(realWindow, {
			get(target, key) {
				return key === 'location' ? { assign } : Reflect.get(target, key, target);
			},
		}));
	});
	afterEach(() => {
		cleanup();
		vi.unstubAllGlobals();
		vi.restoreAllMocks();
		sessionStorage.clear();
		initLocale('ko');
	});

	it.each([{}, { ongoing_supported: false }, { ongoing_supported: 'true' }])('uses truthful finite-only consent without confirmed capability %j', async (capability) => {
		defaultGets(['mcp:read'], projects, capability);
		api.post.mockResolvedValueOnce({ redirect_uri: 'https://client.example.test/approved' });
		render(Page);
		await screen.findByText(t('mcpConsent.duration.unsupported'));
		expect(screen.queryByText(t('mcpConsent.duration.defaultHelp'))).toBeNull();
		await loaded();
		expect(ongoingCheckbox().checked).toBe(false);
		expect(ongoingCheckbox().disabled).toBe(true);
		expect(screen.getByText(finiteDescription())).toBeTruthy();
		expect(screen.queryByText(t('mcpConsent.duration.untilRevoked'))).toBeNull();
		await fireEvent.click(approveButton());
		expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-a'] }, actor.token, actor.projectId);
		await waitFor(() => expect(assign).toHaveBeenCalledWith('https://client.example.test/approved'));
	});

	it.each([{}, { effective_ongoing: false }, { effective_ongoing: 'true' }, { effective_ongoing: null }])('never redirects or replays ongoing approval without exact effective confirmation %j', async (confirmation) => {
		api.post.mockResolvedValueOnce({ redirect_uri: 'https://client.example.test/approved', ...confirmation });
		render(Page);
		await loaded();
		await fireEvent.click(approveButton());
		await screen.findByText(t('mcpConsent.error.durationUnconfirmed'));
		expect(assign).not.toHaveBeenCalled();
		expect(pendingMcpConsentTicket()).toBeNull();
		expect(screen.queryByRole('button', { name: t('mcpConsent.actions.allowRead') })).toBeNull();
		expect(screen.queryByRole('button', { name: t('mcpConsent.actions.retry') })).toBeNull();
		expect(api.post).toHaveBeenCalledTimes(1);
	});

	it('does not accept a broader ongoing result after explicit finite consent', async () => {
		api.post.mockResolvedValueOnce({ redirect_uri: 'https://client.example.test/approved', effective_ongoing: true });
		render(Page);
		await loaded();
		await fireEvent.click(ongoingCheckbox());
		await fireEvent.click(approveButton());
		await screen.findByText(t('mcpConsent.error.durationUnconfirmed'));
		expect(assign).not.toHaveBeenCalled();
		expect(api.post).toHaveBeenCalledTimes(1);
		expect(pendingMcpConsentTicket()).toBeNull();
	});

	it('scrubs the ticket and loads fresh authoritative consent and project metadata', async () => {
		const replaceState = vi.spyOn(history, 'replaceState');
		render(Page);
		await loaded();
		expect(pendingMcpConsentTicket()).toBe(ticket);
		expect(replaceState).toHaveBeenCalledWith(null, '', '/oauth/mcp/authorize');
		expect(api.get).toHaveBeenCalledWith(`/api/v1/auth/mcp-oauth/consents/${ticket}`, actor.token, actor.projectId, getOptions);
		expect(api.get).toHaveBeenCalledWith('/api/v1/auth/mcp-projects?preview=true', actor.token, actor.projectId, { ...getOptions, cache: 'no-store', replayOnUnauthorized: true, timeoutMs: 40_000 });
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-b').checked).toBe(false);
		expect(goto).not.toHaveBeenCalled();
	});

	it('requires client review before approval and preserves explicit choices when reviewing again', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await screen.findByText(details.redirect_uri);
		expect(screen.getByText('mcp:write')).toBeTruthy();
		expect(screen.queryByRole('button', { name: t('mcpConsent.actions.allowRead') })).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
		await loaded();
		await fireEvent.click(checkbox('project-b'));
		await fireEvent.click(screen.getByRole('button', { name: commonT('pagination.previous') }));
		expect(screen.getByText(details.redirect_uri)).toBeTruthy();
		expect(api.post).not.toHaveBeenCalled();
		await loaded();
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-b').checked).toBe(true);
		await fireEvent.click(approveButton());
		expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-a', 'project-b'], ongoing: true }, actor.token, actor.projectId);
	});

	it.each(['login', 'select-project'])('preserves the ticket before the %s redirect', async (destination) => {
		auth.set(destination === 'login' ? { token: null, userId: null, projectId: null } : { ...actor, projectId: null });
		render(Page);
		await waitFor(() => expect(goto).toHaveBeenCalledWith(`/${destination}`));
		expect(pendingMcpConsentTicket()).toBe(ticket);
		expect(api.get).not.toHaveBeenCalled();
		auth.set(actor);
		await loaded();
		expect(api.get).toHaveBeenCalledTimes(2);
	});

	it('rejects malformed query tickets without fetching metadata', async () => {
		setTicket('invalid');
		render(Page);
		await screen.findByText(t('mcpConsent.error.invalidRequest'));
		expect(pendingMcpConsentTicket()).toBeNull();
		expect(api.get).not.toHaveBeenCalled();
	});

	it.each(['ko', 'en', 'ja', 'zh-CN', 'bn', 'ms', 'nb', 'sw', 'vi'] as const)('labels the operation table in %s and disables writes the client did not request', async (locale) => {
		initLocale(locale);
		render(Page);
		await loaded();
		expect(screen.getByText(t('mcpConsent.operations.readOnlyClient'))).toBeTruthy();
		for (const op of ['create', 'update'] as const) {
			expect(operation('project-a', op).disabled).toBe(true);
			expect(column(op).disabled).toBe(true);
		}
		expect(checkbox('project-a').checked).toBe(true);
		expect(projectPreview('project-a').getByText(t('mcpConsent.operations.read'))).toBeTruthy();
		expect(projectPreview('project-a').getAllByText(t('mcpConsent.preview.service.denied'))).toHaveLength(2);
		expect(projectPreview('project-a').getByText(new RegExp(t('mcpConsent.preview.resources.drover')))).toBeTruthy();
		expect(preview().queryByText('Lumen')).toBeNull();
		expect(preview().queryByText(/lumen-/)).toBeNull();
		expect(ongoingCheckbox().checked).toBe(true);
		expect(screen.getByText(t('mcpConsent.duration.help'))).toBeTruthy();
		expect(screen.getByText(t('mcpConsent.duration.revocation'))).toBeTruthy();
		expect(screen.getByText(t('mcpConsent.duration.untilRevoked'))).toBeTruthy();
		expect(screen.queryByText(finiteDescription())).toBeNull();
		await fireEvent.click(approveButton());
		expectDecision('approve', {
			access_level: 'read', project_scope: 'selected', project_ids: ['project-a'], ongoing: true,
		}, actor.token, actor.projectId);
	});

	it.each(['ko', 'en', 'ja', 'zh-CN', 'bn', 'ms', 'nb', 'sw', 'vi'] as const)('allows informed finite opt-out in %s without changing the old approval body', async (locale) => {
		initLocale(locale);
		render(Page);
		await screen.findByText(t('mcpConsent.duration.defaultHelp'));
		expect(screen.getByText(t('mcpConsent.details.deadline'))).toBeTruthy();
		expect(screen.queryByRole('checkbox')).toBeNull();
		await loaded();
		expect(ongoingCheckbox().checked).toBe(true);
		expect(ongoingCheckbox().getAttribute('aria-label')).not.toContain('mcpConsent.');
		await fireEvent.click(ongoingCheckbox());
		expect(ongoingCheckbox().checked).toBe(false);
		expect(screen.getByText(finiteDescription())).toBeTruthy();
		expect(screen.queryByText(t('mcpConsent.duration.untilRevoked'))).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
		await fireEvent.click(approveButton());
		expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-a'] }, actor.token, actor.projectId);
	});

	it('preserves finite opt-out while reviewing again and changing the approved operations', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await fireEvent.click(ongoingCheckbox());
		await fireEvent.click(screen.getByRole('button', { name: commonT('pagination.previous') }));
		await loaded();
		expect(ongoingCheckbox().checked).toBe(false);
		await allow('project-a', 'create', 'update');
		expect(ongoingCheckbox().checked).toBe(false);
		expect(screen.getByText(finiteDescription())).toBeTruthy();
		await fireEvent.click(ongoingCheckbox());
		expect(ongoingCheckbox().checked).toBe(true);
		expect(screen.queryByText(finiteDescription())).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowManage') }));
		expectDecision('approve', { access_level: 'manage', project_scope: 'selected', project_ids: ['project-a'], ongoing: true }, actor.token, actor.projectId);
	});

	it.each(transitions)('resets the duration choice to the disclosed default on %s', async (kind) => {
		render(Page);
		await loaded();
		await fireEvent.click(ongoingCheckbox());
		expect(ongoingCheckbox().checked).toBe(false);
		await act(() => transition(kind));
		if (kind === 'logout') await act(() => auth.set(actor));
		if (kind === 'switching') await act(() => projectSwitching.set(false));
		await loaded();
		expect(ongoingCheckbox().checked).toBe(true);
		expect(screen.getByText(t('mcpConsent.duration.untilRevoked'))).toBeTruthy();
		expect(api.post).not.toHaveBeenCalled();
		await fireEvent.click(approveButton());
		const body = api.post.mock.calls[0][1];
		expect(body).toEqual({ access_level: 'read', project_scope: 'selected', project_ids: [kind === 'project' ? 'project-b' : 'project-a'], ongoing: true });
	});

	it('narrows a write request to read with the explicitly selected projects', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		expect(operation('project-a', 'create').disabled).toBe(false);
		expect(operation('project-b', 'create').disabled).toBe(true);
		await fireEvent.click(checkbox('project-a'));
		expect(approveButton().disabled).toBe(true);
		await fireEvent.click(approveButton());
		expect(api.post).not.toHaveBeenCalled();
		await fireEvent.click(checkbox('project-b'));
		await fireEvent.click(approveButton());
		expectDecision('approve', {
			access_level: 'read', project_scope: 'selected', project_ids: ['project-b'], ongoing: true,
		}, actor.token, actor.projectId);
		await waitFor(() => expect(assign).toHaveBeenCalledWith('https://client.example.test/approved'));
		expect(pendingMcpConsentTicket()).toBeNull();
	});

	it('sends each project its own operations when the selection is mixed', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await fireEvent.click(column('create'));
		expect(operation('project-a', 'create').checked).toBe(true);
		expect(operation('project-b', 'create').checked).toBe(false);
		await fireEvent.click(checkbox('project-b'));
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowManage') }));
		expectDecision('approve', {
			access_level: 'manage', project_scope: 'selected', project_ids: ['project-a', 'project-b'],
			project_operations: { 'project-a': ['read', 'create'], 'project-b': ['read'] }, ongoing: true,
		}, actor.token, actor.projectId);
	});

	it('selects read automatically when create or update is chosen and keeps it while one stays chosen', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await fireEvent.click(checkbox('project-a'));
		expect(checkbox('project-a').checked).toBe(false);
		await fireEvent.click(operation('project-a', 'update'));
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-a').disabled).toBe(true);
		await fireEvent.click(operation('project-a', 'create'));
		await fireEvent.click(operation('project-a', 'update'));
		expect(checkbox('project-a').disabled).toBe(true);
		await fireEvent.click(operation('project-a', 'create'));
		expect(checkbox('project-a').disabled).toBe(false);
		expect(checkbox('project-a').checked).toBe(true);
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowRead') }));
		expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-a'], ongoing: true }, actor.token, actor.projectId);
	});

	it('adds read for every project of a chosen create column and never clears read under a chosen write', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await fireEvent.click(checkbox('project-a'));
		await fireEvent.click(column('create'));
		expect(operation('project-a', 'create').checked).toBe(true);
		expect(checkbox('project-a').checked).toBe(true);
		await fireEvent.click(checkbox('project-b'));
		await fireEvent.click(column('read'));
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-b').checked).toBe(false);
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowManage') }));
		expectDecision('approve', {
			access_level: 'manage', project_scope: 'selected', project_ids: ['project-a'],
			project_operations: { 'project-a': ['read', 'create'] }, ongoing: true,
		}, actor.token, actor.projectId);
	});

	it('selects a whole read column and clears it again', async () => {
		render(Page);
		await loaded();
		await fireEvent.click(column('read'));
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-b').checked).toBe(true);
		await fireEvent.click(column('read'));
		expect(checkbox('project-a').checked).toBe(false);
		expect(checkbox('project-b').checked).toBe(false);
		await fireEvent.click(column('read'));
		await fireEvent.click(approveButton());
		expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-a', 'project-b'], ongoing: true }, actor.token, actor.projectId);
	});

	it('previews mixed projects with collapsed service summaries without granting on selection', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		expect(preview().queryByRole('listitem', { name: /project-b/ })).toBeNull();
		await allow('project-a', 'create', 'update');
		await fireEvent.click(checkbox('project-b'));
		expect(projectPreview('project-a').getByText(new RegExp(t('mcpConsent.operations.update')))).toBeTruthy();
		expect(projectPreview('project-b').getByText(t('mcpConsent.operations.read'))).toBeTruthy();
		expect(projectPreview('project-a').getByText(new RegExp(t('mcpConsent.operations.createHelp')))).toBeTruthy();
		expect(projectPreview('project-a').queryByText(/lumen-/)).toBeNull();
		expect(projectPreview('project-b').queryByText('palimpsest-publish_editor')).toBeNull();
		expect(projectPreview('project-b').getByText(t('mcpConsent.preview.resources.palimpsest'))).toBeTruthy();
		expect(preview().queryByText('Lumen')).toBeNull();
		for (const name of ['Drover', 'Palimpsest', 'Waygate']) {
			expect(projectPreview('project-a').getByText(name)).toBeTruthy();
			expect(projectPreview('project-b').getByText(name)).toBeTruthy();
		}
		expect(preview().getAllByText(t('mcpConsent.preview.serviceDetails'))).toHaveLength(2);
		expect(screen.getByText(t('mcpConsent.manage.body'))).toBeTruthy();
		expect(api.post).not.toHaveBeenCalled();
	});

	it('immediately attenuates service summaries when write operations are cleared', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await allow('project-a', 'create');
		expect(preview().getByText(new RegExp(t('mcpConsent.operations.createHelp')))).toBeTruthy();
		await allow('project-a', 'create');
		expect(preview().queryByText('drover-clusters_editor')).toBeNull();
		expect(preview().queryByText(new RegExp(t('mcpConsent.operations.createHelp')))).toBeNull();
		expect(preview().getByText(new RegExp(t('mcpConsent.preview.resources.drover')))).toBeTruthy();
		expect(preview().queryByText(/(?:drover|palimpsest|waygate)-/)).toBeNull();
		expect(screen.getByRole('button', { name: t('mcpConsent.actions.allowRead') })).toBeTruthy();
		expect(api.post).not.toHaveBeenCalled();
	});

	it('never offers write operations on a read-only project', async () => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		expect(screen.getByText(t('mcpConsent.operations.ceiling.read'))).toBeTruthy();
		for (const op of ['create', 'update'] as const) expect(operation('project-b', op).disabled).toBe(true);
		await fireEvent.click(column('update'));
		expect(operation('project-a', 'update').checked).toBe(true);
		expect(operation('project-b', 'update').checked).toBe(false);
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowManage') }));
		expect(api.post.mock.calls[0][1].project_operations).toEqual({ 'project-a': ['read', 'update'] });
	});

	it.each(['missing', 'error'] as const)('never presents %s native service metadata as allowed or verified denial', async (kind) => {
		defaultGets(['mcp:read', 'mcp:write'], [{
			...projects[0],
			service_permissions: kind === 'missing' ? undefined : projects[0].service_permissions,
			service_errors: kind === 'missing' ? undefined : { drover: 'permission_check_unavailable' },
		}]);
		render(Page);
		await loaded();
		await allow('project-a', 'create');
		expect(projectPreview('project-a').getAllByText(t('mcpConsent.preview.service.unavailable'))).toHaveLength(kind === 'missing' ? 3 : 1);
		expect(preview().queryByText('drover-clusters_editor')).toBeNull();
		expect(preview().queryByText('permission_check_unavailable')).toBeNull();
		expect(preview().queryByText(/lumen-/)).toBeNull();
		if (kind === 'missing') expect(preview().queryByText(t('mcpConsent.preview.service.denied'))).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
	});

	it.each([undefined, null])('keeps unavailable cloud metadata %s unknown and read-only', async (canWrite) => {
		defaultGets(['mcp:read', 'mcp:write'], [{ ...projects[0], can_write: canWrite }]);
		render(Page);
		await loaded();
		expect(screen.getByText(t('mcpConsent.operations.ceiling.unknown'))).toBeTruthy();
		expect(operation('project-a', 'create').disabled).toBe(true);
		expect(operation('project-a', 'update').disabled).toBe(true);
		expect(projectPreview('project-a').getByText(t('mcpConsent.preview.cloud.unknown'))).toBeTruthy();
		expect(preview().queryByText(t('mcpConsent.preview.cloud.manage'))).toBeNull();
		expect(approveButton().disabled).toBe(false);
	});

	it('cannot elevate a read request by clicking a disabled write operation', async () => {
		render(Page);
		await loaded();
		await fireEvent.click(operation('project-a', 'update'));
		await fireEvent.click(approveButton());
		expect(api.post.mock.calls[0][1].access_level).toBe('read');
		expect(api.post.mock.calls[0][1]).not.toHaveProperty('project_operations');
	});

	it('blocks duplicate decisions while approval is pending', async () => {
		const decision = deferred<{ redirect_uri: string; effective_ongoing: boolean }>();
		api.post.mockReturnValueOnce(decision.promise);
		render(Page);
		await loaded();
		await fireEvent.click(approveButton());
		expect(ongoingCheckbox().disabled).toBe(true);
		await fireEvent.click(approveButton());
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.deny') }));
		expect(api.post).toHaveBeenCalledTimes(1);
		await act(async () => decision.resolve({ redirect_uri: 'https://client.example.test/approved', effective_ongoing: true }));
	});

	it.each([{ available: [] }, { available: [projects[1]] }])('never uses a current project missing from the authoritative list $available', async ({ available }) => {
		defaultGets(['mcp:read'], available);
		render(Page);
		await loaded();
		expect(approveButton().disabled).toBe(true);
		await fireEvent.click(approveButton());
		expect(api.post).not.toHaveBeenCalled();
	});

	it('denies with the unchanged empty body even with an empty selection', async () => {
		defaultGets(['mcp:read'], []);
		render(Page);
		await loaded();
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.deny') }));
		expectDecision('deny', {}, actor.token, actor.projectId);
	});

	it.each(transitions)('discards both old metadata responses after %s', async (kind) => {
		const oldDetails = deferred<typeof details>();
		const oldProjects = deferred<typeof projects>();
		api.get.mockImplementationOnce(() => oldDetails.promise).mockImplementationOnce(() => oldProjects.promise);
		render(Page);
		await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
		await act(() => transition(kind));
		if (kind !== 'logout' && kind !== 'switching') await loaded();
		await act(async () => {
			oldDetails.resolve({ ...details, client_name: 'Old owner client' });
			oldProjects.resolve([{ id: 'old-project', name: 'Old owner project' }]);
		});
		expect(screen.queryByText('Old owner client')).toBeNull();
		expect(screen.queryByText('Old owner project')).toBeNull();
		expect(api.post).not.toHaveBeenCalled();
		if (kind === 'project') {
			expect(checkbox('project-a').checked).toBe(false);
			expect(checkbox('project-b').checked).toBe(true);
		}
	});

	it('discards an old load failure without clearing the replacement ticket or selection', async () => {
		const old = deferred<typeof details>();
		api.get.mockImplementationOnce(() => old.promise);
		render(Page);
		await act(() => setTicket(otherTicket));
		await loaded();
		await act(async () => old.reject(new Error('old failure')));
		expect(screen.queryByText(t('mcpConsent.error.loadFailed'))).toBeNull();
		expect(approveButton().disabled).toBe(false);
		expect(pendingMcpConsentTicket()).toBe(otherTicket);
	});

	it.each(['consent', 'projects'])('clears old selection after a %s reload failure and retries fresh', async (endpoint) => {
		defaultGets(['mcp:read', 'mcp:write']);
		render(Page);
		await loaded();
		await fireEvent.click(checkbox('project-b'));
		await fireEvent.click(ongoingCheckbox());
		await allow('project-a', 'create');
		api.get.mockImplementation((path: string) => (path === '/api/v1/auth/mcp-projects?preview=true') === (endpoint === 'projects')
			? Promise.reject(new Error('reload failed')) : Promise.resolve(path === '/api/v1/auth/mcp-projects?preview=true' ? projects : details));
		await act(() => { projectSwitching.set(true); projectSwitching.set(false); });
		await screen.findByText(t('mcpConsent.error.loadFailed'));
		expect(screen.queryByRole('checkbox')).toBeNull();
		expect(screen.queryByRole('button', { name: t('mcpConsent.actions.allowManage') })).toBeNull();
		defaultGets();
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.retry') }));
		await loaded();
		expect(checkbox('project-a').checked).toBe(true);
		expect(checkbox('project-b').checked).toBe(false);
		expect(ongoingCheckbox().checked).toBe(true);
		expect(operation('project-a', 'create').checked).toBe(false);
	});

	it.each(transitions)('never redirects or consumes the ticket for an old decision after %s', async (kind) => {
		const decision = deferred<{ redirect_uri: string }>();
		api.post.mockReturnValueOnce(decision.promise);
		render(Page);
		await loaded();
		await fireEvent.click(approveButton());
		await act(() => transition(kind));
		await act(async () => decision.resolve({ redirect_uri: 'https://old-owner.example.test' }));
		expect(assign).not.toHaveBeenCalled();
		expect(pendingMcpConsentTicket()).toBe(kind === 'ticket' ? otherTicket : ticket);
		if (kind !== 'logout' && kind !== 'switching') {
			await loaded();
			await fireEvent.click(approveButton());
			const request = api.post.mock.calls[1];
			expect(request[0]).toContain(kind === 'ticket' ? otherTicket : ticket);
			expect(request[1]).toEqual({ access_level: 'read', project_scope: 'selected', project_ids: [kind === 'project' ? 'project-b' : 'project-a'], ongoing: true });
			expect(request[2]).toBe(kind === 'token' ? 'token-b' : actor.token);
			expect(request[3]).toBe(kind === 'project' ? 'project-b' : actor.projectId);
		}
	});

	it.each(['success', 'failure'])('does not finish a replacement decision when an old decision returns %s', async (outcome) => {
		const old = deferred<{ redirect_uri: string }>();
		const current = deferred<{ redirect_uri: string; effective_ongoing: boolean }>();
		api.post.mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise);
		render(Page);
		await loaded();
		await fireEvent.click(approveButton());
		await act(() => transition('aba'));
		await loaded();
		await fireEvent.click(approveButton());
		await act(async () => {
			if (outcome === 'success') old.resolve({ redirect_uri: 'https://old.example.test' });
			else old.reject(new Error('old decision failed'));
		});
		expect(assign).not.toHaveBeenCalled();
		expect(approveButton().disabled).toBe(true);
		expect(screen.queryByText(t('mcpConsent.error.approveFailed'))).toBeNull();
		await act(async () => current.resolve({ redirect_uri: 'https://current.example.test', effective_ongoing: true }));
		expect(assign).toHaveBeenCalledWith('https://current.example.test');
	});

	it('invalidates in-flight work on unmount', async () => {
		const decision = deferred<{ redirect_uri: string }>();
		api.post.mockReturnValueOnce(decision.promise);
		const rendered = render(Page);
		await loaded();
		await fireEvent.click(approveButton());
		rendered.unmount();
		await act(async () => decision.resolve({ redirect_uri: 'https://late.example.test' }));
		expect(assign).not.toHaveBeenCalled();
		expect(pendingMcpConsentTicket()).toBe(ticket);
	});
});

describe('consent semantic source boundaries', () => {
	beforeEach(() => {
		vi.resetAllMocks(); initLocale('en'); sessionStorage.clear();
		auth.set(actor); projectSwitching.set(false);
		page.set({ url: new URL('http://localhost/oauth/mcp/authorize'), data: {} });
		experience.begin.mockImplementation((_feature, action) => Object.freeze({ segmentId: 'test-segment', actionId: `${action}-${experience.begin.mock.calls.length}` }));
		experience.applied.mockResolvedValue(undefined);
		defaultGets(['mcp:read', 'mcp:write']);
	});
	afterEach(() => { cleanup(); sessionStorage.clear(); initLocale('ko'); });

	it('records finite access and selection choices without client, project, redirect or ticket data', async () => {
		setTicket(ticket); render(Page); await loaded();
		await fireEvent.click(column('read'));
		await fireEvent.click(column('read'));
		const payloads = experience.record.mock.calls.filter(([, type]) => type === 'view.state_changed').map(([, , payload]) => payload);
		expect(payloads).toContainEqual({ state: 'ready', step: 1, access: 'read', selection: 'all' });
		expect(payloads).toContainEqual({ state: 'ready', step: 1, access: 'none', selection: 'none' });
		const serialized = JSON.stringify(payloads);
		for (const forbidden of [ticket, actor.projectId, details.client_id, details.client_name, details.redirect_uri, projects[0].name]) expect(serialized).not.toContain(forbidden);
		expect(api.get.mock.calls[0][3]).toHaveProperty('experience');
	});

	it('labels an unknown displayed server error unavailable rather than attributing the fallback template', async () => {
		api.get.mockRejectedValueOnce(new ApiError(503, 'private-server-detail'));
		setTicket(ticket); render(Page);
		await screen.findByText('private-server-detail');
		expect(experience.message).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ key: null, restoration: 'unavailable', locale: 'unknown' }));
		expect(JSON.stringify(experience.message.mock.calls)).not.toContain('private-server-detail');
		expect(experience.message.mock.calls.some(([, metadata]) => metadata.key === 'public-entry:mcpConsent.error.loadFailed')).toBe(false);
	});

	it('discards an aborted old decision after owner ABA without an old DOM application or diagnostic re-execution', async () => {
		const pending = deferred<{ redirect_uri: string }>(); api.post.mockReturnValue(pending.promise);
		setTicket(ticket); render(Page); await loaded();
		await fireEvent.click(approveButton());
		const decisionContext = api.post.mock.calls[0][4].experience;
		transition('aba');
		pending.resolve({ redirect_uri: details.redirect_uri });
		await waitFor(() => expect(experience.discarded).toHaveBeenCalledWith(decisionContext, 'aborted'));
		expect(experience.applied.mock.calls.some(([context]) => context === decisionContext)).toBe(false);
		expect(api.post).toHaveBeenCalledOnce();
	});

it('emits one applied error for an unconfirmed consent decision, never a ready terminal or a replay', async () => {
	experience.begin.mockImplementation((_feature, action) => Object.freeze({ segmentId: 'segment', actionId: `${action}-${experience.begin.mock.calls.length}` }));
	experience.applied.mockResolvedValue(undefined);
	defaultGets(['mcp:read'], projects, { ongoing_supported: true });
	api.post.mockResolvedValue({ redirect_uri: details.redirect_uri, effective_ongoing: false });
	setTicket(ticket); render(Page); await loaded();
	await fireEvent.click(approveButton());
	const context = api.post.mock.calls[0][4].experience;
	await screen.findByText(t('mcpConsent.error.durationUnconfirmed'));
	expect(experience.applied.mock.calls.filter(([candidate]) => candidate === context)).toHaveLength(1);
	expect(experience.state.mock.calls.filter(([candidate]) => candidate === context).map(([, state]) => state)).toEqual(['loading', 'error']);
	expect(api.post).toHaveBeenCalledOnce();
});
});

describe('MCP consent authorization domain', () => {
	beforeEach(() => {
		vi.resetAllMocks();
		experience.applied.mockResolvedValue(undefined);
		initLocale('ko');
		sessionStorage.clear();
		projectSwitching.set(false);
		setTicket(ticket);
		api.post.mockResolvedValue({ redirect_uri: 'https://client.example.test/approved' });
	});
	afterEach(() => {
		cleanup();
		vi.restoreAllMocks();
		sessionStorage.clear();
		initLocale('ko');
	});
	function withDomain() {
		api.get.mockImplementation((path: string) => Promise.resolve(path === '/api/v1/auth/mcp-projects?preview=true'
			? projects
			: { ...details, domain_id: 'domain-dms', domain_name: 'DMS Lab', scopes: ['mcp:read'], ongoing_supported: true }));
	}

	const domainLabel = () => t('mcpConsent.details.domain');

	it('names the authorization domain on the project step', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }] });
		withDomain();
		render(Page);
		await loaded();
		expect(screen.getByText('DMS Lab')).toBeTruthy();
		expect(screen.getByText('domain-dms')).toBeTruthy();
	});

	it('shows no domain selector when only the connected domain exists', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }] });
		withDomain();
		render(Page);
		await loaded();
		expect(screen.queryByRole('combobox', { name: domainLabel() })).toBeNull();
	});

	it('selects the connected domain by default even when the session list omits it', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-b', name: 'Other' }] });
		withDomain();
		render(Page);
		await loaded();
		const select = screen.getByRole('combobox', { name: domainLabel() }) as HTMLSelectElement;
		expect([...select.options].map((option) => option.value)).toEqual(['domain-dms', 'domain-b']);
		expect(select.value).toBe('domain-dms');
	});

	it('switches the domain in place and refreshes only the project area', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }, { id: 'domain-b', name: 'Other' }] });
		const next = { ...actor, token: 'token-domain-b', projectId: 'project-b', availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }, { id: 'domain-b', name: 'Other' }] };
		domainAuthState.mockReturnValue(next);
		setAuth.mockImplementation((state: typeof next) => auth.set(state));
		api.post.mockResolvedValueOnce({ token: 'token-domain-b' });
		api.get.mockImplementation((path: string, token: string) => {
			const other = token === 'token-domain-b';
			if (path === '/api/v1/auth/mcp-projects?preview=true') return Promise.resolve(other ? [projects[1]] : projects);
			return Promise.resolve({ ...details, scopes: ['mcp:read'], ongoing_supported: true,
				domain_id: other ? 'domain-b' : 'domain-dms', domain_name: other ? 'Other' : 'DMS Lab' });
		});
		render(Page);
		await loaded();
		const select = screen.getByRole('combobox', { name: domainLabel() }) as HTMLSelectElement;
		expect(select.value).toBe('domain-dms');
		expect(screen.queryByRole('button', { name: /도메인 변경|Change domain/ })).toBeNull();
		await fireEvent.change(select, { target: { value: 'domain-b' } });
		await waitFor(() => expect(setAuth).toHaveBeenCalledWith(next));
		expect(api.post).toHaveBeenCalledWith('/api/v1/auth/token/domain', { domain_id: 'domain-b' }, actor.token, undefined,
			{ replayOnUnauthorized: false, suppressAuthRedirect: true, cache: 'no-store' });
		await waitFor(() => expect(api.get).toHaveBeenCalledWith(`/api/v1/auth/mcp-oauth/consents/${ticket}`, 'token-domain-b', 'project-b', getOptions));
		await waitFor(() => expect(checkbox('project-b')).toBeTruthy());
		// Still on the permission step; the client step and the full-page loader never came back.
		expect(screen.getByRole('heading', { name: t('mcpConsent.operations.label') })).toBeTruthy();
		expect(screen.queryByRole('button', { name: commonT('pagination.next') })).toBeNull();
		expect(screen.queryAllByRole('checkbox', { name: /project-a/ })).toHaveLength(0);
		expect((screen.getByRole('combobox', { name: domainLabel() }) as HTMLSelectElement).value).toBe('domain-b');
		expect(goto).not.toHaveBeenCalled();
		// The refreshed session, not the old one, is used to decide.
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.allowRead') }));
		await waitFor(() => expectDecision('approve', { access_level: 'read', project_scope: 'selected', project_ids: ['project-b'], ongoing: true }, 'token-domain-b', 'project-b'));
	});

	it('keeps the request and the old selection when a domain switch fails', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }, { id: 'domain-b', name: 'Other' }] });
		withDomain();
		api.post.mockRejectedValueOnce(new Error('switch failed'));
		render(Page);
		await loaded();
		await fireEvent.change(screen.getByRole('combobox', { name: domainLabel() }), { target: { value: 'domain-b' } });
		await screen.findByText(t('mcpConsent.domain.switchFailed'));
		expect(setAuth).not.toHaveBeenCalled();
		expect((screen.getByRole('combobox', { name: domainLabel() }) as HTMLSelectElement).value).toBe('domain-dms');
		expect(checkbox('project-a')).toBeTruthy();
		expect(pendingMcpConsentTicket()).toBe(ticket);
	});

	it('falls back to the load error with retry when the refresh after a domain switch fails', async () => {
		auth.set({ ...actor, availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }, { id: 'domain-b', name: 'Other' }] });
		const next = { ...actor, token: 'token-domain-b', projectId: 'project-b', availableDomains: [{ id: 'domain-dms', name: 'DMS Lab' }, { id: 'domain-b', name: 'Other' }] };
		domainAuthState.mockReturnValue(next);
		setAuth.mockImplementation((state: typeof next) => auth.set(state));
		api.post.mockResolvedValueOnce({ token: 'token-domain-b' });
		let failRefresh = true;
		api.get.mockImplementation((path: string, token: string) => {
			const other = token === 'token-domain-b';
			if (other && failRefresh) return Promise.reject(new Error('refresh failed'));
			if (path === '/api/v1/auth/mcp-projects?preview=true') return Promise.resolve(other ? [projects[1]] : projects);
			return Promise.resolve({ ...details, scopes: ['mcp:read'], ongoing_supported: true,
				domain_id: other ? 'domain-b' : 'domain-dms', domain_name: other ? 'Other' : 'DMS Lab' });
		});
		render(Page);
		await loaded();
		await fireEvent.change(screen.getByRole('combobox', { name: domainLabel() }), { target: { value: 'domain-b' } });
		await screen.findByText(t('mcpConsent.error.loadFailed'));
		// Never keep showing the previous domain once the session has moved on.
		expect(screen.queryByText('domain-dms')).toBeNull();
		expect(screen.queryByRole('combobox', { name: domainLabel() })).toBeNull();
		failRefresh = false;
		await fireEvent.click(screen.getByRole('button', { name: t('mcpConsent.actions.retry') }));
		await fireEvent.click(await screen.findByRole('button', { name: commonT('pagination.next') }));
		await screen.findByRole('heading', { name: t('mcpConsent.operations.label') });
		expect((screen.getByRole('combobox', { name: domainLabel() }) as HTMLSelectElement).value).toBe('domain-b');
	});
});
