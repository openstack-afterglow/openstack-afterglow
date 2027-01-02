import type { LayoutLoad } from './$types';
import { docsLocaleFromUrl } from '$lib/docs/locales';
import { getTutorialServices, tutorialLocale } from '$lib/services/catalog';

export const load = (async ({ url, parent }) => {
	const { locale, siteConfig } = await parent();
	const docsLocale = tutorialLocale(docsLocaleFromUrl(url, locale));
	return { docsLocale, services: getTutorialServices(docsLocale, siteConfig?.services?.network_traffic === true) };
}) satisfies LayoutLoad;
