import type { PageLoad } from './$types';
import { refMessages } from '$lib/docs/ref';

export const load: PageLoad = async ({ parent }) => {
	const { docsLocale } = await parent();
	const m = refMessages[docsLocale];
	return {
		docsOutline: [
			{ id: 'what', title: m.ovWhatTitle },
			{ id: 'connect', title: m.ovConnectTitle },
			{ id: 'catalogue', title: m.ovCatalogueTitle },
			{ id: 'confirm', title: m.ovConfirmTitle },
			{ id: 'roles', title: m.ovRolesTitle },
			{ id: 'services', title: m.ovServicesTitle },
			{ id: 'errors', title: m.ovErrorsTitle },
		],
	};
};
