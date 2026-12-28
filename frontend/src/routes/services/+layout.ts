import type { LayoutLoad } from './$types';
import { docsLocaleFromUrl } from '$lib/docs/locales';
import { getTutorialServices, tutorialLocale } from '$lib/services/catalog';

export const load: LayoutLoad = async ({ url, parent }) => {
	const { locale } = await parent();
	const docsLocale = tutorialLocale(docsLocaleFromUrl(url, locale));
	return { docsLocale, services: getTutorialServices(docsLocale) };
};
