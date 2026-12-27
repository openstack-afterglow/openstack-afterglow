import { fireEvent, render, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import { rememberMockupReturn } from '$lib/mockup/returnPath';
import MockupBanner from './MockupBanner.svelte';

vi.mock('$lib/tutorial/engine', () => ({
	isTourActive: () => false,
	onTourActivityChange: () => () => {},
}));

afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear(); });

it('the exit button returns to the console launch location in a fresh document', async () => {
	const replace = vi.fn();
	const origin = window.location.origin;
	vi.stubGlobal('location', { origin, replace });
	rememberMockupReturn(new URL('/dashboard/account?tab=keys#current', origin), '', origin);
	const { getByRole } = render(MockupBanner, { profile: 'admin' });

	await fireEvent.click(within(getByRole('status')).getByRole('button'));

	expect(replace).toHaveBeenCalledExactlyOnceWith(`${origin}/dashboard/account?tab=keys#current`);
});
