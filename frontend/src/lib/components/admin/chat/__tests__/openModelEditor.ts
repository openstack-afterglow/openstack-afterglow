import { fireEvent, screen, waitFor, within } from '@testing-library/svelte';
import { t } from '$lib/i18n/ns/admin-chat';

/** Opens one editing function the way an administrator does: card, "Edit", then the entry of that name. */
export async function openModelEditor(action: string, card: HTMLElement | number = 0): Promise<void> {
	const name = t('configuration.editModel');
	const edit = typeof card === 'number'
		? (await screen.findAllByRole('button', { name }))[card]
		: within(card).getByRole('button', { name });
	await fireEvent.click(edit);
	const entry = await screen.findByRole('button', { name: action });
	const list = entry.closest('ul')!;
	await fireEvent.click(entry);
	// The list closes before the editor opens.
	await waitFor(() => { if (list.isConnected) throw new Error('the edit list is still open'); });
	await new Promise((resolve) => setTimeout(resolve));
}
