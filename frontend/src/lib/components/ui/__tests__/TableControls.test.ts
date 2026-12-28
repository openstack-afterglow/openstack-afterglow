import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, describe, expect, it } from 'vitest';
import { t } from '$lib/i18n/ns/common';
import Fixture from './TableControlsFixture.svelte';

afterEach(cleanup);
const filter = t('table.filterColumn', { column: 'Name' });

describe('TableControls', () => {
	it.each([true, false])('renders nothing for an empty list (compact=%s)', (compact) => {
		render(Fixture, { names: [], compact });
		expect(screen.queryByRole('button')).toBeNull();
	});

	it('has no search box above the list, only inside the filter of a column', async () => {
		render(Fixture, { names: ['web', 'db'] });
		expect(screen.queryByRole('searchbox')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: filter }));
		expect(within(screen.getByRole('dialog')).getByRole('searchbox')).toBeTruthy();
	});

	it('keeps an active filter removable after the rows disappear', async () => {
		const { rerender } = render(Fixture, { names: ['web', 'db'] });
		await fireEvent.click(screen.getByRole('button', { name: filter }));
		await fireEvent.click(screen.getByRole('checkbox', { name: 'web' }));
		expect(screen.getByTestId('rows').textContent).toBe('web');
		await rerender({ names: [] });
		await fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: t('table.resetFilter') }));
		await rerender({ names: ['web', 'db'] });
		expect(screen.getByTestId('rows').textContent).toBe('web,db');
	});

	it('changes the rows from the compact sheet at once', async () => {
		render(Fixture, { names: ['web', 'db'], compact: true });
		await fireEvent.click(screen.getByRole('button', { name: t('table.filters') }));
		await fireEvent.click(screen.getByRole('checkbox', { name: 'db' }));
		expect(screen.getByTestId('rows').textContent).toBe('db');
		await fireEvent.click(screen.getByRole('button', { name: t('table.showRows', { count: '1' }) }));
		expect(screen.queryByRole('dialog')).toBeNull();
		expect(screen.getByRole('button', { name: t('table.filtersActive', { count: '1' }) })).toBeTruthy();
	});
});
