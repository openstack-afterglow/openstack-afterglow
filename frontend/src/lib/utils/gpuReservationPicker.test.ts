import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import DateTimePicker from '$lib/components/ui/DateTimePicker.svelte';

describe('quarter-hour date time picker', () => {
	const minutes = () => within(screen.getAllByRole('group').at(-1)!).getAllByRole('button');

	it('offers quarters only and moves through them with the arrow keys', async () => {
		const onchange = vi.fn();
		render(DateTimePicker, { id: 'p', ariaLabel: 'start', value: '2027-03-14T10:15', minuteStep: 15, onchange });
		expect(minutes().map((button) => button.textContent)).toEqual(['00', '15', '30', '45']);
		await fireEvent.keyDown(minutes()[1], { key: 'ArrowDown' });
		expect(onchange).toHaveBeenLastCalledWith('2027-03-14T10:30');
	});

	it('moves a lower bound off the grid up to the next quarter', async () => {
		const onchange = vi.fn();
		render(DateTimePicker, { id: 'p', ariaLabel: 'start', value: '2027-03-15T09:00', min: '2027-03-14T23:50', minuteStep: 15, onchange });
		await fireEvent.click(document.querySelector('[data-day="2027-03-14"]')!);
		expect(onchange).toHaveBeenLastCalledWith('2027-03-15T00:00');
	});
});
