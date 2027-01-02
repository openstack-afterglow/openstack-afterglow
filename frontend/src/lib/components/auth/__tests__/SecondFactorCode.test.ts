import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { secondFactorQr } from '../secondFactorQr';
import SecondFactorCode from '../SecondFactorCode.svelte';

describe('second-factor input', () => {
	it('validates six digits, focuses the input, and clears it when switching to recovery mode', async () => {
		initLocale('en');
		const onverify = vi.fn();
		render(SecondFactorCode, { onverify });
		const input = screen.getByRole<HTMLInputElement>('textbox', { name: /Authenticator code/ });
		expect(document.activeElement).toBe(input);
		expect(input.getAttribute('autocomplete')).toBe('one-time-code');
		expect(input.inputMode).toBe('numeric');
		await fireEvent.input(input, { target: { value: '12xy' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify code' }));
		expect(screen.getByText('Enter six digits.')).toBeTruthy();
		expect(onverify).not.toHaveBeenCalled();
		await fireEvent.click(screen.getByRole('button', { name: 'Use a recovery code' }));
		expect(input.value).toBe('');
		expect(input.inputMode).toBe('text');
		await fireEvent.input(input, { target: { value: 'demo-recovery' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify code' }));
		expect(onverify).toHaveBeenCalledWith('demo-recovery');
		expect(input.value).toBe('');
	});

	it('renders a local QR matrix with a four-module border for a roughly 200-byte URI', () => {
		const uri = `otpauth://totp/Afterglow:fixture%40example.test?secret=${'A'.repeat(32)}&issuer=Afterglow&algorithm=SHA1&digits=6&period=30&note=${'a'.repeat(60)}`;
		const { size, path } = secondFactorQr(uri);
		const points = [...path.matchAll(/M(\d+),(\d+)h1v1h-1z/g)].map(([, x, y]) => [Number(x), Number(y)]);
		expect(points.length).toBeGreaterThan(500);
		expect(points.every(pair => pair.every(value => value >= 4 && value < size - 4))).toBe(true);
		expect(path).not.toContain(uri);
	});
});
