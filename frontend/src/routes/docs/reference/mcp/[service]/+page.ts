import { error } from '@sveltejs/kit';
import type { PageLoad } from './$types';
import { docsMessages } from '$lib/docs/locales';
import { shortToolName } from '$lib/docs/mcp/reference';
import { isMcpServiceId } from '$lib/docs/mcp/services';

export const load: PageLoad = async ({ params, parent }) => {
	const { docsLocale } = await parent();
	if (!isMcpServiceId(params.service)) error(404, docsMessages[docsLocale].notFound);
	// The data is loaded with the page so the other tabs do not carry it.
	const { mcpReference } = await import('$lib/docs/mcp/reference');
	const service = mcpReference.services.find(({ id }) => id === params.service);
	if (!service) error(404, docsMessages[docsLocale].notFound);
	return { service, docsOutline: service.tools.map((tool) => ({ id: shortToolName(tool.name), title: shortToolName(tool.name) })) };
};
