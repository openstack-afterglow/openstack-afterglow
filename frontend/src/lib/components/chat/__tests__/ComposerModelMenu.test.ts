import { fireEvent, render, screen } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import ComposerModelMenu from '../ComposerModelMenu.svelte';
import type { AvailableModel } from '$lib/api/chatTree';

const model = (id: number, display_name: string) => ({ id, model_name: `m-${id}`, display_name }) as AvailableModel;
const models = [model(1, 'Opus 5.5'), model(2, 'Fable 5.2'), model(3, 'Sonnet 5.5')];

function setup(overrides: Record<string, unknown> = {}) {
	const props = {
		label: 'Opus 5.5', models, selectedId: 1, effort: 'medium', effortOptions: ['auto', 'low', 'medium', 'high'],
		onSelectModel: vi.fn(), onEffort: vi.fn(), onMoreModels: vi.fn(), ...overrides
	};
	return { props, view: render(ComposerModelMenu, props) };
}

beforeEach(() => initLocale('ko'));

describe('ComposerModelMenu', () => {
	it('shows the active model and effort and checks the current model', async () => {
		setup();
		const trigger = screen.getByRole('button', { name: 'Opus 5.5 중간' });
		await fireEvent.click(trigger);
		expect(trigger.getAttribute('aria-expanded')).toBe('true');
		expect(screen.getByRole('menuitemradio', { name: /Opus 5.5/ }).getAttribute('aria-checked')).toBe('true');
		expect(screen.getByRole('menuitemradio', { name: /Fable 5.2/ }).getAttribute('aria-checked')).toBe('false');
	});

	it('selects a model by click or number key and closes', async () => {
		const { props } = setup();
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5 중간' }));
		await fireEvent.click(screen.getByRole('menuitemradio', { name: /Fable 5.2/ }));
		expect(props.onSelectModel).toHaveBeenCalledWith(models[1]);
		expect(screen.queryByRole('menu')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5 중간' }));
		await fireEvent.keyDown(screen.getByRole('menu'), { key: '3' });
		expect(props.onSelectModel).toHaveBeenLastCalledWith(models[2]);
	});

	it('changes effort in the submenu and returns with Escape before closing', async () => {
		const { props } = setup();
		const trigger = screen.getByRole('button', { name: 'Opus 5.5 중간' });
		await fireEvent.click(trigger);
		await fireEvent.click(screen.getByRole('menuitem', { name: /추론 강도/ }));
		expect(screen.getByRole('menuitemradio', { name: '중간' }).getAttribute('aria-checked')).toBe('true');
		await fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
		expect(screen.getByRole('menuitem', { name: '더 많은 모델' })).toBeTruthy();
		await fireEvent.click(screen.getByRole('menuitem', { name: /추론 강도/ }));
		await fireEvent.click(screen.getByRole('menuitemradio', { name: '높음' }));
		expect(props.onEffort).toHaveBeenCalledWith('high');
		expect(document.activeElement).toBe(trigger);
	});

	it('opens the full picker from 더 많은 모델', async () => {
		const { props } = setup();
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5 중간' }));
		await fireEvent.click(screen.getByRole('menuitem', { name: '더 많은 모델' }));
		expect(props.onMoreModels).toHaveBeenCalled();
		expect(screen.queryByRole('menu')).toBeNull();
	});

	it('keeps effort editable but blocks model changes while an agent locks the model', async () => {
		setup({ modelLocked: true });
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5 중간' }));
		expect((screen.getByRole('menuitemradio', { name: /Fable 5.2/ }) as HTMLButtonElement).disabled).toBe(true);
		expect((screen.getByRole('menuitem', { name: '더 많은 모델' }) as HTMLButtonElement).disabled).toBe(true);
		expect((screen.getByRole('menuitem', { name: /추론 강도/ }) as HTMLButtonElement).disabled).toBe(false);
	});

	it('hides effort when the model has no effort options', async () => {
		setup({ effortOptions: [] });
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5' }));
		expect(screen.queryByRole('menuitem', { name: /추론 강도/ })).toBeNull();
	});

	it('lists tiers with their primary model, checks the active tier and selects a tier without a model pick', async () => {
		const tiers = [{ tier: 'default' as const, primary: models[0] }, { tier: 'smol' as const, primary: models[2] }];
		const onSelectTier = vi.fn();
		const { props } = setup({ tiers, selectedTier: 'default', onSelectTier });
		await fireEvent.click(screen.getByRole('button', { name: 'Opus 5.5 중간' }));
		expect(screen.getByRole('menuitemradio', { name: /기본/ }).getAttribute('aria-checked')).toBe('true');
		const small = screen.getByRole('menuitemradio', { name: /소형/ });
		expect(small.getAttribute('aria-checked')).toBe('false');
		expect(small.textContent).toContain('Sonnet 5.5');
		// A tier choice is the selection, so the same model listed below is not checked as a plain pick.
		expect(screen.getAllByRole('menuitemradio', { name: /Opus 5.5/ }).filter((item) => item.getAttribute('aria-checked') === 'true')).toHaveLength(1);
		await fireEvent.click(small);
		expect(onSelectTier).toHaveBeenCalledWith('smol');
		expect(props.onSelectModel).not.toHaveBeenCalled();
	});
});
