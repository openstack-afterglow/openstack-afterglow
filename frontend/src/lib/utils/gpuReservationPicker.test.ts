import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import DateTimePicker from '$lib/components/ui/DateTimePicker.svelte';

describe('five-minute date time picker', () => {
	const minutes = () => within(screen.getAllByRole('group').at(-1)!).getAllByRole('button');

	it('offers the steps only and moves through them with the arrow keys', async () => {
		const onchange = vi.fn();
		render(DateTimePicker, { id: 'p', ariaLabel: 'start', value: '2027-03-14T10:15', minuteStep: 5, onchange });
		expect(minutes().map((button) => button.textContent)).toEqual(['00', '05', '10', '15', '20', '25', '30', '35', '40', '45', '50', '55']);
		await fireEvent.keyDown(minutes()[3], { key: 'ArrowDown' });
		expect(onchange).toHaveBeenLastCalledWith('2027-03-14T10:20');
	});

	it('moves a lower bound off the grid up to the next step', async () => {
		const onchange = vi.fn();
		render(DateTimePicker, { id: 'p', ariaLabel: 'start', value: '2027-03-15T09:00', min: '2027-03-14T23:56', minuteStep: 5, onchange });
		await fireEvent.click(document.querySelector('[data-day="2027-03-14"]')!);
		expect(onchange).toHaveBeenLastCalledWith('2027-03-15T00:00');
	});
});
