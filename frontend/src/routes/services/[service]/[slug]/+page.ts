import { error } from '@sveltejs/kit';
import type { PageLoad } from './$types';
import { tutorialMessages } from '$lib/services/catalog';

export const load = (async ({ params, parent }) => {
	const { services, docsLocale } = await parent();
	const service = services.find(({ id }) => id === params.service);
	const index = service?.pages.findIndex(({ slug }) => slug === params.slug) ?? -1;
	if (!service || index < 0) error(404, tutorialMessages[docsLocale].notFound);
	return { service, article: service.pages[index], previous: service.pages[index - 1], next: service.pages[index + 1] };
}) satisfies PageLoad;
