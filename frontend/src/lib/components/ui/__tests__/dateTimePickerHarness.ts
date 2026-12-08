import { fireEvent } from '@testing-library/svelte';

/** Drive a rendered DateTimePicker like a user: page months, then click day, hour and minute. */
export async function pickDateTime(id: string, local: string) {
	const root = document.getElementById(id);
	if (!root) throw new Error(`No date-time picker #${id}`);
	const [day, time] = local.split('T');
	const [hour, minute] = time.split(':').map(Number);
	for (let guard = 0; !root.querySelector(`[data-day="${day}"]`); guard++) {
		const shown = root.querySelector<HTMLElement>('[data-day]')?.dataset.day ?? '';
		const nav = root.querySelectorAll<HTMLButtonElement>('.picker-nav')[day < shown ? 0 : 1];
		if (guard > 24 || nav.disabled) throw new Error(`${day} is outside the selectable months of #${id}`);
		await fireEvent.click(nav);
	}
	const target = root.querySelector<HTMLButtonElement>(`[data-day="${day}"]`)!;
	if (target.disabled) throw new Error(`${day} is not selectable in #${id}`);
	await fireEvent.click(target);
	await fireEvent.click(root.querySelector(`[data-hour="${hour}"]`)!);
	await fireEvent.click(root.querySelector(`[data-minute="${minute}"]`)!);
}

export const pickedDateTime = (id: string) => document.getElementById(id)?.dataset.value;

/** The expiry-action segmented switch: first block archives, second deletes. */
export function expiryActionButtons(prefix: string) {
	const [shelve, deleting] = document.getElementById(`${prefix}-action`)!.querySelectorAll('button');
	return { shelve, delete: deleting };
}

export async function chooseExpiryAction(prefix: string, action: 'shelve' | 'delete') {
	await fireEvent.click(expiryActionButtons(prefix)[action]);
}

export function chosenExpiryAction(prefix: string) {
	const buttons = expiryActionButtons(prefix);
	return buttons.delete.getAttribute('aria-pressed') === 'true' ? 'delete'
		: buttons.shelve.getAttribute('aria-pressed') === 'true' ? 'shelve' : null;
}
