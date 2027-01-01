import { createRawSnippet } from 'svelte';
import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/common';
import PageHeader from '../PageHeader.svelte';

describe('PageHeader overflow menu', () => {
	it('puts secondary actions behind one labelled menu that closes and returns the focus', async () => {
		const action = vi.fn();
		const overflow = createRawSnippet<[() => void]>((close) => ({
			render: () => '<button type="button">secondary</button>',
			setup: (element) => element.addEventListener('click', () => { close()(); action(); }),
		}));
		render(PageHeader, { breadcrumb: 'NAV', title: 'T', overflow });
		const trigger = screen.getByRole('button', { name: t('actionMenu.more') });
		expect(screen.queryByText('secondary')).toBeNull();
		await fireEvent.click(trigger);
		await vi.waitFor(() => expect(document.activeElement?.textContent).toBe('secondary'));
		await fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
		expect(document.activeElement).toBe(trigger);
		await fireEvent.click(trigger);
		await fireEvent.click(screen.getByText('secondary'));
		expect(action).toHaveBeenCalledOnce();
		expect(screen.queryByText('secondary')).toBeNull();
	});

	it('draws no menu for a page without secondary actions', () => {
		render(PageHeader, { breadcrumb: 'NAV', title: 'T' });
		expect(screen.queryByRole('button')).toBeNull();
	});
});
