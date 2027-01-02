import type { ReadableUrl } from '$lib/utils/readableUrl';
import type { DocsLocale } from './locales';
import { docsHref, docsMessages } from './locales';
import type { DocGuide } from './types';

export const DOCS_ISSUES_URL = 'https://github.com/openstack-afterglow/openstack-afterglow/issues';

export type DocsOutlineItem = { id: string; title: string };
export type DocsPagerLink = { href: string; title: string };

export function articleOutline(guide: Pick<DocGuide, 'sections'>, locale: DocsLocale): DocsOutlineItem[] {
	const messages = docsMessages[locale];
	return [
		{ id: 'prerequisites', title: messages.prerequisites },
		...guide.sections.map(({ id, title }) => ({ id, title })),
		{ id: 'console', title: messages.consoleUsage },
		{ id: 'related', title: messages.related },
	];
}

export function indexOutline(locale: DocsLocale): DocsOutlineItem[] {
	return docsMessages[locale].categories.map(({ id, label }) => ({ id: `category-${id}`, title: label }));
}

/**
 * Previous and next in page-list order. `slug` undefined is the docs home, whose "previous" is the
 * site home; the first article links back to the docs home.
 */
export function docsPager(
	slug: string | undefined,
	guides: Pick<DocGuide, 'slug' | 'name' | 'category'>[],
	locale: DocsLocale,
	url: ReadableUrl,
): { previous?: DocsPagerLink; next?: DocsPagerLink } {
	const messages = docsMessages[locale];
	const pages: DocsPagerLink[] = [{ href: docsHref(undefined, locale, url), title: messages.docsHome }];
	const slugs: (string | undefined)[] = [undefined];
	for (const category of messages.categories) {
		for (const guide of guides.filter((item) => item.category === category.id)) {
			slugs.push(guide.slug);
			pages.push({ href: docsHref(guide.slug, locale, url), title: guide.name });
		}
	}
	const index = slugs.indexOf(slug);
	if (index < 0) return {};
	return { previous: index === 0 ? { href: '/', title: messages.home } : pages[index - 1], next: pages[index + 1] };
}
