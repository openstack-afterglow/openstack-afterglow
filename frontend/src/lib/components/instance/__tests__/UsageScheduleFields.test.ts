import { fireEvent, render } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import UsageScheduleFields from '../UsageScheduleFields.svelte';
import { t } from '$lib/i18n/ns/usage-schedule';
import type { UsageScheduleDraft } from '$lib/types/instanceUsage';
import { defaultUsageDraft } from '$lib/utils/instanceUsage';
import { chooseExpiryAction, chosenExpiryAction, pickedDateTime } from '$lib/components/ui/__tests__/dateTimePickerHarness';

// Vitest pins TZ=Asia/Seoul: 2030-03-10T00:00Z is 09:00 local, so the earliest pick is 09:01.
const NOW = '2030-03-10T00:00:00Z';
const CURRENT = '2030-03-20T03:00:00Z';
const editing = (): UsageScheduleDraft => ({ expiresLocal: '2030-03-20T12:00', defaultExpiresAt: CURRENT, expiryAction: 'shelve', deleteVolumes: false, reason: '' });
const day = (container: HTMLElement, key: string) => container.querySelector<HTMLButtonElement>(`[data-day="${key}"]`);

beforeEach(() => {
	vi.useFakeTimers({ toFake: ['Date'] });
	vi.setSystemTime(new Date(NOW));
});
afterEach(() => vi.useRealTimers());

describe('usage schedule fields', () => {
	it.each([undefined, true])('flattens notices only when its owner opts in (flat=%s)', (flat) => {
		const value = { ...defaultUsageDraft(), expiryAction: 'delete' as const, expiresLocal: '' };
		const { container } = render(UsageScheduleFields, { value, onchange: vi.fn(), flat });
		const alerts = container.querySelectorAll('.alert');
		expect(alerts.length).toBe(1);
		for (const alert of alerts) expect(alert.classList.contains('alert-flat')).toBe(flat === true);
	});

	it('offers future minutes without a cap and explains the one-month approval threshold', async () => {
		const { container } = render(UsageScheduleFields, { value: editing(), onchange: vi.fn(), currentExpiry: CURRENT, idPrefix: 'range' });
		expect(day(container, '2030-03-09')!.disabled).toBe(true);
		expect(day(container, '2030-03-10')!.disabled).toBe(false);
		expect(container.querySelector<HTMLButtonElement>('[aria-label="이전 달"]')!.disabled).toBe(true);
		await fireEvent.click(container.querySelector('[aria-label="다음 달"]')!);
		expect(day(container, '2030-04-20')!.disabled).toBe(false);
		expect(day(container, '2030-04-21')!.disabled).toBe(false);
		expect(container.querySelector<HTMLButtonElement>('[aria-label="다음 달"]')!.disabled).toBe(false);
		const range = container.querySelector('#range-expires-range')!.textContent!;
		expect(range).toMatch(/2030\. 4\. 20\..*12:00/);
		expect(range).toContain(t('approvalSystem'));
	});

	it('lets a new schedule pick past its one-month default and then asks for a reason', async () => {
		const onchange = vi.fn();
		const props = { onchange, idPrefix: 'create' };
		const { container, rerender } = render(UsageScheduleFields, { value: defaultUsageDraft(), ...props });
		const range = container.querySelector('#create-expires-range')!.textContent!;
		expect(range).toMatch(/2030\. 3\. 10\..*9:01/);
		expect(range).toMatch(/2030\. 4\. 10\..*9:00/);
		// The picker opens on the default's month (April); May is past the one-month default.
		await fireEvent.click(container.querySelector('[aria-label="다음 달"]')!);
		expect(day(container, '2030-05-20')!.disabled).toBe(false);
		await fireEvent.click(day(container, '2030-05-20')!);
		await rerender({ value: onchange.mock.lastCall![0], ...props });
		expect(container.querySelector('input[type="text"]')).not.toBeNull();
		expect(container.textContent).toContain(t('approvalNotice'));
		expect(container.textContent).toContain(t('reasonRequired'));
	});

	it('allows a new future date on an old expired schedule', () => {
		const old = '2030-01-20T03:00:00Z';
		const { container } = render(UsageScheduleFields, { value: { ...editing(), expiresLocal: '2030-03-20T12:00', defaultExpiresAt: old }, onchange: vi.fn(), currentExpiry: old });
		expect(day(container, '2030-03-20')!.disabled).toBe(false);
		expect(container.textContent).toContain(t('approvalNotice'));
	});

	it.each([undefined, CURRENT])('explains direct admin scheduling and still requires a reason (current expiry %s)', (currentExpiry) => {
		const value = { ...defaultUsageDraft(), expiresLocal: '2030-05-21T12:00' };
		const { container } = render(UsageScheduleFields, { value, onchange: vi.fn(), currentExpiry, admin: true });
		expect(container.querySelector('#usage-schedule-expires-range')?.textContent).toContain('한 달 제한 없이');
		expect(container.textContent).not.toContain(t('approvalNotice'));
		expect(container.textContent).not.toContain(t('extensionLimitHelp'));
		expect(container.textContent).toContain(t('reasonRequired'));
	});

	it.each([['2030-04-20T12:00', false], ['2030-04-20T12:01', true]] as const)('matches the precise threshold at %s', (expiresLocal, approval) => {
		const { queryByText } = render(UsageScheduleFields, { value: { ...editing(), expiresLocal }, onchange: vi.fn(), currentExpiry: CURRENT });
		expect(!!queryByText(t('approvalNotice'))).toBe(approval);
	});

	it('clamps a picked day into the window and publishes immutable local minutes', async () => {
		const draft = editing();
		const onchange = vi.fn();
		const { container, rerender } = render(UsageScheduleFields, { value: draft, onchange, currentExpiry: CURRENT });
		await fireEvent.click(day(container, '2030-03-10')!);
		// 12:00 on the first day is still selectable; an earlier hour on that day is not.
		expect(onchange.mock.lastCall![0].expiresLocal).toBe('2030-03-10T12:00');
		await rerender({ value: { ...draft, expiresLocal: '2030-03-10T12:00' }, onchange, currentExpiry: CURRENT });
		expect(container.querySelector<HTMLButtonElement>('[data-hour="8"]')!.disabled).toBe(true);
		expect(container.querySelector<HTMLButtonElement>('[data-hour="9"]')!.disabled).toBe(false);
		await fireEvent.click(container.querySelector('[data-hour="9"]')!);
		expect(onchange.mock.lastCall![0].expiresLocal).toBe('2030-03-10T09:01');
		expect(draft.expiresLocal).toBe('2030-03-20T12:00');
	});

	it('switches the expiry action with blocks and requires separate volume consent for delete', async () => {
		const onchange = vi.fn();
		const { container, rerender } = render(UsageScheduleFields, { value: defaultUsageDraft(), onchange, idPrefix: 'act' });
		expect(chosenExpiryAction('act')).toBe('shelve');
		expect(container.querySelector('input[type="checkbox"]')).toBeNull();
		await chooseExpiryAction('act', 'delete');
		const deleting = onchange.mock.lastCall![0];
		expect(deleting).toMatchObject({ expiryAction: 'delete', deleteVolumes: false });
		await rerender({ value: deleting, onchange, idPrefix: 'act' });
		const checkbox = container.querySelector<HTMLInputElement>('input[type="checkbox"]')!;
		expect(checkbox.checked).toBe(false);
		await fireEvent.click(checkbox);
		expect(onchange.mock.lastCall![0].deleteVolumes).toBe(true);
		await rerender({ value: { ...deleting, deleteVolumes: true }, onchange, idPrefix: 'act' });
		await chooseExpiryAction('act', 'shelve');
		expect(onchange.mock.lastCall![0]).toMatchObject({ expiryAction: 'shelve', deleteVolumes: false });
	});

	it('reveals the delete warning on hover and pins it on click until Escape', async () => {
		const { container, getByRole, queryByRole } = render(UsageScheduleFields, { value: { ...defaultUsageDraft(), expiryAction: 'delete' }, onchange: vi.fn() });
		const trigger = getByRole('button', { name: t('deleteWarning') });
		expect(queryByRole('tooltip')).toBeNull();
		await fireEvent.pointerEnter(trigger.parentElement!);
		expect(getByRole('tooltip').textContent).toContain(t('destructive'));
		await fireEvent.pointerLeave(trigger.parentElement!);
		expect(queryByRole('tooltip')).toBeNull();
		await fireEvent.click(trigger);
		await fireEvent.pointerLeave(trigger.parentElement!);
		expect(getByRole('tooltip').textContent).toContain(t('storageScope'));
		expect(trigger.getAttribute('aria-expanded')).toBe('true');
		await fireEvent.keyDown(trigger, { key: 'Escape' });
		expect(queryByRole('tooltip')).toBeNull();
		expect(container.querySelector('.alert')).toBeNull();
	});

	it('labels the picker group and disables every editing control for read-only or pending state', () => {
		const { container } = render(UsageScheduleFields, { value: defaultUsageDraft(), onchange: vi.fn(), disabled: true, idPrefix: 'readonly' });
		const picker = container.querySelector<HTMLElement>('#readonly-expires')!;
		expect(picker.getAttribute('role')).toBe('group');
		expect(picker.getAttribute('aria-label')).toBe(t('expires'));
		expect(container.querySelector('label[for="readonly-expires"]')).not.toBeNull();
		expect(picker.getAttribute('aria-describedby')).toBe('readonly-expires-message readonly-expires-range');
		for (const control of container.querySelectorAll<HTMLInputElement | HTMLButtonElement>('input, button')) expect(control.disabled).toBe(true);
	});

	it('asks for a reason only after extending past the current expiry or with an existing reason', async () => {
		const onchange = vi.fn();
		const props = { onchange, currentExpiry: CURRENT, idPrefix: 'extend' };
		const { container, rerender } = render(UsageScheduleFields, { value: editing(), ...props });
		expect(container.querySelector('input[type="text"]')).toBeNull();
		await fireEvent.click(container.querySelector('[aria-label="다음 달"]')!);
		for (const [selector, expected] of [['[data-day="2030-04-02"]', '2030-04-02T12:00'], ['[data-hour="15"]', '2030-04-02T15:00'], ['[data-minute="45"]', '2030-04-02T15:45']]) {
			await fireEvent.click(container.querySelector(selector)!);
			expect(onchange.mock.lastCall![0].expiresLocal).toBe(expected);
			await rerender({ value: onchange.mock.lastCall![0], ...props });
		}
		expect(pickedDateTime('extend-expires')).toBe('2030-04-02T15:45');
		const longReason = '가'.repeat(100);
		await fireEvent.input(container.querySelector('input[type="text"]')!, { target: { value: longReason } });
		expect(onchange.mock.lastCall![0].reason).toBe(longReason);
		await rerender({ value: { ...editing(), reason: 'kept' }, onchange, currentExpiry: CURRENT, idPrefix: 'extend' });
		expect(container.querySelector('input[type="text"]')).not.toBeNull();
		await rerender({ value: editing(), onchange, currentExpiry: CURRENT, idPrefix: 'extend' });
		expect(container.querySelector('input[type="text"]')).toBeNull();
	});
});
