import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { activeFilters, filterRows } from '$lib/components/ui/__tests__/filterRows';
import { afterEach, describe, expect, it } from 'vitest';
import { createTableView } from '$lib/utils/tableView.svelte';
import { t } from '$lib/i18n/ns/common';
import AdminInstanceFilters from '../instances/AdminInstanceFilters.svelte';

afterEach(cleanup);
const view = createTableView<unknown>({ rows: () => ['vm-one'], columns: () => [{ key: 'name', label: 'Name', value: String }] });

describe('AdminInstanceFilters regex feedback', () => {
	it('preserves the entered expression and clears invalid-syntax feedback when repaired', async () => {
		render(AdminInstanceFilters, { view, nameSearch: '', ip: '', cidr: '', cidrs: [], ipError: null, onApply: () => {} });
		await filterRows('[');
		expect(activeFilters()).toHaveLength(1);
		expect(search.getAttribute('aria-invalid')).toBe('true');
		expect(screen.getByText(t('table.regexError'))).toBeTruthy();
		await filterRows('^(vm-one|vm-two)$');
		expect(activeFilters()).toHaveLength(1);
		expect(search.getAttribute('aria-invalid')).not.toBe('true');
		expect(screen.queryByText(t('table.regexError'))).toBeNull();
	});
});
