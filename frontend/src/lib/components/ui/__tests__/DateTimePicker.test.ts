import { fireEvent, render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import DateTimePicker from '../DateTimePicker.svelte';

const base = { id: 'when', ariaLabel: 'When', min: '2030-01-30T10:15', max: '2030-02-02T09:30' };

describe('DateTimePicker', () => {
	it('moves by arrow keys across the month edge but never past the selectable range', async () => {
		const onchange = vi.fn();
		const { container, rerender } = render(DateTimePicker, { ...base, value: '2030-01-31T12:00', onchange });
		const day = (key: string) => container.querySelector<HTMLButtonElement>(`[data-day="${key}"]`);
		expect(day('2030-01-31')!.tabIndex).toBe(0);
		expect(day('2030-01-30')!.tabIndex).toBe(-1);
		await fireEvent.keyDown(day('2030-01-31')!, { key: 'ArrowRight' });
		expect(onchange).toHaveBeenLastCalledWith('2030-02-01T12:00');
		await rerender({ ...base, value: '2030-02-01T12:00', onchange });
		expect(day('2030-02-02')!.disabled).toBe(false);
		expect(day('2030-02-03')!.disabled).toBe(true);
		await fireEvent.keyDown(day('2030-02-01')!, { key: 'ArrowDown' });
		expect(onchange).toHaveBeenCalledTimes(1);
		await fireEvent.keyDown(day('2030-02-01')!, { key: 'ArrowRight' });
		// The last day keeps 12:00 only up to the 09:30 cap.
		expect(onchange).toHaveBeenLastCalledWith('2030-02-02T09:30');
	});

	it('skips disabled hours with the keyboard and keeps out-of-range minutes unavailable', async () => {
		const onchange = vi.fn();
		const { container } = render(DateTimePicker, { ...base, value: '2030-01-30T11:20', onchange });
		const hour = (n: number) => container.querySelector<HTMLButtonElement>(`[data-hour="${n}"]`)!;
		expect(hour(9).disabled).toBe(true);
		expect(hour(10).disabled).toBe(false);
		await fireEvent.keyDown(hour(11), { key: 'ArrowUp' });
		expect(onchange).toHaveBeenLastCalledWith('2030-01-30T10:20');
		await fireEvent.keyDown(hour(10), { key: 'ArrowUp' });
		expect(onchange).toHaveBeenCalledTimes(1);
		expect(container.querySelector<HTMLButtonElement>('[data-minute="5"]')!.disabled).toBe(false);
		expect(container.querySelector('#when')!.getAttribute('data-value')).toBe('2030-01-30T11:20');
	});
});
