import { error, redirect } from '@sveltejs/kit';
import type { PageLoad } from './$types';
import { tutorialHref, tutorialMessages } from '$lib/services/catalog';

export const load: PageLoad = async ({ params, parent, url }) => {
	const { services, docsLocale } = await parent();
	const service = services.find(({ id }) => id === params.service);
	if (!service) error(404, tutorialMessages[docsLocale].notFound);
	redirect(307, tutorialHref(`${service.id}/${service.pages[0].slug}`, docsLocale, url));
};
