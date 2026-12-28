import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
import { afterEach, describe, expect, it } from 'vitest';
import { createTableView } from '$lib/utils/tableView.svelte';
import { t } from '$lib/i18n/ns/common';

afterEach(cleanup);
const view = createTableView<unknown>({ rows: () => ['vm-one'], columns: () => [{ key: 'name', label: 'Name', value: String }] });

describe('AdminInstanceFilters regex feedback', () => {
	it('preserves the entered expression and clears invalid-syntax feedback when repaired', async () => {
		render(TableColumnControl, { view, columnKey: 'name' });
		const label = t('table.filterColumn', { column: 'Name' });
		await fireEvent.click(screen.getByRole('button', { name: label }));
		const menu = within(await screen.findByRole('dialog', { name: label }));
		const search = menu.getByRole('searchbox');
		await fireEvent.input(search, { target: { value: '[' } });
		expect(search.getAttribute('aria-invalid')).toBe('true');
		expect(menu.getByText(t('table.regexError'))).toBeTruthy();
		await fireEvent.input(search, { target: { value: '^vm-one$' } });
		expect(search.getAttribute('aria-invalid')).not.toBe('true');
		expect(menu.queryByText(t('table.regexError'))).toBeNull();
		await fireEvent.click(menu.getByRole('checkbox', { name: 'vm-one' }));
		expect(view.filters.name).toEqual(['vm-one']);
	});
});
