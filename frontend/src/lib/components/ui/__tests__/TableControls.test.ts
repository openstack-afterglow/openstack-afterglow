import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it } from 'vitest';
import { t } from '$lib/i18n/ns/common';
import Fixture from './TableControlsFixture.svelte';

afterEach(cleanup);

describe('TableControls', () => {
	it.each([true, false])('renders nothing for an empty list (compact=%s)', (compact) => {
		render(Fixture, { names: [], compact });
		expect(screen.queryByRole('searchbox')).toBeNull();
		expect(screen.queryByRole('button')).toBeNull();
	});

	it('keeps an active search removable after the rows disappear', async () => {
		const { rerender } = render(Fixture, { names: ['web', 'db'] });
		await fireEvent.input(screen.getByRole('searchbox'), { target: { value: '^web' } });
		expect(screen.getByTestId('rows').textContent).toBe('web');
		await rerender({ names: [] });
		expect(screen.getByRole('searchbox')).toBeTruthy();
	});

	it('searches from the filter sheet in compact mode, without a separate box', async () => {
		render(Fixture, { names: ['web', 'db'], compact: true });
		expect(screen.queryByRole('searchbox')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '필터' }));
		await fireEvent.input(screen.getByRole('searchbox'), { target: { value: '^db' } });
		expect(screen.getByTestId('rows').textContent).toBe('web,db');
		await fireEvent.click(screen.getByRole('button', { name: '조회하기' }));
		expect(screen.getByTestId('rows').textContent).toBe('db');
		expect(screen.queryByRole('searchbox')).toBeNull();
		expect(screen.getByRole('button', { name: /필터.*1/ })).toBeTruthy();
	});

	it('keeps the open filter dialog while its last condition is cleared on an emptied list', async () => {
		const { rerender } = render(Fixture, { names: ['web', 'db'] });
		await fireEvent.input(screen.getByRole('searchbox'), { target: { value: '^web' } });
		const filter = t('table.filterColumn', { column: 'Name' });
		await fireEvent.click(screen.getByRole('button', { name: filter }));
		await fireEvent.click(screen.getByRole('button', { name: t('table.selectNone') }));
		await fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
		await rerender({ names: [] });
		await fireEvent.click(screen.getByRole('button', { name: filter }));
		await fireEvent.click(screen.getByRole('button', { name: t('table.resetFilter') }));
		expect(screen.getByRole('dialog')).toBeTruthy();
	});
});
