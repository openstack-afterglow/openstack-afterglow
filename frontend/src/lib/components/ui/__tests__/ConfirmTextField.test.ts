import { cleanup, createEvent, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/common';
import ConfirmTextField from '../ConfirmTextField.svelte';

const name = `lab-${'long'.repeat(40)}`;
const writeText = vi.fn();
const input = () => screen.getByRole('textbox') as HTMLInputElement;
const copyButton = () => screen.getByRole('button', { name: t('confirmText.copyLabel') });
const show = (expected = name, value = '') => render(ConfirmTextField, { id: 'field', expected, value });

/** A real paste: the browser inserts the text unless the handler has taken over. */
async function paste(text: string): Promise<void> {
	const element = input();
	const event = createEvent.paste(element);
	Object.defineProperty(event, 'clipboardData', { value: { getData: () => text } });
	await fireEvent(element, event);
	if (event.defaultPrevented) return;
	const [start, end] = [element.selectionStart ?? 0, element.selectionEnd ?? element.value.length];
	await fireEvent.input(element, { target: { value: element.value.slice(0, start) + text.replace(/[\r\n]/g, '') + element.value.slice(end) } });
}

beforeEach(() => {
	writeText.mockReset().mockResolvedValue(undefined);
	vi.stubGlobal('isSecureContext', true);
	Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
});
afterEach(() => {
	cleanup();
	vi.useRealTimers();
	vi.unstubAllGlobals();
	Reflect.deleteProperty(navigator, 'clipboard');
	Reflect.deleteProperty(document, 'execCommand');
});

it('shows the exact text as code that describes the input', () => {
	show('two  spaces');
	const code = document.querySelector('code')!;
	expect(code.textContent).toBe('two  spaces');
	expect(input().getAttribute('aria-describedby')?.split(' ')).toContain(code.id);
	expect(screen.getByLabelText(new RegExp(t('confirmText.label')))).toBe(input());
});

it('copies the text, says so, and offers to copy again later', async () => {
	vi.useFakeTimers();
	show();
	await fireEvent.click(copyButton());
	await vi.advanceTimersByTimeAsync(0);
	expect(writeText).toHaveBeenCalledExactlyOnceWith(name);
	expect(screen.getByRole('status').textContent).toContain(t('confirmText.copied'));
	expect(screen.getByRole('button', { name: t('confirmText.copied') })).toBeTruthy();
	await vi.advanceTimersByTimeAsync(4000);
	expect(screen.getByRole('status').textContent?.trim()).toBe('');
	expect(copyButton()).toBeTruthy();
});

it('copies through a selection when there is no clipboard API, and returns the focus', async () => {
	vi.stubGlobal('isSecureContext', false);
	let copied = '';
	Object.defineProperty(document, 'execCommand', { configurable: true, value: () => {
		copied = (document.activeElement as HTMLTextAreaElement).value;
		return true;
	} });
	show();
	copyButton().focus();
	const button = document.activeElement;
	await fireEvent.click(copyButton());
	await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('confirmText.copied')));
	expect(copied).toBe(name);
	expect(document.querySelector('textarea')).toBeNull();
	expect(document.activeElement).toBe(button);
	expect(writeText).not.toHaveBeenCalled();
});

it('selects the text and explains it when nothing can copy', async () => {
	writeText.mockRejectedValue(new DOMException('denied', 'NotAllowedError'));
	show();
	await fireEvent.click(copyButton());
	await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('confirmText.copyFailed')));
	expect(window.getSelection()?.toString()).toBe(name);
});

it('drops the feedback when another text has to be typed', async () => {
	const view = show('first');
	await fireEvent.click(copyButton());
	await waitFor(() => expect(screen.getByRole('status').textContent).toContain(t('confirmText.copied')));
	await view.rerender({ expected: 'second' });
	expect(screen.getByRole('status').textContent?.trim()).toBe('');
});

it.each([
	['lab-gpu', 'lab-gpu', 'lab-gpu'],
	['lab-gpu', '  lab-gpu\t\r\n', 'lab-gpu'],
	// Whitespace that belongs to the text stays; nothing is repaired when it is missing.
	[' lab gpu ', '\n lab gpu  ', ' lab gpu '],
	[' lab gpu ', 'lab gpu', 'lab gpu'],
	// Any other text is inserted as it is.
	['lab-gpu', ' Lab-gpu ', ' Lab-gpu '],
	['lab-gpu', 'lab -gpu', 'lab -gpu'],
])('expects %j, pastes %j and gets %j', async (expected, pasted, result) => {
	show(expected);
	await paste(pasted);
	expect(input().value).toBe(result);
});

it('completes a text that was partly typed, and leaves typed spaces alone', async () => {
	show('lab-gpu', 'lab-');
	input().setSelectionRange(4, 4);
	await paste('gpu ');
	expect(input().value).toBe('lab-gpu');
	await fireEvent.input(input(), { target: { value: 'lab-gpu ' } });
	expect(input().value).toBe('lab-gpu ');
});
