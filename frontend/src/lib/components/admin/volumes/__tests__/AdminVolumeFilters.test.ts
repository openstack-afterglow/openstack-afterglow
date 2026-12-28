import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { activeFilters, filterRows } from '$lib/components/ui/__tests__/filterRows';
import { afterEach, describe, expect, it } from 'vitest';
import { createTableView } from '$lib/utils/tableView.svelte';
import { t } from '$lib/i18n/ns/common';
import AdminVolumeFilters from '../AdminVolumeFilters.svelte';

afterEach(cleanup);
const view = createTableView<unknown>({ rows: () => ['fast'], columns: () => [{ key: 'name', label: 'Name', value: String }] });

describe('AdminVolumeFilters regex search', () => {
	it('shows invalid syntax without replacing the entered expression', async () => {
		render(AdminVolumeFilters, { view, nameSearch: '' });
		await filterRows('[');
		expect(activeFilters()).toHaveLength(1);
		expect(search.getAttribute('aria-invalid')).toBe('true');
		expect(screen.getByText(t('table.regexError'))).toBeTruthy();
		await filterRows('^(fast|archive)$');
		expect(activeFilters()).toHaveLength(1);
		expect(search.getAttribute('aria-invalid')).not.toBe('true');
		expect(screen.queryByText(t('table.regexError'))).toBeNull();
	});
});
