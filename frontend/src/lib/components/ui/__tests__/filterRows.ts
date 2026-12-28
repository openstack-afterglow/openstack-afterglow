import { fireEvent, screen, waitFor, within } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/common';

/**
 * Test access to the filters of a table, used the way a person does: open the menu of a column,
 * search its values with a regular expression, and take the matches.
 */
type Scope = HTMLElement;

const SUFFIX = 'COLUMN';

function triggers(root: Scope): { column: string; button: HTMLButtonElement }[] {
	const [before, after = ''] = t('table.filterColumn', { column: SUFFIX }).split(SUFFIX);
	return [...root.querySelectorAll<HTMLButtonElement>('button.column-filter')].flatMap((button) => {
		const name = button.getAttribute('aria-label') ?? '';
		return name.startsWith(before) && name.endsWith(after) ? [{ column: name.slice(before.length, name.length - after.length), button }] : [];
	});
}

async function openMenu(button: HTMLButtonElement): Promise<HTMLElement> {
	if (button.getAttribute('aria-expanded') !== 'true') await fireEvent.click(button);
	return screen.findByRole('dialog', { name: button.getAttribute('aria-label') ?? '' });
}

const closeMenu = (menu: HTMLElement) => fireEvent.click(within(menu).getByRole('button', { name: t('actions.close') }));

/** Names of the columns that filter, in table order. */
export function activeFilters(root: Scope = document.body): string[] {
	return triggers(root).filter(({ button }) => button.querySelector('.filter-count')).map(({ column }) => column);
}

/** Checked values of one column. */
export async function checkedValues(column: string, root: Scope = document.body): Promise<string[]> {
	const found = triggers(root).find((item) => item.column === column);
	if (!found) throw new Error(`No filter for column "${column}": ${triggers(root).map((item) => item.column).join(', ')}`);
	const menu = await openMenu(found.button);
	const values = within(menu).queryAllByRole<HTMLInputElement>('checkbox').filter((box) => box.checked).map((box) => box.getAttribute('aria-label') ?? '');
	await closeMenu(menu);
	return values;
}

export async function clearFilters(root: Scope = document.body): Promise<void> {
	for (const { button } of triggers(root)) {
		if (!button.querySelector('.filter-count')) continue;
		const menu = await openMenu(button);
		await fireEvent.click(within(menu).getByRole('button', { name: t('table.resetFilter') }));
		await closeMenu(menu);
	}
}

/** Open one facet and enter a value query without changing the checked values. */
export async function searchColumn(column: string, pattern: string, root: Scope = document.body): Promise<HTMLElement> {
	const found = triggers(root).find(item => item.column === column);
	if (!found) throw new Error(`No filter for column "${column}"`);
	const menu = await openMenu(found.button);
	const search = within(menu).getByRole('searchbox', { name: t('table.searchValues') });
	await fireEvent.input(search, { target: { value: pattern } });
	return menu;
}

/**
 * Keeps the rows whose value in `column` matches `pattern`; without a column the first one that has
 * a match. Replaces earlier conditions, and an empty pattern removes them. Returns the column.
 */
export async function filterRows(pattern: string, { column, root = document.body }: { column?: string; root?: Scope } = {}): Promise<string> {
	await waitFor(() => { if (!triggers(root).length) throw new Error('No column filters are shown'); });
	await clearFilters(root);
	if (!pattern) return '';
	const candidates = triggers(root).filter((item) => !column || item.column === column);
	for (const { column: name, button } of candidates) {
		const menu = await openMenu(button);
		const search = within(menu).queryByRole('searchbox', { name: t('table.searchValues') });
		if (search) {
			await fireEvent.input(search, { target: { value: pattern } });
			const boxes = within(menu).queryAllByRole<HTMLInputElement>('checkbox');
			if (boxes.length) {
				const all = within(menu).queryByRole('button', { name: t('table.selectMatches', { count: boxes.length.toLocaleString() }) });
				await fireEvent.click(all ?? boxes[0]);
				await closeMenu(menu);
				return name;
			}
		}
		await closeMenu(menu);
	}
	throw new Error(`No value of ${candidates.map((item) => `"${item.column}"`).join(', ')} matches ${pattern}`);
}
