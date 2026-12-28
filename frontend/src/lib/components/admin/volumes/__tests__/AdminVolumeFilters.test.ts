import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
import { afterEach, describe, expect, it } from 'vitest';
import { createTableView } from '$lib/utils/tableView.svelte';
import { t } from '$lib/i18n/ns/common';

afterEach(cleanup);
const view = createTableView<unknown>({ rows: () => ['fast'], columns: () => [{ key: 'name', label: 'Name', value: String }] });

describe('AdminVolumeFilters regex search', () => {
	it('shows invalid syntax without replacing the entered expression', async () => {
		render(TableColumnControl, { view, columnKey: 'name' });
		const label = t('table.filterColumn', { column: 'Name' });
		await fireEvent.click(screen.getByRole('button', { name: label }));
		const menu = within(await screen.findByRole('dialog', { name: label }));
		const search = menu.getByRole('searchbox');
		await fireEvent.input(search, { target: { value: '[' } });
		expect(search.getAttribute('aria-invalid')).toBe('true');
		expect(menu.getByText(t('table.regexError'))).toBeTruthy();
		await fireEvent.input(search, { target: { value: '^fast$' } });
		expect(search.getAttribute('aria-invalid')).not.toBe('true');
		expect(menu.queryByText(t('table.regexError'))).toBeNull();
		await fireEvent.click(menu.getByRole('checkbox', { name: 'fast' }));
		expect(view.filters.name).toEqual(['fast']);
	});
});
