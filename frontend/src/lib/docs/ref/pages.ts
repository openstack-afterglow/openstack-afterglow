import type { ReadableUrl } from '$lib/utils/readableUrl';
import type { DocsLocale } from '../locales';
import { MCP_SERVICE_IDS } from '../mcp/services';
import { refMessages } from './index';

export type DocsTab = 'guide' | 'mcp' | 'changelog';
export const MCP_BASE = '/docs/reference/mcp';
export const MCP_PERMISSIONS = `${MCP_BASE}/permissions`;
export const CHANGELOG_PATH = '/docs/changelog';

export function docsTabFor(pathname: string): DocsTab {
	if (pathname === MCP_BASE || pathname.startsWith(`${MCP_BASE}/`)) return 'mcp';
	if (pathname === CHANGELOG_PATH) return 'changelog';
	return 'guide';
}

/** A documentation URL that keeps the chosen language and tutorial mode, like `docsHref`. */
export function docsPathHref(path: string, locale: DocsLocale, url: ReadableUrl): string {
	const params = new URLSearchParams();
	if (locale !== 'ko') params.set('lang', locale);
	const tutorial = url.searchParams.get('tutorial');
	if (tutorial === 'on' || tutorial === 'admin') params.set('tutorial', tutorial);
	const query = params.toString();
	return `${path}${query ? `?${query}` : ''}`;
}

export type McpPage = { key: string; href: string; title: string };

/** Pages of the MCP tab in reading order. */
export function mcpPages(locale: DocsLocale, url: ReadableUrl): McpPage[] {
	const m = refMessages[locale];
	return [
		{ key: 'overview', href: docsPathHref(MCP_BASE, locale, url), title: m.navOverview },
		{ key: 'permissions', href: docsPathHref(MCP_PERMISSIONS, locale, url), title: m.navSelector },
		...MCP_SERVICE_IDS.map((id) => ({ key: id, href: docsPathHref(`${MCP_BASE}/${id}`, locale, url), title: m.svc[id] })),
	];
}
