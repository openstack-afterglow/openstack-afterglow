import type { ReadableUrl } from '$lib/utils/readableUrl';
export const detailTabs = ['overview', 'connection', 'databases', 'users', 'backups'] as const;
export type DbDetailTab = typeof detailTabs[number];

export function detailTab(url: ReadableUrl): DbDetailTab {
	const requested = url.searchParams.get('tab') ?? /^#database-detail-(databases|users|backups)-search$/.exec(url.hash)?.[1];
	return detailTabs.find((tab) => tab === requested) ?? 'overview';
}

export function detailTabUrl(current: ReadableUrl, tab: DbDetailTab): URL {
	const url = new URL(current.href);
	url.searchParams.set('tab', tab);
	url.hash = '';
	return url;
}
