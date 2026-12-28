<script lang="ts">
	import { page } from '$app/stores';
	import type { PageData } from './$types';
	import McpToolDoc from '$lib/components/docs/McpToolDoc.svelte';
	import { siteConfig } from '$lib/config/site';
	import { shortToolName } from '$lib/docs/mcp/reference';
	import { screenLabel } from '$lib/docs/mcp/screens';
	import { fmt, refMessages } from '$lib/docs/ref';
	import { docsPathHref, MCP_PERMISSIONS } from '$lib/docs/ref/pages';

	let { data }: { data: PageData } = $props();
	const locale = $derived(data.docsLocale);
	const m = $derived(refMessages[locale]);
	const service = $derived(data.service);
	const name = $derived(m.svc[service.id]);
	const consoles = $derived([...new Set(service.tools.flatMap(({ console }) => (console ? [console] : [])))]);
	const gate = $derived(service.tools.find(({ serviceFlag }) => serviceFlag)?.serviceFlag);
</script>

<svelte:head>
	<title>{name} · {m.mcpTitle} | {$siteConfig.site_name}</title>
	<meta name="description" content={`${name}: ${fmt(m.toolCount, { n: service.tools.length })}`} />
</svelte:head>

<article class="ref" aria-labelledby="ref-title">
	<header class="heading" data-docs-opening>
		<p class="crumbs"><a href={docsPathHref('/docs/reference/mcp', locale, $page.url)}>{m.mcpTitle}</a><span aria-hidden="true"> / </span><span>{name}</span></p>
		<h1 id="ref-title">{name}</h1>
		<p class="summary">{fmt(m.toolCount, { n: service.tools.length })}{#if gate} · {fmt(m.onlyWhenEnabled, { service: name })}{/if}</p>
		<p class="links">
			<a href={docsPathHref(MCP_PERMISSIONS, locale, $page.url)}>{m.ovPickerLink}<span aria-hidden="true"> →</span></a>
			{#each consoles as href (href)}<a href={href}>{m.openConsole}: {screenLabel(href, locale)}<span aria-hidden="true"> →</span></a>{/each}
		</p>
	</header>
	<section aria-labelledby="index-title" class="index">
		<h2 id="index-title">{m.toolsTitle}</h2>
		<div class="table-scroll" role="region" aria-label={m.toolsTitle} tabindex="0">
			<table>
				<thead><tr><th scope="col">{m.pName}</th><th scope="col">{m.read} · {m.write}</th><th scope="col">{m.role}</th><th scope="col">{m.scope}</th></tr></thead>
				<tbody>
					{#each service.tools as tool (tool.name)}
						<tr><th scope="row"><a href={`#${shortToolName(tool.name)}`}><code>{tool.name}</code></a></th><td>{tool.effect === 'write' ? m.write : m.read}{tool.destructive ? ` · ${m.destructive}` : ''}</td><td>{m.roles[tool.role]}</td><td><code>{tool.scope}</code></td></tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
	{#each service.tools as tool (tool.name)}<McpToolDoc {tool} {locale} />{/each}
	{#if service.errors.length}
		<details class="service-errors">
			<summary>{m.serviceErrorsTitle} ({service.errors.length})</summary>
			<ul>{#each service.errors as message (message)}<li><code>{message}</code></li>{/each}</ul>
		</details>
	{/if}
</article>

<style>
	.ref { min-width: 0; max-width: 56rem; font-size: 0.875rem; line-height: 1.85; overflow-wrap: anywhere; }
	.heading { padding: 0 0 0.5rem; border-bottom: 1px solid var(--color-line); }
	.crumbs { display: flex; flex-wrap: wrap; gap: 0.5rem; margin: 0; color: var(--color-ink-2); font-size: 0.75rem; }
	.crumbs a { color: var(--color-ink-2); }
	h1 { margin: 0.25rem 0 0; color: var(--color-ink-0); font-family: var(--font-display); font-size: clamp(1.375rem, 2.4vw, 1.75rem); font-weight: 500; line-height: 1.3; letter-spacing: -0.025em; }
	.summary { margin: 0.25rem 0 0; font-size: 0.8125rem; line-height: 1.6; color: var(--color-ink-2); }
	.links { display: flex; flex-wrap: wrap; gap: 0 1.5rem; margin: 0.25rem 0 0; }
	.links a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-accent); text-underline-offset: 0.25rem; }
	.index { padding-block: 1.25rem 0.5rem; }
	h2 { margin: 0 0 0.75rem; color: var(--color-ink-0); font-size: 1.25rem; font-weight: 600; line-height: 1.5; }
	code { font-family: var(--font-mono); font-size: 0.8125rem; }
	.table-scroll { max-width: 100%; overflow-x: auto; border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.table-scroll:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	table { width: 100%; border-collapse: collapse; font-size: 0.8125rem; }
	th, td { padding: 0.5rem 0.75rem; border-bottom: 1px solid var(--color-line); text-align: left; vertical-align: top; line-height: 1.6; }
	thead th { color: var(--color-ink-2); font-size: 0.75rem; font-weight: 600; }
	tbody tr:last-child > * { border-bottom: 0; }
	tbody th { font-weight: 500; }
	tbody a { color: var(--color-accent); text-underline-offset: 0.25rem; }
	.service-errors { margin-top: 1.5rem; border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.service-errors summary { min-height: 2.75rem; padding: 0.75rem 1rem; cursor: pointer; font-size: 0.8125rem; font-weight: 500; }
	.service-errors ul { margin: 0; padding: 0 1rem 0.75rem; list-style: none; }
	.service-errors li { margin: 0; padding: 0.375rem 0; border-top: 1px solid var(--color-line); }
	a:focus-visible, summary:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
</style>
