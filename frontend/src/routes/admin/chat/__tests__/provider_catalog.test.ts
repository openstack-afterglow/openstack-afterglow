import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { writable } from 'svelte/store';
import { t as nativeT } from '$lib/i18n/ns/native-providers';

const mocks = vi.hoisted(() => {
	const { writable } = require('svelte/store');
	class ApiError extends Error {
		constructor(message: string, public status: number) { super(message); }
	}
	return {
		get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn(),
		auth: writable({ token: 'token', projectId: 'project' }),
		authReady: writable(true), projectSwitching: writable(false),
		confirm: vi.fn(), invalidate: vi.fn(), ApiError
	};
});
vi.mock('$lib/stores/auth', () => ({ auth: mocks.auth, authReady: mocks.authReady, projectSwitching: mocks.projectSwitching }));
// Personal extension permissions are unrelated to these admin flows; do not consume API fixtures.
vi.mock('$lib/stores/servicePermissions', () => ({
	serviceCapabilities: writable<(leaf: string) => boolean>(() => false),
	projectPermissions: writable({ permissions: null, loading: false, error: '' })
}));
vi.mock('$lib/api/client', () => ({
	api: { get: mocks.get, post: mocks.post, patch: mocks.patch, delete: mocks.delete },
	ApiError: mocks.ApiError
}));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog: mocks.confirm }));
vi.mock('$lib/stores/chatModels', () => ({ invalidateChatModels: mocks.invalidate }));
vi.mock('$lib/stores/toast', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import ProviderPage from '../+page.svelte';
import { openModelEditor } from '$lib/components/admin/chat/__tests__/openModelEditor';
import ModelPage from '../models/+page.svelte';

const nim = {
	id: 7, name: 'NVIDIA NIM', provider_type: 'openai', api_provider: 'openai', sort_order: 20,
	api_base: 'https://nim.example/v1', auth_mode: 'api_key', has_api_key: true,
	has_credentials: true, is_active: true, margin_multiplier: 1, models_dev_provider_id: null
};
const other = { ...nim, id: 2, name: 'Other', api_provider: 'other', sort_order: 0 };
const empty = { ...nim, id: 9, name: 'Empty', api_provider: 'empty', sort_order: 20 };
const model = {
	id: 70, provider_id: 7, model_name: 'openai/nemotron', api_model_name: 'nemotron',
	api_provider: 'openai', display_name: 'Nemotron', sort_order: 10, is_active: true,
	is_title_model: true, model_kind: 'text', price_source: 'manual',
	input_price_per_million: '1.25', output_price_per_million: '5',
	effective_input_price_per_million: '1.25', effective_output_price_per_million: '5',
	effective_price_source: 'manual', capabilities: { vision: true },
	cache_read_price_per_million: '0.2', models_dev_model_id: null
};
const second = { ...model, id: 71, display_name: 'Second', model_name: 'openai/second', sort_order: 0, is_title_model: false };
const hidden = { ...model, id: 20, provider_id: 2, display_name: 'Hidden', model_name: 'openai/hidden', sort_order: 100, is_title_model: false };
const image = { ...second, id: 72, display_name: 'Image', model_name: 'openai/image', model_kind: 'image', sort_order: 5 };
const providerTabStorageKey = 'afterglow.admin.models.providerTab';
const hiddenKindsStorageKey = 'afterglow.admin.models.hiddenKinds';
let providers: typeof nim[];
let models: (typeof model & { display_order?: number })[];

type ModelOrderRequest = { provider_id: number; expected_model_ids: number[]; model_ids: number[] };
function persistModelOrder(body: ModelOrderRequest) {
	const expected = models.filter((row) => row.provider_id === body.provider_id)
		.sort((a, b) => (a.display_order ?? a.sort_order) - (b.display_order ?? b.sort_order) || a.id - b.id).map((row) => row.id);
	if (JSON.stringify(expected) !== JSON.stringify(body.expected_model_ids)) throw new mocks.ApiError('order conflict', 409);
	const ranks = new Map(body.model_ids.map((id, index) => [id, index]));
	models = models.map((row) => {
		if (row.provider_id !== body.provider_id) return row;
		const rank = ranks.get(row.id)!;
		return row.display_order == null ? { ...row, sort_order: rank } : { ...row, sort_order: rank, display_order: rank + 1 };
	});
}

function modelRow(id: number): HTMLElement {
	const checkbox = screen.getByRole('checkbox', { name: `${models.find((row) => row.id === id)!.display_name} 선택` });
	return checkbox.closest('[data-model-id]') as HTMLElement;
}
function providerRow(id: number): HTMLElement {
	return screen.getByText(providers.find((row) => row.id === id)!.name).closest('[data-provider-id]') as HTMLElement;
}
function rowOrder(container: HTMLElement): number[] {
	return Array.from(container.querySelectorAll('[data-model-id]'), (row) => Number(row.getAttribute('data-model-id')));
}
function deferred<T>() {
	return Promise.withResolvers<T>();
}

/** jsdom has no layout: give the source's list 40 px rows on a 50 px pitch. */
function layout(source: HTMLElement): HTMLElement[] {
	const list = source.parentElement!;
	const rows = [...list.children] as HTMLElement[];
	list.getBoundingClientRect = () => new DOMRect(0, 0, 600, rows.length * 50);
	rows.forEach((row, i) => { row.getBoundingClientRect = () => new DOMRect(0, i * 50, 600, 40); });
	return rows;
}
async function pointerEvent(target: EventTarget, type: string, y: number) {
	const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: 10, clientY: y });
	Object.defineProperties(event, { pointerId: { value: 1 }, pointerType: { value: 'mouse' } });
	await fireEvent(target as Element, event);
}
async function startDrag(source: HTMLElement) {
	const rows = layout(source);
	const y = rows.indexOf(source) * 50 + 20;
	await pointerEvent(source, 'pointerdown', y);
	await pointerEvent(window, 'pointermove', y + 6);
}
async function dragModel(source: HTMLElement, target: HTMLElement, edge: 'before' | 'after') {
	await startDrag(source);
	const rows = [...source.parentElement!.children];
	const at = rows.indexOf(target);
	const y = at * 50 - (rows.indexOf(source) < at ? 50 : 0) + (edge === 'before' ? 5 : 35);
	await pointerEvent(window, 'pointermove', y);
	await pointerEvent(window, 'pointerup', y);
	// The action swallows the click that follows a real drag until the next task.
	await new Promise((resolve) => setTimeout(resolve, 0));
}

beforeEach(() => {
	vi.resetAllMocks();
	localStorage.removeItem(providerTabStorageKey);
	localStorage.removeItem(hiddenKindsStorageKey);
	localStorage.setItem(providerTabStorageKey, '7');
	mocks.auth.set({ token: 'token', projectId: 'project' });
	mocks.authReady.set(true); mocks.projectSwitching.set(false);
	providers = [{ ...nim }, { ...empty }, { ...other }];
	models = [{ ...model }, { ...hidden }, { ...second }];
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/api/v1/chat/admin/providers') return providers.map((row) => ({ ...row }));
		if (path === '/api/v1/chat/admin/models') return models.map((row) => ({ ...row }));
		return [];
	});
	mocks.post.mockImplementation(async (path: string, body: ModelOrderRequest) => {
		if (path === '/api/v1/chat/admin/models/reorder') persistModelOrder(body);
	});
	mocks.patch.mockImplementation(async (path: string, body: Record<string, unknown>) => {
		const id = Number(path.split('/').at(-1));
		if (path.includes('/providers/')) {
			providers = providers.map((row) => row.id === id ? { ...row, ...body } : row);
			models = models.map((row) => row.provider_id === id && 'api_provider' in body ? { ...row, api_provider: String(body.api_provider) } : row);
		} else {
			models = models.map((row) => row.id === id ? { ...row, ...body } : row);
		}
		return {};
	});
	mocks.delete.mockImplementation(async (path: string) => {
		models = models.filter((row) => row.id !== Number(path.split('/').at(-1)));
	});
	mocks.confirm.mockResolvedValue(true);
});

describe('provider catalog administration', () => {
	it('renames the public qualifier without changing the connection and preserves a rejected draft for retry', async () => {
		render(ProviderPage);
		await screen.findByText('NVIDIA NIM');
		await fireEvent.click(within(providerRow(7)).getByRole('button', { name: '표시 설정 수정' }));
		const dialog = screen.getByRole('dialog', { name: '프로바이더 표시 설정' });
		expect(within(dialog).getByText('openai')).toBeTruthy();
		await fireEvent.input(within(dialog).getByRole('textbox', { name: '표시 이름' }), { target: { value: 'NVIDIA' } });
		await fireEvent.input(within(dialog).getByRole('textbox', { name: 'API provider' }), { target: { value: 'nvidia' } });
		await fireEvent.input(within(dialog).getByRole('textbox', { name: '프로바이더 표시 순서' }), { target: { value: '0' } });
		mocks.patch.mockRejectedValueOnce(new mocks.ApiError('private upstream details', 409));
		await fireEvent.click(within(dialog).getByRole('button', { name: '저장' }));
		await within(dialog).findByRole('alert');
		expect((within(dialog).getByRole('textbox', { name: '표시 이름' }) as HTMLInputElement).value).toBe('NVIDIA');
		expect((within(dialog).getByRole('textbox', { name: 'API provider' }) as HTMLInputElement).value).toBe('nvidia');
		expect((within(dialog).getByRole('textbox', { name: '프로바이더 표시 순서' }) as HTMLInputElement).value).toBe('0');
		expect(screen.queryByText('private upstream details')).toBeNull();
		expect(within(providerRow(7)).getByText('NVIDIA NIM')).toBeTruthy();
		await fireEvent.click(within(dialog).getByRole('button', { name: '저장' }));
		await screen.findByText('NVIDIA');
		await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
		expect(within(providerRow(7)).getByText('연결: openai')).toBeTruthy();
		expect(within(providerRow(7)).getByText('nvidia')).toBeTruthy();
		await fireEvent.click(within(providerRow(7)).getByRole('button', { name: '표시 설정 수정' }));
		expect((screen.getByRole('textbox', { name: '표시 이름' }) as HTMLInputElement).value).toBe('NVIDIA');
	});

	it('keeps public creation fields after failure but requires a fresh credential for retry', async () => {
		render(ProviderPage);
		await screen.findByText('NVIDIA NIM');
		await fireEvent.input(screen.getByRole('textbox', { name: '이름' }), { target: { value: 'New NVIDIA' } });
		await fireEvent.input(screen.getByRole('textbox', { name: 'API provider' }), { target: { value: 'nvidia' } });
		await fireEvent.input(screen.getByRole('textbox', { name: '프로바이더 표시 순서' }), { target: { value: '3' } });
		await fireEvent.change(screen.getByRole('combobox', { name: '연결 방식' }), { target: { value: 'openai-compatible' } });
		await fireEvent.input(screen.getByRole('textbox', { name: nativeT('compatible.baseUrl') }), { target: { value: 'https://new.example/v1' } });
		await fireEvent.input(screen.getByLabelText('API 키'), { target: { value: 'draft-secret' } });
		mocks.post.mockRejectedValueOnce(new mocks.ApiError('draft-secret', 503));
		await fireEvent.click(screen.getByRole('button', { name: '+ 프로바이더 추가' }));
		await screen.findByRole('alert');
		expect((screen.getByRole('textbox', { name: 'API provider' }) as HTMLInputElement).value).toBe('nvidia');
		expect((screen.getByRole('textbox', { name: '프로바이더 표시 순서' }) as HTMLInputElement).value).toBe('3');
		expect((screen.getByRole('textbox', { name: nativeT('compatible.baseUrl') }) as HTMLInputElement).value).toBe('https://new.example/v1');
		expect((screen.getByLabelText('API 키') as HTMLInputElement).value).toBe('');
		await fireEvent.input(screen.getByLabelText('API 키'), { target: { value: 'fresh-retry-secret' } });
		mocks.post.mockImplementationOnce(async (_path: string, body: Record<string, unknown>) => {
			expect(body.api_key).toBe('fresh-retry-secret');
			const created = { ...nim, ...body, id: 12 };
			providers.push(created);
			return created;
		});
		await fireEvent.click(screen.getByRole('button', { name: '+ 프로바이더 추가' }));
		await screen.findByText('New NVIDIA');
		expect(within(providerRow(12)).getByText('연결: openai')).toBeTruthy();
		expect(within(providerRow(12)).getByText('nvidia')).toBeTruthy();
		expect((screen.getByLabelText('API 키') as HTMLInputElement).value).toBe('');
	});

	it('refuses invalid provider qualifiers, blank names and out-of-range or fractional order before mutation', async () => {
		render(ProviderPage);
		await screen.findByText('NVIDIA NIM');
		await fireEvent.click(within(providerRow(7)).getByRole('button', { name: '표시 설정 수정' }));
		const dialog = screen.getByRole('dialog');
		for (const value of ['', 'NVIDIA', '1nvidia', 'bad/value', 'a'.repeat(41)]) {
			await fireEvent.input(within(dialog).getByRole('textbox', { name: 'API provider' }), { target: { value } });
			await fireEvent.click(within(dialog).getByRole('button', { name: '저장' }));
			expect(within(dialog).getByRole('textbox', { name: 'API provider' }).getAttribute('aria-invalid')).toBe('true');
		}
		await fireEvent.input(within(dialog).getByRole('textbox', { name: 'API provider' }), { target: { value: 'nvidia' } });
		for (const value of ['', '-1', '1.5', '2147483648', 'Infinity', '1e2']) {
			await fireEvent.input(within(dialog).getByRole('textbox', { name: '프로바이더 표시 순서' }), { target: { value } });
			await fireEvent.click(within(dialog).getByRole('button', { name: '저장' }));
			expect(within(dialog).getByRole('textbox', { name: '프로바이더 표시 순서' }).getAttribute('aria-invalid')).toBe('true');
		}
		await fireEvent.input(within(dialog).getByRole('textbox', { name: '프로바이더 표시 순서' }), { target: { value: '2147483647' } });
		await fireEvent.input(within(dialog).getByRole('textbox', { name: '표시 이름' }), { target: { value: '  ' } });
		await fireEvent.click(within(dialog).getByRole('button', { name: '저장' }));
		expect(within(dialog).getByRole('textbox', { name: '표시 이름' }).getAttribute('aria-invalid')).toBe('true');
		expect(mocks.patch).not.toHaveBeenCalled();
	});

	it('uses rank then ID ordering for provider rows, all provider controls and registered models', async () => {
		providers = [{ ...nim, sort_order: 0 }, { ...empty, sort_order: 0 }, { ...other, sort_order: 5 }];
		models = [{ ...model, sort_order: 0 }, { ...second, sort_order: 0 }, { ...hidden }, { ...second, id: 90, provider_id: 9, display_name: 'Third group' }];
		const view = render(ProviderPage);
		await screen.findByText('NVIDIA NIM');
		expect(Array.from(view.container.querySelectorAll('[data-provider-id]'), (row) => Number(row.getAttribute('data-provider-id')))).toEqual([7, 9, 2]);
		view.unmount();
		const modelView = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const panel = screen.getByRole('tabpanel', { name: 'NVIDIA NIM' });
		expect(within(panel).getAllByRole('heading').map((heading) => heading.textContent)).toEqual(['텍스트 · 2']);
		expect(rowOrder(modelView.container)).toEqual([70, 71]);
		expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['NVIDIA NIM', 'Empty', 'Other']);
		await fireEvent.click(screen.getByRole('button', { name: '+ 모델 추가' }));
		expect(within(screen.getByLabelText('조회 프로바이더')).getAllByRole('option').slice(1).map((option) => option.textContent)).toEqual(['NVIDIA NIM', 'Empty', 'Other']);
		await fireEvent.click(screen.getByRole('button', { name: '직접 입력' }));
		expect(within(screen.getByLabelText('조회 프로바이더')).getAllByRole('option').slice(1).map((option) => option.textContent)).toEqual(['NVIDIA NIM', 'Empty', 'Other']);
	});

	it('clears selection on provider and kind changes and bulk deletes only visible models', async () => {
		models.push(image);
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		await fireEvent.click(screen.getByRole('checkbox', { name: 'Nemotron 선택' }));
		await fireEvent.click(screen.getByRole('tab', { name: 'Other' }));
		expect(screen.queryByRole('button', { name: /선택 삭제/ })).toBeNull();
		expect(screen.getByRole('checkbox', { name: 'Hidden 선택' })).toBeTruthy();
		await fireEvent.click(screen.getByRole('tab', { name: 'NVIDIA NIM' }));
		expect(rowOrder(view.container)).toEqual([71, 70, 72]);
		for (const action of ['수정', '모든 곳에서 교체', 'Nemotron 위로 이동', 'Nemotron 아래로 이동', '비활성화', '삭제']) {
			expect(within(modelRow(70)).getByRole('button', { name: action })).toBeTruthy();
		}
		await fireEvent.click(screen.getByRole('button', { name: '텍스트 · 2', pressed: true }));
		expect(screen.queryByRole('button', { name: /선택 삭제/ })).toBeNull();
		expect(screen.queryByRole('checkbox', { name: 'Nemotron 선택' })).toBeNull();
		await fireEvent.click(screen.getByRole('checkbox', { name: '현재 탭에 표시된 모델 전체 선택' }));
		await fireEvent.click(screen.getByRole('button', { name: '선택 삭제 (1)' }));
		await waitFor(() => expect(rowOrder(view.container)).toEqual([]));
		expect(models.map((row) => row.id)).toEqual([70, 20, 71]);
	});

	it('does not delete hidden rows when the provider changes while confirmation is open', async () => {
		models.push(image);
		const confirmation = deferred<boolean>();
		mocks.confirm.mockReturnValueOnce(confirmation.promise);
		render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		await fireEvent.click(screen.getByRole('checkbox', { name: '현재 탭에 표시된 모델 전체 선택' }));
		await fireEvent.click(screen.getByRole('button', { name: '선택 삭제 (3)' }));
		await fireEvent.click(screen.getByRole('tab', { name: 'Other' }));
		confirmation.resolve(true);
		await confirmation.promise;
		await waitFor(() => expect(screen.queryByRole('button', { name: /선택 삭제/ })).toBeNull());
		expect(mocks.delete).not.toHaveBeenCalled();
		expect(models.map((row) => row.id)).toEqual([70, 20, 71, 72]);
	});
	it('restores selected provider and hidden model kinds from local storage', async () => {
		models.push(image);
		const first = render(ModelPage);
		await screen.findByRole('tab', { name: 'NVIDIA NIM', selected: true });
		await fireEvent.click(screen.getByRole('button', { name: '텍스트 · 2', pressed: true }));
		expect(JSON.parse(localStorage.getItem(hiddenKindsStorageKey) ?? '[]')).toEqual(['text']);
		await fireEvent.click(screen.getByRole('tab', { name: 'Other' }));
		expect(localStorage.getItem(providerTabStorageKey)).toBe('2');
		await fireEvent.click(screen.getByRole('tab', { name: 'NVIDIA NIM' }));
		first.unmount();
		render(ModelPage);
		await screen.findByRole('tab', { name: 'NVIDIA NIM', selected: true });
		expect(screen.getByRole('button', { name: '텍스트 · 2', pressed: false })).toBeTruthy();
		expect(screen.getByRole('checkbox', { name: 'Image 선택' })).toBeTruthy();
	});

	it('drops stale selected IDs on reload so a later reappearing row is not selected', async () => {
		render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		await fireEvent.click(screen.getByRole('checkbox', { name: 'Nemotron 선택' }));
		models = models.filter((row) => row.id !== 70);
		await fireEvent.click(within(modelRow(71)).getByRole('button', { name: '비활성화' }));
		await screen.findByRole('button', { name: '활성화' });
		expect(screen.queryByRole('checkbox', { name: 'Nemotron 선택' })).toBeNull();
		expect(screen.queryByRole('button', { name: /선택 삭제/ })).toBeNull();
		models.push({ ...model });
		await fireEvent.click(within(modelRow(71)).getByRole('button', { name: '활성화' }));
		expect((await screen.findByRole('checkbox', { name: 'Nemotron 선택' }) as HTMLInputElement).checked).toBe(false);
	});

	it('drags a whole card before or after another card and retains its non-order configuration after reload', async () => {
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(view.container)).toEqual([71, 70]);
		await dragModel(modelRow(70), modelRow(71), 'before');
		await waitFor(() => expect(rowOrder(view.container)).toEqual([70, 71]));
		await waitFor(() => expect(within(modelRow(70)).getByRole('button', { name: 'Nemotron 순서 바꾸기' }).getAttribute('aria-disabled')).toBe('false'));
		expect(within(modelRow(70)).getByText(/입력 1.25 · 출력 5 USD/)).toBeTruthy();
		expect(within(modelRow(70)).getByText('제목 요약')).toBeTruthy();
		expect(within(modelRow(70)).getByRole('button', { name: '비활성화' })).toBeTruthy();
		await dragModel(modelRow(70), modelRow(71), 'after');
		await waitFor(() => expect(rowOrder(view.container)).toEqual([71, 70]));
		await waitFor(() => expect(within(modelRow(70)).getByRole('button', { name: 'Nemotron 순서 바꾸기' }).getAttribute('aria-disabled')).toBe('false'));
		view.unmount();
		const reloaded = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(reloaded.container)).toEqual([71, 70]);
	});

	it.each(['drag', 'keyboard'])('sends complete provider lists and preserves hidden-kind slots during %s reorder', async (method) => {
		models.push(image);
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(view.container)).toEqual([71, 70, 72]);
		if (method === 'drag') {
			await dragModel(modelRow(70), modelRow(71), 'before');
		} else {
			await fireEvent.click(within(modelRow(70)).getByRole('button', { name: 'Nemotron 위로 이동' }));
		}
		const list = screen.getByRole('list', { name: 'NVIDIA NIM · 텍스트' });
		await waitFor(() => expect(list.getAttribute('aria-busy')).toBe('false'));
		expect(rowOrder(view.container)).toEqual([70, 71, 72]);
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/chat/admin/models/reorder', {
			provider_id: 7, expected_model_ids: [71, 72, 70], model_ids: [70, 72, 71]
		}, 'token', 'project');
		expect(models.find((row) => row.id === 20)?.sort_order).toBe(100);
		expect(models.find((row) => row.id === 72)?.sort_order).toBe(1);
		expect((within(modelRow(72)).getByRole('button', { name: 'Image 위로 이동' }) as HTMLButtonElement).disabled).toBe(true);
		expect((within(modelRow(72)).getByRole('button', { name: 'Image 아래로 이동' }) as HTMLButtonElement).disabled).toBe(true);
	});

	it('uses Lumen display order rather than equal stored ranks as the initial CAS baseline', async () => {
		models = [{ ...model, sort_order: 0, display_order: 3 }, { ...second, sort_order: 0, display_order: 1 },
			{ ...image, sort_order: 0, display_order: 2 }];
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(view.container)).toEqual([71, 70, 72]);
		await fireEvent.click(within(modelRow(70)).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await waitFor(() => expect(rowOrder(view.container)).toEqual([70, 71, 72]));
		expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/api/v1/chat/admin/models/reorder', {
			provider_id: 7, expected_model_ids: [71, 72, 70], model_ids: [70, 72, 71]
		}, 'token', 'project');
	});

	it('restores server order after a conflict, keeps concurrent price changes and permits a keyboard/touch retry', async () => {
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		mocks.post.mockImplementationOnce(async () => {
			models = models.map((row) => row.id === 70 ? { ...row, effective_input_price_per_million: '2', is_active: false, is_title_model: false } : row);
			throw new mocks.ApiError('unsafe upstream details', 409);
		});
		await dragModel(modelRow(70), modelRow(71), 'before');
		await screen.findByRole('alert');
		await screen.findByText(/입력 2 · 출력 5 USD/);
		expect(rowOrder(view.container)).toEqual([71, 70]);
		expect(screen.queryByText('unsafe upstream details')).toBeNull();
		await fireEvent.click(within(modelRow(70)).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await waitFor(() => expect(rowOrder(view.container)).toEqual([70, 71]));
		expect(screen.queryByRole('alert')).toBeNull();
		expect(within(modelRow(70)).getByRole('button', { name: '활성화' })).toBeTruthy();
		expect(within(modelRow(70)).queryByText('제목 요약')).toBeNull();
	});

	it('ignores cross-provider drops, control starts, canceled drags and kind changes mid-drag', async () => {
		models.push(image);
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const control = within(modelRow(70)).getByRole('button', { name: '수정' });
		layout(modelRow(70));
		await pointerEvent(control, 'pointerdown', 70);
		await pointerEvent(window, 'pointermove', 5);
		expect(document.querySelector('.reorder-layer')).toBeNull();
		await pointerEvent(window, 'pointerup', 5);
		await startDrag(modelRow(70));
		expect(document.querySelector('.reorder-layer')).not.toBeNull();
		await fireEvent.keyDown(window, { key: 'Escape' });
		await pointerEvent(window, 'pointerup', 5);
		// Far outside this provider's list.
		await startDrag(modelRow(70));
		await pointerEvent(window, 'pointermove', 900);
		await pointerEvent(window, 'pointerup', 900);
		await new Promise((resolve) => setTimeout(resolve, 0));
		await startDrag(modelRow(70));
		await fireEvent.click(screen.getByRole('tab', { name: 'Other' }));
		await pointerEvent(window, 'pointerup', 5);
		await fireEvent.click(screen.getByRole('tab', { name: 'NVIDIA NIM' }));
		await startDrag(modelRow(70));
		await fireEvent.click(screen.getByRole('button', { name: '텍스트 · 2', pressed: true }));
		await pointerEvent(window, 'pointerup', 5);
		expect(document.querySelector('.reorder-layer')).toBeNull();
		expect(rowOrder(view.container)).toEqual([72]);
		expect(mocks.post).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: '텍스트 · 2', pressed: false }));
		await openModelEditor('가격 수정', modelRow(70));
		expect((within(screen.getByRole('dialog')).getByLabelText('입력') as HTMLInputElement).value).toBe('1.25');
	});

	it('keeps cards and focus available for consecutive moves and persists only the latest queued order', async () => {
		models.push({ ...second, id: 72, display_name: 'Third', sort_order: 5 });
		const pending = deferred<void>();
		mocks.post.mockImplementationOnce(async (_path: string, body: ModelOrderRequest) => {
			await pending.promise;
			persistModelOrder(body);
		});
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const list = screen.getByRole('list', { name: 'NVIDIA NIM · 텍스트' });
		const card = modelRow(70);
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		expect(rowOrder(view.container)).toEqual([71, 70, 72]);
		expect((within(card).getByRole('button', { name: 'Nemotron 위로 이동' }) as HTMLButtonElement).disabled).toBe(false);
		await dragModel(card, modelRow(71), 'before');
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 아래로 이동' }));
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		expect(rowOrder(view.container)).toEqual([70, 71, 72]);
		expect(document.activeElement).toBe(within(card).getByRole('button', { name: 'Nemotron 아래로 이동' }));
		expect(mocks.post).toHaveBeenCalledTimes(1);
		pending.resolve();
		await waitFor(() => expect(list.getAttribute('aria-busy')).toBe('false'));
		expect(list.isConnected).toBe(true);
		expect(modelRow(70)).toBe(card);
		expect(mocks.post).toHaveBeenCalledTimes(2);
		view.unmount();
		const reloaded = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(reloaded.container)).toEqual([70, 71, 72]);
	});

	it('keeps the exposed list during reconciliation and ignores a stale read when another move is queued', async () => {
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const list = screen.getByRole('list', { name: 'NVIDIA NIM · 텍스트' });
		const card = modelRow(70);
		const read = deferred<typeof models>();
		mocks.get.mockImplementationOnce(async (path: string) => {
			expect(path).toBe('/api/v1/chat/admin/models');
			return read.promise;
		});
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		const savedSnapshot = models.map((row) => ({ ...row }));
		expect(list.isConnected).toBe(true);
		expect(rowOrder(view.container)).toEqual([70, 71]);
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 아래로 이동' }));
		expect(rowOrder(view.container)).toEqual([71, 70]);
		read.resolve(savedSnapshot);
		await waitFor(() => expect(list.getAttribute('aria-busy')).toBe('false'));
		expect(rowOrder(view.container)).toEqual([71, 70]);
		expect(modelRow(70)).toBe(card);
		expect(models.filter((row) => row.provider_id === 7).sort((a, b) => a.sort_order - b.sort_order).map((row) => row.id)).toEqual([71, 70]);
	});

	it('keeps each provider order isolated when switching provider tabs', async () => {
		models.push({ ...hidden, id: 21, display_name: 'Other Second', sort_order: 101 });
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		await fireEvent.click(screen.getByRole('tab', { name: 'Other' }));
		await fireEvent.click(within(modelRow(20)).getByRole('button', { name: 'Hidden 아래로 이동' }));
		await waitFor(() => expect(rowOrder(view.container)).toEqual([21, 20]));
		const otherList = screen.getByRole('list', { name: 'Other · 텍스트' });
		await waitFor(() => expect(otherList.getAttribute('aria-busy')).toBe('false'));
		await fireEvent.click(screen.getByRole('tab', { name: 'NVIDIA NIM' }));
		expect(rowOrder(view.container)).toEqual([71, 70]);
		expect(models.filter((row) => row.provider_id === 7).sort((a, b) => a.sort_order - b.sort_order).map((row) => row.id)).toEqual([71, 70]);
	});

	it.each([409, 503])('restores the last confirmed order when a subsequent queued save fails with %i', async (status) => {
		models.push({ ...second, id: 72, display_name: 'Third', sort_order: 5 });
		const pending = deferred<void>();
		mocks.post.mockImplementationOnce(async (_path: string, body: ModelOrderRequest) => {
			await pending.promise;
			persistModelOrder(body);
		}).mockImplementationOnce(async () => {
			models = models.map((row) => row.id === 70 ? { ...row, effective_input_price_per_million: '2' } : row);
			throw new mocks.ApiError('unsafe private failure', status);
		});
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const list = screen.getByRole('list', { name: 'NVIDIA NIM · 텍스트' });
		const card = modelRow(70);
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		expect(rowOrder(view.container)).toEqual([70, 71, 72]);
		pending.resolve();
		await screen.findByRole('alert');
		await waitFor(() => expect(list.getAttribute('aria-busy')).toBe('false'));
		expect(rowOrder(view.container)).toEqual([71, 70, 72]);
		expect(within(card).getByText(/입력 2 · 출력 5 USD/)).toBeTruthy();
		expect(screen.queryByText('unsafe private failure')).toBeNull();
		expect(modelRow(70)).toBe(card);
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await waitFor(() => expect(list.getAttribute('aria-busy')).toBe('false'));
		expect(rowOrder(view.container)).toEqual([70, 71, 72]);
		expect(screen.queryByRole('alert')).toBeNull();
	});

	it('retains a confirmed move and reports a failed background read without rolling back the saved order', async () => {
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const card = modelRow(70);
		mocks.get.mockRejectedValueOnce(new mocks.ApiError('private catalog failure', 503));
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await screen.findByRole('alert');
		expect(rowOrder(view.container)).toEqual([70, 71]);
		expect(screen.queryByText('private catalog failure')).toBeNull();
		view.unmount();
		const reloaded = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		expect(rowOrder(reloaded.container)).toEqual([70, 71]);
	});

	it('applies changed server metadata after saving while retaining the keyed card and its selection', async () => {
		render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		const card = modelRow(70);
		await fireEvent.click(within(card).getByRole('checkbox', { name: 'Nemotron 선택' }));
		mocks.post.mockImplementationOnce(async (_path: string, body: ModelOrderRequest) => {
			persistModelOrder(body);
			models = models.map((row) => row.id === 70 ? { ...row, effective_input_price_per_million: '2', is_active: false } : row);
		});
		await fireEvent.click(within(card).getByRole('button', { name: 'Nemotron 위로 이동' }));
		await within(card).findByText(/입력 2 · 출력 5 USD/);
		expect(modelRow(70)).toBe(card);
		expect(within(card).getByRole('button', { name: '활성화' })).toBeTruthy();
		expect((within(card).getByRole('checkbox', { name: 'Nemotron 선택' }) as HTMLInputElement).checked).toBe(true);
	});

	it('discards a late failure and pending moves after the auth scope changes', async () => {
		const pending = Promise.withResolvers<void>();
		mocks.post.mockReturnValueOnce(pending.promise);
		const view = render(ModelPage);
		await screen.findByRole('checkbox', { name: 'Nemotron 선택' });
		await dragModel(modelRow(70), modelRow(71), 'before');
		await fireEvent.click(within(modelRow(70)).getByRole('button', { name: 'Nemotron 아래로 이동' }));
		expect(rowOrder(view.container)).toEqual([71, 70]);
		models = [{ ...model, id: 90, display_name: 'Fresh A', sort_order: 0 }, { ...model, id: 91, display_name: 'Fresh B', sort_order: 1 }];
		mocks.auth.set({ token: 'fresh-token', projectId: 'fresh-project' });
		await screen.findByRole('checkbox', { name: 'Fresh A 선택' });
		pending.reject(new mocks.ApiError('old-scope-error', 503));
		await waitFor(() => expect(rowOrder(view.container)).toEqual([90, 91]));
		expect(screen.queryByRole('alert')).toBeNull();
		expect((within(modelRow(90)).getByRole('button', { name: 'Fresh A 아래로 이동' }) as HTMLButtonElement).disabled).toBe(false);
	});
});
