<script lang="ts">
	import { page } from '$app/stores';
	import type { PageData } from './$types';
	import DocCodeBlock from '$lib/components/docs/DocCodeBlock.svelte';
	import { siteConfig } from '$lib/config/site';
	import { docsHref, docsMessages } from '$lib/docs/locales';
	import { mcpReference } from '$lib/docs/mcp/reference';
	import { fmt, refMessages } from '$lib/docs/ref';
	import { mcpPages, MCP_PERMISSIONS, docsPathHref } from '$lib/docs/ref/pages';

	let { data }: { data: PageData } = $props();
	const locale = $derived(data.docsLocale);
	const m = $derived(refMessages[locale]);
	const messages = $derived(docsMessages[locale]);
	const endpoint = $derived($siteConfig.mcp_url || `${$page.url.origin}/mcp`);
	const services = $derived(mcpPages(locale, $page.url).filter(({ key }) => key !== 'overview' && key !== 'permissions'));
	const counts = $derived(Object.fromEntries(mcpReference.services.map((service) => [service.id, service.tools.length])));
	const allTools = $derived(mcpReference.services.flatMap(({ tools }) => tools));
	const versions = $derived(Array.from({ length: mcpReference.catalogue.latest }, (_, index) => index + 1));
	const oauthConfig = $derived(JSON.stringify({ mcpServers: { afterglow: { type: 'http', url: endpoint } } }, null, 2));
	const keyConfig = $derived(JSON.stringify({ mcpServers: { afterglow: { type: 'http', url: endpoint, headers: { Authorization: 'Bearer <personal key>' } } } }, null, 2));
</script>

<svelte:head>
	<title>{m.mcpTitle} | {$siteConfig.site_name}</title>
	<meta name="description" content={m.mcpSummary} />
</svelte:head>

<article class="ref" aria-labelledby="ref-title">
	<header class="heading" data-docs-opening>
		<h1 id="ref-title">{m.mcpTitle}</h1>
		<p class="summary">{m.mcpSummary}</p>
		<p class="links"><a href={docsPathHref(MCP_PERMISSIONS, locale, $page.url)}>{m.ovPickerLink}<span aria-hidden="true"> →</span></a><a href={docsHref('mcp', locale, $page.url)}>{m.ovGuideLink}<span aria-hidden="true"> →</span></a></p>
	</header>
	<section id="what" aria-labelledby="what-title"><h2 id="what-title">{m.ovWhatTitle}</h2><p>{m.ovWhat1}</p><p>{m.ovWhat2}</p></section>
	<section id="connect" aria-labelledby="connect-title">
		<h2 id="connect-title">{m.ovConnectTitle}</h2>
		<p>{m.ovEndpoint}: <code>{endpoint}</code></p>
		<p class="note">{m.ovEndpointNote}</p>
		<h3>{m.ovOauthTitle}</h3><p>{m.ovOauthBody}</p>
		<DocCodeBlock command={{ label: `${m.ovOauthTitle} · mcp.json`, code: oauthConfig }} {locale} />
		<h3>{m.ovKeyTitle}</h3><p>{m.ovKeyBody}</p>
		<DocCodeBlock command={{ label: `${m.ovKeyTitle} · mcp.json`, code: keyConfig }} {locale} />
	</section>
	<section id="catalogue" aria-labelledby="catalogue-title">
		<h2 id="catalogue-title">{m.ovCatalogueTitle}</h2>
		<p>{fmt(m.ovCatalogueBody, { latest: mcpReference.catalogue.latest })}</p>
		<ul class="versions">
			{#each versions as version (version)}
				<li><strong>{fmt(m.ovCatalogueRow, { version })}</strong> · {fmt(m.ovCatalogueTools, { n: allTools.filter((tool) => tool.catalogueVersion <= version).length })}{#if mcpReference.catalogue.features[String(version)]}<br /><span>{mcpReference.catalogue.features[String(version)].join(' ')}</span>{/if}</li>
			{/each}
		</ul>
	</section>
	<section id="confirm" aria-labelledby="confirm-title"><h2 id="confirm-title">{m.ovConfirmTitle}</h2><p>{m.ovConfirmBody}</p></section>
	<section id="roles" aria-labelledby="roles-title"><h2 id="roles-title">{m.ovRolesTitle}</h2><p>{m.ovRolesBody}</p></section>
	<section id="services" aria-labelledby="services-title">
		<h2 id="services-title">{m.ovServicesTitle}</h2>
		<ul class="service-list">{#each services as service (service.key)}<li><a href={service.href}><strong>{service.title}</strong><span>{fmt(m.toolCount, { n: counts[service.key] })}</span></a></li>{/each}</ul>
	</section>
	<section id="errors" aria-labelledby="errors-title">
		<h2 id="errors-title">{m.ovErrorsTitle}</h2>
		<ul class="errors">{#each mcpReference.commonErrors as error (error.id)}<li><code>{error.message}</code><span>{m.err[error.id]}</span></li>{/each}</ul>
		<p class="note">{messages.availability}</p>
	</section>
</article>

<style>
	.ref { min-width: 0; max-width: 56rem; font-size: 0.875rem; line-height: 1.85; overflow-wrap: anywhere; }
	.heading { padding: 0 0 0.75rem; border-bottom: 1px solid var(--color-line); }
	h1 { margin: 0; color: var(--color-ink-0); font-family: var(--font-display); font-size: clamp(1.375rem, 2.4vw, 1.75rem); font-weight: 500; line-height: 1.3; letter-spacing: -0.025em; word-break: keep-all; }
	.summary { margin: 0.25rem 0 0; font-size: 0.8125rem; line-height: 1.6; max-inline-size: 72ch; color: var(--color-ink-2); }
	.links { display: flex; flex-wrap: wrap; gap: 0.25rem 1.5rem; margin: 0.5rem 0 0; }
	.links a, .service-list a { color: var(--color-accent); text-underline-offset: 0.25rem; }
	.links a { display: inline-flex; min-height: 2.75rem; align-items: center; }
	section { padding-block: 1.5rem; border-bottom: 1px solid var(--color-line); scroll-margin-top: 5.5rem; }
	section:last-child { border-bottom: 0; }
	h2 { margin: 0 0 0.75rem; color: var(--color-ink-0); font-size: 1.25rem; font-weight: 600; line-height: 1.5; }
	h3 { margin: 1.25rem 0 0.25rem; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; }
	p { margin: 0.625rem 0; max-inline-size: 72ch; }
	.note { color: var(--color-ink-2); font-size: 0.8125rem; }
	code { font-family: var(--font-mono); font-size: 0.8125rem; }
	.versions, .errors { margin: 0.75rem 0; padding: 0; list-style: none; }
	.versions li, .errors li { margin: 0; padding: 0.5rem 0; border-top: 1px solid var(--color-line); }
	.versions span, .errors span { color: var(--color-ink-2); font-size: 0.8125rem; }
	.errors li { display: grid; gap: 0.125rem; }
	.service-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr)); gap: 0.5rem; margin: 0; padding: 0; list-style: none; }
	.service-list li { margin: 0; }
	.service-list a { display: flex; min-height: 2.75rem; flex-direction: column; justify-content: center; padding: 0.5rem 0.875rem; border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-base); text-decoration: none; line-height: 1.5; }
	.service-list a:hover { background: var(--color-surface-sunken); }
	.service-list span { color: var(--color-ink-2); font-size: 0.75rem; }
	a:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
</style>
