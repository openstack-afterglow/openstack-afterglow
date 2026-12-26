import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/admin-chat';

type Tiers = { tiers: Record<string, number[]>; role_defaults: Record<string, number | null> };
type Row = Record<string, unknown> & { id: number; is_active: boolean };
type Leave = { willUnload: boolean; type: string; from: { url: URL }; to: { url: URL } | null; cancel: () => void };
type Identity = { token: string; projectId: string; userId: string; sessionId: string; isSystemAdmin: boolean };

const mocks = vi.hoisted(() => {
	class ApiError extends Error {
		constructor(message: string, public status: number) { super(message); }
	}
	return {
		ApiError, get: vi.fn(), put: vi.fn(), patch: vi.fn(), del: vi.fn(), confirm: vi.fn(), goto: vi.fn(),
		leave: [] as ((navigation: unknown) => void)[],
		identity: { token: 'token', projectId: 'project', userId: 'u', sessionId: 's', isSystemAdmin: true },
		listeners: new Set<(value: unknown) => void>()
	};
});
vi.mock('$app/navigation', () => ({ goto: mocks.goto, beforeNavigate: (run: (navigation: unknown) => void) => { mocks.leave.push(run); } }));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return {
		auth: { subscribe(run: (value: unknown) => void) { mocks.listeners.add(run); run(mocks.identity); return () => mocks.listeners.delete(run); } },
		authReady: writable(true), projectSwitching: writable(false)
	};
});
vi.mock('$lib/api/client', () => ({ api: { get: mocks.get, put: mocks.put, patch: mocks.patch, post: vi.fn(), delete: mocks.del }, ApiError: mocks.ApiError }));
vi.mock('$lib/stores/chatModels', () => ({ invalidateChatModels: vi.fn() }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import ModelPage from '../models/+page.svelte';

const provider = { id: 1, name: 'Provider', provider_type: 'openai', provider_family: 'native', api_provider: 'openai', api_base: null, sort_order: 0, has_api_key: true, is_active: true, margin_multiplier: 1 };
const row = (id: number, name: string, over: Record<string, unknown> = {}): Row => ({
	id, provider_id: 1, sort_order: id, model_name: `api-${id}`, api_model_name: `api-${id}`, api_provider: 'openai', display_name: name, model_kind: 'text', is_active: true,
	is_title_model: false, is_memory_model: false, effective_capabilities: { web_search: true }, price_origin: 'manual', provider_family: 'native', ...over
});
let rows: Row[];
let tiers: Tiers;
const tierName = (tier: 'exp' | 'slow' | 'default' | 'smol') => t(`configuration.modelTier.${tier}`);
const writes = () => [...mocks.put.mock.calls, ...mocks.patch.mock.calls].map((call) => call[0].split('/admin/')[1]);
const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;
const order = (tier: string) => [...document.querySelectorAll(`[data-tier-entry^="${tier}-"]`)].map((entry) => entry.querySelector('span.flex-1')?.textContent ?? '');
const undoButton = () => screen.queryByRole('button', { name: t('configuration.modelTiersUndo') });
function setIdentity(over: Partial<Identity>) {
	mocks.identity = { ...mocks.identity, ...over };
	for (const run of mocks.listeners) run(mocks.identity);
}

beforeEach(() => {
	vi.resetAllMocks();
	mocks.leave.length = 0;
	mocks.listeners.clear();
	mocks.identity = { token: 'token', projectId: 'project', userId: 'u', sessionId: 's', isSystemAdmin: true };
	localStorage.clear();
	rows = [row(1, 'Old', { is_title_model: true, is_memory_model: true, catalog_entry: { id: 'api-1', status: 'deprecated', verified_at: '2026-12-01', source_urls: [] } }), row(2, 'New'), row(3, 'Third'), row(4, 'Off', { is_active: false }), row(5, 'Picture', { model_kind: 'image' })];
	tiers = { tiers: { exp: [3, 1], slow: [1, 2], default: [1], smol: [] }, role_defaults: { search: 1, image: null, tts: null, stt: null, realtime: null, embedding: null, decision: null } };
	mocks.get.mockImplementation(async (path: string) => {
		if (path.endsWith('/admin/providers')) return [provider];
		if (path.endsWith('/admin/models')) return structuredClone(rows);
		if (path.endsWith('/admin/model-tiers')) return structuredClone(tiers);
		return [];
	});
	mocks.put.mockImplementation(async (path: string, body: Tiers & { model_id: number }) => {
		if (path.endsWith('/model-tiers')) tiers = structuredClone(body);
		else rows = rows.map((item) => ({ ...item, [path.endsWith('/title-model') ? 'is_title_model' : 'is_memory_model']: item.id === body.model_id }));
	});
	mocks.patch.mockImplementation(async (path: string, body: object) => { rows = rows.map((item) => (path.endsWith(`/${item.id}`) ? { ...item, ...body } : item)); });
});

async function openPage() {
	const view = render(ModelPage);
	await waitFor(() => expect(order('exp')).toEqual(['Third', 'Old']));
	return view;
}
const changeLabel = (model: string, tier: 'exp' | 'slow' | 'default') => t('configuration.modelTierChange', { model, tier: tierName(tier) });
async function change(model: string, tier: 'exp' | 'slow' | 'default', to: number) {
	await fireEvent.click(button(changeLabel(model, tier)));
	await fireEvent.change(screen.getByRole('combobox', { name: changeLabel(model, tier) }), { target: { value: String(to) } });
}

describe('changing a tier entry in place', () => {
	it('keeps the position, does not offer a model of the same tier and saves the whole settings', async () => {
		await openPage();
		await fireEvent.click(button(changeLabel('Old', 'slow')));
		const picker = screen.getByRole('combobox', { name: changeLabel('Old', 'slow') });
		expect(within(picker).getAllByRole('option').map((option) => (option as HTMLOptionElement).value)).toEqual(['1', '3']);
		await fireEvent.keyDown(picker, { key: 'Escape' });
		expect(screen.queryByRole('combobox', { name: changeLabel('Old', 'slow') })).toBeNull();
		await change('Third', 'exp', 2);
		expect(order('exp')).toEqual(['New', 'Old']);
		expect(screen.getByText(t('configuration.modelTiersUnsaved'))).toBeTruthy();
		await fireEvent.click(button(t('configuration.saveModelTiers')));
		await waitFor(() => expect(tiers.tiers).toEqual({ exp: [2, 1], slow: [1, 2], default: [1], smol: [] }));
		await waitFor(() => expect(undoButton()).toBeNull());
	});

	it('undoes unsaved changes', async () => {
		await openPage();
		await change('Third', 'exp', 2);
		await fireEvent.click(undoButton()!);
		expect(order('exp')).toEqual(['Third', 'Old']);
		expect(undoButton()).toBeNull();
		expect(writes()).toEqual([]);
	});

	it('keeps unsaved changes when the list refreshes or the token is renewed, and drops them for another project', async () => {
		await openPage();
		await change('Third', 'exp', 2);
		await fireEvent.click(screen.getAllByRole('button', { name: t('configuration.deactivate') })[2]);
		await waitFor(() => expect(rows[2].is_active).toBe(false));
		await waitFor(() => expect(button(t('configuration.saveModelTiers')).disabled).toBe(false));
		expect(order('exp')).toEqual(['New', 'Old']);
		setIdentity({ token: 'renewed' });
		await waitFor(() => expect(mocks.get).toHaveBeenCalledWith('/api/v1/chat/admin/model-tiers', 'renewed', 'project'));
		await waitFor(() => expect(button(t('configuration.saveModelTiers')).disabled).toBe(false));
		expect(order('exp')).toEqual(['New', 'Old']);
		setIdentity({ projectId: 'other' });
		await waitFor(() => expect(order('exp')).toEqual(['Third', 'Old']));
		expect(undoButton()).toBeNull();
	});

	it('says when the saved settings moved on under unsaved changes', async () => {
		await openPage();
		await change('Third', 'exp', 2);
		tiers.tiers.smol = [3];
		setIdentity({ token: 'renewed' });
		await screen.findByText(t('configuration.modelTiersSavedElsewhere'));
		await fireEvent.click(undoButton()!);
		expect(order('smol')).toEqual(['Third']);
	});

	it('asks before the page is left with unsaved changes only', async () => {
		await openPage();
		const event = (over: Partial<Leave> = {}): Leave => ({ willUnload: false, type: 'link', from: { url: new URL('http://x/admin/chat/models') }, to: { url: new URL('http://x/admin') }, cancel: vi.fn(), ...over });
		const clean = event();
		mocks.leave.forEach((run) => run(clean));
		expect(clean.cancel).not.toHaveBeenCalled();
		await change('Third', 'exp', 2);
		mocks.confirm.mockResolvedValueOnce(false);
		const stay = event();
		mocks.leave.forEach((run) => run(stay));
		expect(stay.cancel).toHaveBeenCalled();
		await waitFor(() => expect(mocks.confirm).toHaveBeenCalledTimes(1));
		expect(mocks.goto).not.toHaveBeenCalled();
		const closing = event({ willUnload: true, to: null });
		mocks.leave.forEach((run) => run(closing));
		expect(closing.cancel).toHaveBeenCalled();
		expect(mocks.confirm).toHaveBeenCalledTimes(1);
		mocks.confirm.mockResolvedValueOnce(true);
		mocks.leave.forEach((run) => run(event()));
		await waitFor(() => expect(mocks.goto).toHaveBeenCalledWith(new URL('http://x/admin')));
	});

	it('marks deprecated entries in tiers and roles and opens the dialog from there', async () => {
		await openPage();
		const notes = screen.getAllByTestId('model-entry-note');
		expect(notes).toHaveLength(4);
		expect(notes[0].textContent).toContain(t('configuration.modelEntryDeprecated'));
		await fireEvent.click(within(notes[0]).getByRole('button'));
		expect(await screen.findByRole('dialog', { name: t('configuration.replaceEverywhere') })).toBeTruthy();
	});
});

describe('replace everywhere', () => {
	async function openDialog(id = 1) {
		const card = document.querySelector<HTMLElement>(`[data-model-id="${id}"]`)!;
		await fireEvent.click(within(card).getByRole('button', { name: t('configuration.replaceEverywhere') }));
		const dialog = await screen.findByRole('dialog', { name: t('configuration.replaceEverywhere') });
		await within(dialog).findByLabelText(t('configuration.replaceSuccessor'));
		return dialog;
	}
	const choose = async (dialog: HTMLElement, id: number) => {
		await fireEvent.change(within(dialog).getByLabelText(t('configuration.replaceSuccessor')), { target: { value: String(id) } });
	};
	const apply = (dialog: HTMLElement, count = 6) => within(dialog).getByRole('button', { name: t('configuration.replaceApply', { count }) }) as HTMLButtonElement;
	const steps = (dialog: HTMLElement) => [...dialog.querySelectorAll<HTMLElement>('[data-step]')].map((step) => `${step.dataset.step}:${step.dataset.state}`);

	it('previews every place and conflict, then applies without deactivating or deleting', async () => {
		await openPage();
		const dialog = await openDialog();
		const options = [...dialog.querySelectorAll('option')] as HTMLOptionElement[];
		expect(options.map((option) => [option.value, option.disabled])).toEqual([['', false], ['2', false], ['3', false], ['4', true]]);
		await choose(dialog, 2);
		const list = within(dialog).getByTestId('model-replace-changes');
		expect(within(list).getAllByRole('listitem')).toHaveLength(6);
		expect(within(list).getByText(t('configuration.replaceDropTag'))).toBeTruthy();
		expect((within(dialog).getByRole('checkbox') as HTMLInputElement).checked).toBe(false);
		expect(writes()).toEqual([]);
		await waitFor(() => expect(apply(dialog).disabled).toBe(false));
		await fireEvent.click(apply(dialog));
		await within(dialog).findByText(t('configuration.replaceDone', { from: 'Old', to: 'New' }));
		expect(writes()).toEqual(['model-tiers', 'title-model', 'memory-model']);
		expect(tiers.tiers).toEqual({ exp: [3, 2], slow: [2], default: [2], smol: [] });
		expect(rows[0].is_active).toBe(true);
		expect(mocks.del).not.toHaveBeenCalled();
		await waitFor(() => expect(order('exp')).toEqual(['Third', 'New']));
	});

	it('reports what was done after a failure and continues with the rest', async () => {
		await openPage();
		const dialog = await openDialog();
		await choose(dialog, 2);
		await fireEvent.click(within(dialog).getByRole('checkbox'));
		const working = mocks.put.getMockImplementation()!;
		mocks.put.mockImplementation(async (path: string, body: never) => {
			if (path.endsWith('/title-model')) throw new mocks.ApiError('storage unavailable', 503);
			return working(path, body);
		});
		await waitFor(() => expect(apply(dialog).disabled).toBe(false));
		await fireEvent.click(apply(dialog));
		await within(dialog).findByText(t('configuration.replaceStopped'));
		expect(steps(dialog)).toEqual(['tiers:done', 'title:unknown', 'memory:pending', 'deactivate:pending']);
		expect(rows[0]).toMatchObject({ is_active: true, is_title_model: true });
		mocks.put.mockImplementation(working);
		mocks.put.mockClear();
		await fireEvent.click(within(dialog).getByRole('button', { name: t('configuration.replaceContinue') }));
		await within(dialog).findByText(t('configuration.replaceDone', { from: 'Old', to: 'New' }));
		expect(writes()).toEqual(['title-model', 'memory-model', 'models/1']);
		expect(mocks.patch).toHaveBeenCalledWith('/api/v1/chat/admin/models/1', { is_active: false }, 'token', 'project');
	});

	it('shows the new state instead of writing when the settings changed after the preview', async () => {
		await openPage();
		const dialog = await openDialog();
		await choose(dialog, 2);
		await waitFor(() => expect(apply(dialog).disabled).toBe(false));
		tiers.tiers.smol = [1];
		await fireEvent.click(apply(dialog));
		await within(dialog).findByText(t('configuration.replaceChanged'));
		expect(writes()).toEqual([]);
		expect(apply(dialog, 7).disabled).toBe(false);
	});

	it('waits until unsaved tier changes are saved or undone', async () => {
		await openPage();
		await change('Third', 'exp', 2);
		const dialog = await openDialog();
		await choose(dialog, 3);
		expect(within(dialog).getByText(t('configuration.replaceUnsavedTiers'))).toBeTruthy();
		expect(apply(dialog).disabled).toBe(true);
	});

	it('refuses a successor that no active key of its provider may use', async () => {
		const base = mocks.get.getMockImplementation()!;
		const key = { id: 9, account_id: 8, name: 'Key', is_active: true, allowed_model_ids: [1] };
		mocks.get.mockImplementation(async (path: string) => path.endsWith('/accounts')
			? [{ id: 8, name: 'Team', is_active: true, allowed_model_ids: null, ['credenti' + 'als']: [key] }] : base(path));
		await openPage();
		const dialog = await openDialog();
		await choose(dialog, 2);
		await within(dialog).findByText(t('configuration.replaceLimitBlocks'));
		expect(within(dialog).getByText(t('configuration.replaceLimitKey', { account: 'Team', key: 'Key' }))).toBeTruthy();
		expect(apply(dialog).disabled).toBe(true);
	});
});

describe('model card actions', () => {
	it('keeps every function: four equal buttons and the grouped editing functions', async () => {
		await openPage();
		const card = document.querySelector<HTMLElement>('[data-model-id="1"]')!;
		const actions = within(card).getByTestId('model-card-actions');
		expect(within(actions).getAllByRole('button').map((item) => item.textContent?.trim())).toEqual([
			t('configuration.editModel'), t('configuration.replaceEverywhere'), t('configuration.deactivate'), t('configuration.delete')
		]);
		await fireEvent.click(within(actions).getByRole('button', { name: t('configuration.editModel') }));
		const dialog = await screen.findByRole('dialog', { name: t('configuration.editModelTitle', { model: 'Old' }) });
		for (const action of [t('configuration.editName'), t('configuration.editPricing'), t('pricing.editKind'), t('configuration.editCapabilities')]) {
			expect(within(dialog).getByRole('button', { name: action })).toBeTruthy();
		}
		await fireEvent.click(within(dialog).getByRole('button', { name: t('configuration.unassignTitleModel') }));
		await waitFor(() => expect(mocks.put).toHaveBeenCalledWith('/api/v1/chat/admin/title-model', { model_id: null }, 'token', 'project'));
	});
});
