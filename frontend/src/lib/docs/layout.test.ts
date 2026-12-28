// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { LOCALES } from '$lib/i18n/locales';
import { currentHeading, focusSearchOnSlash, nextHeaderState } from './layoutBehaviour';
import { articleOutline, docsPager, indexOutline } from './structure';
import { docsMessages } from './locales';

const guides = [
	{ slug: 'nova', name: 'Nova', category: 'openstack' as const },
	{ slug: 'getting-started', name: 'Start', category: 'start' as const },
];
const url = new URL('https://cloud.example.test/docs');

describe('docs layout behaviour', () => {
	afterEach(() => { document.body.innerHTML = ''; });

	it('floats after the opening leaves and keeps the bar when the reader turns back during the exit', () => {
		expect(nextHeaderState('top', false, false)).toBe('top');
		expect(nextHeaderState('top', true, false)).toBe('entering');
		expect(nextHeaderState('floating', false, false)).toBe('leaving');
		expect(nextHeaderState('leaving', false, false)).toBe('leaving');
		expect(nextHeaderState('leaving', true, false)).toBe('floating');
		expect(nextHeaderState('top', true, true)).toBe('floating');
		expect(nextHeaderState('floating', false, true)).toBe('top');
	});

	it('takes the last heading above the reading line', () => {
		const headings = [{ id: 'a', top: -300 }, { id: 'b', top: 180 }, { id: 'c', top: 181 }];
		expect(currentHeading(headings, 180)).toBe('b');
		expect(currentHeading([{ id: 'a', top: 500 }], 180)).toBeUndefined();
	});

	it('focuses the search with "/" only when the reader is not typing', () => {
		document.body.innerHTML = '<input id="docs-search"><textarea></textarea>';
		const press = (target: Element) => {
			const event = new KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true });
			window.addEventListener('keydown', focusSearchOnSlash, { once: true });
			target.dispatchEvent(event);
			return event.defaultPrevented;
		};
		expect(press(document.querySelector('textarea')!)).toBe(false);
		expect(press(document.body)).toBe(true);
		expect(document.activeElement?.id).toBe('docs-search');
	});

	it('follows page-list order, with the home pages at the start', () => {
		expect(docsPager(undefined, guides, 'en', url)).toMatchObject({ previous: { href: '/' }, next: { title: 'Start' } });
		expect(docsPager('getting-started', guides, 'en', url)).toMatchObject({ previous: { href: '/docs?lang=en' }, next: { href: '/docs/nova?lang=en' } });
		expect(docsPager('nova', guides, 'en', url).next).toBeUndefined();
		expect(docsPager('missing', guides, 'en', url)).toEqual({});
	});

	it('outlines the article sections and the index categories', () => {
		const outline = articleOutline({ sections: [{ id: 'one', title: 'One' }] }, 'en');
		expect(outline.map(({ id }) => id)).toEqual(['prerequisites', 'one', 'console', 'related']);
		expect(indexOutline('en')[0]).toEqual({ id: 'category-start', title: 'Getting started' });
	});

	it.each(LOCALES)('has every layout string in %s', (locale) => {
		for (const key of ['helpTitle', 'helpBody', 'helpIssues', 'previous', 'next', 'pager', 'close'] as const) {
			expect(docsMessages[locale][key]).toBeTruthy();
		}
	});
});
