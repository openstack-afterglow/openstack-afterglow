import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/common';

const viewport = vi.hoisted(() => {
	const state = { mobile: true };
	// Card mode below 1024px; only the 767.98px mobile query follows state.mobile.
	const matches = (media: string) => media.includes('max-width: 767.98px') && state.mobile;
	const queries = new Map<string, MediaQueryList>();
	vi.stubGlobal('matchMedia', (media: string) => {
		let query = queries.get(media);
		if (!query) {
			const events = new EventTarget();
			query = {
				media,
				get matches() { return matches(media); },
				onchange: null,
				addEventListener: events.addEventListener.bind(events),
				removeEventListener: events.removeEventListener.bind(events),
				dispatchEvent: events.dispatchEvent.bind(events),
				addListener: () => undefined,
				removeListener: () => undefined,
			} as MediaQueryList;
			queries.set(media, query);
		}
		return query;
	});
	return {
		async set(mobile: boolean) {
			state.mobile = mobile;
			for (const query of queries.values()) query.dispatchEvent(new Event('change'));
		},
		reset() { state.mobile = true; },
	};
});

import TableViewFixture from './TableViewFixture.svelte';

const visible = () => screen.getByTestId('visible-rows').textContent;
const compact = async () => fireEvent.click(screen.getByRole('button', { name: 'Switch layout' }));
const trigger = () => screen.getByRole('button', { name: new RegExp(`^${t('table.filters')}(?: \\(|$)`) });
const sheet = () => screen.getByRole('dialog', { name: t('table.filtersTitle') });
const section = (column: string) => within(sheet()).getByRole('button', { name: new RegExp(`^${t('table.filterColumn', { column })}`) });
const openSection = async (column: string) => fireEvent.click(section(column));

beforeEach(() => viewport.reset());

describe('mobile card-mode table filter sheet', () => {
	it('replaces per-column controls with one trigger and changes the rows with every choice', async () => {
		const onSortChange = vi.fn();
		render(TableViewFixture, { onSortChange });
		await compact();
		expect(screen.queryByRole('button', { name: t('table.filterColumn', { column: 'Status' }) })).toBeNull();
		await fireEvent.click(trigger());
		const dialog = sheet();
		await fireEvent.change(within(dialog).getByRole('combobox', { name: t('table.sortBy') }), { target: { value: 'name' } });
		expect(visible()).toBe('host0,host1,host2,host10');
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.descending') }));
		expect(visible()).toBe('host10,host2,host1,host0');
		await openSection('Status');
		expect(within(dialog).getAllByRole<HTMLInputElement>('checkbox').some((box) => box.checked)).toBe(false);
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'active' }));
		expect(visible()).toBe('host10');
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'paused' }));
		expect(visible()).toBe('host10,host2');
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.showRows', { count: '2' }) }));
		expect(screen.queryByRole('dialog', { name: t('table.filtersTitle') })).toBeNull();
		expect(trigger().getAttribute('aria-label')).toBe(t('table.filtersActive', { count: '1' }));

		// A filtered column is open again with its values, and one button removes every condition.
		await fireEvent.click(trigger());
		expect((within(sheet()).getByRole('checkbox', { name: 'paused' }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.click(within(sheet()).getByRole('button', { name: t('table.resetView') }));
		expect(visible()).toBe('host10,host2,host1,host0');
		expect(onSortChange).toHaveBeenLastCalledWith(null);
		expect(trigger().getAttribute('aria-label')).toBe(t('table.filters'));
	});

	it('opens one column at a time', async () => {
		render(TableViewFixture);
		await compact();
		await fireEvent.click(trigger());
		await openSection('Name');
		await openSection('Status');
		expect(section('Name').getAttribute('aria-expanded')).toBe('false');
		expect(section('Status').getAttribute('aria-expanded')).toBe('true');
		expect(within(sheet()).getAllByRole('searchbox')).toHaveLength(1);
	});

	it('applies native single, free and range values through their own callbacks', async () => {
		const onNativeChange = vi.fn();
		const onRangeChange = vi.fn();
		render(TableViewFixture, { native: true, onNativeChange, onRangeChange });
		await compact();
		await fireEvent.click(trigger());
		const dialog = sheet();
		await openSection('Status');
		expect(within(dialog).getByText(t('table.nativeFilterScope'))).toBeTruthy();
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Paused' }));
		await fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Active' }));
		await openSection('Name');
		await fireEvent.input(within(dialog).getByRole('textbox', { name: t('table.filterValue') }), { target: { value: 'provider-id' } });
		expect(onNativeChange).not.toHaveBeenCalled();
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.apply') }));
		expect(onNativeChange).not.toHaveBeenCalled();
		await openSection('Size');
		await fireEvent.input(within(dialog).getByRole('textbox', { name: t('table.minimum') }), { target: { value: '10' } });
		expect(onRangeChange).not.toHaveBeenCalled();
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.apply') }));
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.apply') }));
		expect(onRangeChange.mock.calls).toEqual([['10', '']]);
		await fireEvent.click(within(dialog).getByRole('button', { name: t('table.applyQuery') }));
		expect(onNativeChange.mock.calls).toEqual([['status', ['active']], ['name', ['provider-id']]]);
		expect(trigger().getAttribute('aria-label')).toBe(t('table.filtersActive', { count: '3' }));
	});

	it('closes on Escape with the choices kept and leaves tablet cards on per-column controls', async () => {
		// Card mode is a narrow layout: the sheet is modal there instead of pushing the page.
		Object.defineProperty(window, 'innerWidth', { configurable: true, value: 900 });
		render(TableViewFixture);
		await compact();
		await fireEvent.click(trigger());
		await openSection('Status');
		await fireEvent.click(within(sheet()).getByRole('checkbox', { name: 'paused' }));
		await fireEvent.keyDown(document, { key: 'Escape' });
		await waitFor(() => expect(screen.queryByRole('dialog', { name: t('table.filtersTitle') })).toBeNull());
		expect(visible()).toBe('host2');

		await viewport.set(false);
		await waitFor(() => expect(screen.getByRole('button', { name: t('table.filterColumn', { column: 'Status' }) })).toBeTruthy());
		expect(screen.queryByRole('button', { name: new RegExp(`^${t('table.filters')}`) })).toBeNull();
	});
});
