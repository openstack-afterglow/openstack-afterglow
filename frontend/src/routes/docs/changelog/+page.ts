import type { PageLoad } from './$types';
import type { Release } from '$lib/docs/changelog';

export const load: PageLoad = async () => {
	// Large and only needed here, so it is a separate chunk loaded with this page.
	const { default: releases } = await import('$lib/docs/changelog/releases.json');
	const list = releases as Release[];
	return { releases: list, changelogVersions: list.slice(0, 40).map(({ version }) => version) };
};
