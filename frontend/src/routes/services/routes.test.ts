import { describe, expect, it } from 'vitest';
import { isDocsPath, isReadingPath } from '$lib/docs/paths';
import { docsContentHref, docsLanguageHref } from '$lib/docs/locales';
import { getTutorialServices, tutorialHref } from '$lib/services/catalog';
import { load as loadLayout } from './+layout';
import { load as loadService } from './[service]/+page';
import { load as loadArticle } from './[service]/[slug]/+page';

const origin = 'https://cloud.example.test';
const order = ['overview', 'concepts', 'how-to', 'tips', 'troubleshooting'];
const url = new URL('/services/hpc/tips?lang=en&tutorial=on#pytorch', origin);

describe('public service tutorials', () => {
	it('shares public reading policy without claiming nearby route names', () => {
		for (const path of ['/docs', '/docs/nova', '/services', '/services/hpc/tips']) expect(isReadingPath(path)).toBe(true);
		for (const path of ['/services-admin', '/docs-extra', '/dashboard/services']) expect(isReadingPath(path)).toBe(false);
		expect(isDocsPath('/services')).toBe(false);
	});

	it.each(['ko', 'en'] as const)('keeps navigation, ordered pages and outlines aligned in %s', async (locale) => {
		const services = getTutorialServices(locale, true);
		expect(services.map(({ id }) => id)).toEqual(['instances', 'volumes', 'shared-storage', 'networks', 'topology', 'instance-traffic', 'k3s', 'mcp', 'hpc']);
		for (const service of services) expect(service.pages.map(({ slug }) => slug)).toEqual(order);
		for (const [serviceIndex, service] of services.entries()) for (const [index, slug] of order.entries()) {
			const result = await loadArticle({ params: { service: service.id, slug }, parent: async () => ({ services, docsLocale: locale }) } as Parameters<typeof loadArticle>[0]);
			expect(result).toMatchObject({ article: { slug } });
			expect(result.previous?.slug).toBe(order[index - 1]);
			expect(result.next?.slug).toBe(order[index + 1]);
			const ids = result.article.sections.map(({ id }) => id);
			expect(new Set(ids).size).toBe(ids.length);
			expect(ids).toEqual(getTutorialServices('en', true)[serviceIndex].pages[index].sections.map(({ id }) => id));
		}
	});

	it('supports shareable language links, reader context and an English fallback', async () => {
		expect(docsLanguageHref(url, 'ko')).toBe('/services/hpc/tips?lang=ko&tutorial=on#pytorch');
		expect(tutorialHref('hpc/how-to', 'ko', url)).toBe('/services/hpc/how-to?lang=ko&tutorial=on');
		const crossLink = new URL(docsContentHref('/services/hpc/tips#pytorch', 'ko', url), origin);
		expect([crossLink.pathname, crossLink.searchParams.get('lang'), crossLink.searchParams.get('tutorial'), crossLink.hash])
			.toEqual(['/services/hpc/tips', 'ko', 'on', '#pytorch']);
		expect(docsContentHref('/services-other', 'ko', url)).toBe('/services-other');
		const layout = (requested: string) => loadLayout({ url: new URL(requested, origin), parent: async () => ({ locale: 'ja' }) } as Parameters<typeof loadLayout>[0]);
		await expect(layout('/services')).resolves.toMatchObject({ docsLocale: 'en' });
		await expect(layout('/services?lang=ko')).resolves.toMatchObject({ docsLocale: 'ko' });
	});

	it.each([undefined, false, true])('publishes the traffic guide only with the site flag set (%s)', async (enabled) => {
		const parent = async () => ({ locale: 'en', siteConfig: { services: { network_traffic: enabled } } });
		const layout = await loadLayout({ url, parent } as unknown as Parameters<typeof loadLayout>[0]);
		expect(layout.services.some(({ id }) => id === 'instance-traffic')).toBe(enabled === true);
		const article = loadArticle({ params: { service: 'instance-traffic', slug: 'overview' }, parent: async () => layout } as Parameters<typeof loadArticle>[0]);
		if (enabled === true) await expect(article).resolves.toMatchObject({ article: { slug: 'overview' } });
		else await expect(article).rejects.toMatchObject({ status: 404 });
	});

	it('redirects the service root and does not publish reserved service slots or unknown articles', async () => {
		const parent = async () => ({ docsLocale: 'en' as const, services: getTutorialServices('en') });
		await expect(loadService({ params: { service: 'hpc' }, url, parent } as Parameters<typeof loadService>[0]))
			.rejects.toMatchObject({ status: 307, location: '/services/hpc/overview?lang=en&tutorial=on' });
		for (const [service, slug] of [['hpc', 'missing'], ['volume', 'overview'], ['billing', 'overview'], ['instance-traffic', 'overview']]) {
			await expect(loadArticle({ params: { service, slug }, parent } as Parameters<typeof loadArticle>[0]))
				.rejects.toMatchObject({ status: 404, body: { message: 'Tutorial not found.' } });
		}
	});
});
