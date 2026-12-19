import { render } from '@testing-library/svelte';
import { expect, it } from 'vitest';
import SourceMonogram from '../SourceMonogram.svelte';

it('renders a decorative monogram with a token tone and never requests a favicon image', () => {
	const { container } = render(SourceMonogram, { kind: 'web', monogram: 'O', tone: 9 });
	const mark = container.querySelector('.source-monogram') as HTMLElement;
	expect(mark.getAttribute('aria-hidden')).toBe('true');
	expect(mark.textContent?.trim()).toBe('O');
	expect(mark.classList.contains('tone-3')).toBe(true);
	expect(container.querySelector('img')).toBeNull();
});
