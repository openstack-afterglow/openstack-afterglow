<script lang="ts">
	import DocCodeBlock from '$lib/components/docs/DocCodeBlock.svelte';
	import type { DocsLocale } from '$lib/docs/locales';
	import { commonErrorsFor, shortToolName, type McpTool } from '$lib/docs/mcp/reference';
	import { screenLabel } from '$lib/docs/mcp/screens';
	import { fmt, refMessages } from '$lib/docs/ref';

	let { tool, locale }: { tool: McpTool; locale: DocsLocale } = $props();
	const m = $derived(refMessages[locale]);
	const id = $derived(shortToolName(tool.name));
	const errors = $derived(commonErrorsFor(tool));
	const preview = $derived(tool.confirmation === 'two_step' ? m.previewTwoStep : tool.confirmation === 'direct' ? m.previewDirect : m.previewNone);
	const required = (flag: boolean) => (flag ? m.pRequired : m.pOptional);
</script>

<article class="tool" aria-labelledby={`tool-${id}`}>
	<h3 id={id} class="tool-name"><code id={`tool-${id}`}>{tool.name}</code></h3>
	<p class="badges">
		<span class="badge" class:write={tool.effect === 'write'}>{tool.effect === 'write' ? m.write : m.read}</span>
		{#if tool.destructive}<span class="badge danger">{m.destructive}</span>{/if}
	</p>
	<p class="description">{tool.description}</p>
	<dl class="facts">
		<div><dt>{m.role}</dt><dd>{m.roles[tool.role]}</dd></div>
		<div><dt>{m.scope}</dt><dd><code>{tool.scope}</code></dd></div>
		<div><dt>{m.operation}</dt><dd>{tool.operation ? m.ops[tool.operation] : m.none}</dd></div>
		{#if tool.servicePermission}<div><dt>{m.servicePermission}</dt><dd><code>{tool.servicePermission}</code></dd></div>{/if}
		<div><dt>{m.preview}</dt><dd>{preview}</dd></div>
		<div><dt>{m.catalogue}</dt><dd>v{tool.catalogueVersion}</dd></div>
		<div><dt>{m.timeout}</dt><dd>{fmt(m.seconds, { n: tool.timeoutSeconds })}</dd></div>
		<div><dt>{m.resultLimit}</dt><dd>{fmt(m.kib, { n: Math.round(tool.maxResultBytes / 1024) })}</dd></div>
	</dl>
	<h4>{m.paramsTitle}</h4>
	<div class="table-scroll" role="region" aria-label={`${tool.name} · ${m.paramsTitle}`} tabindex="0">
		<table>
			<thead><tr><th scope="col">{m.pName}</th><th scope="col">{m.pType}</th><th scope="col">{m.pRequired}</th><th scope="col">{m.pConstraints}</th></tr></thead>
			<tbody>
				{#each tool.params as param (param.name)}
					<tr>
						<th scope="row"><code>{param.name}</code></th>
						<td><code>{param.type}</code></td>
						<td>{required(param.required)}</td>
						<td>{[param.description, ...(param.constraints ?? [])].filter(Boolean).join(' · ')}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	{#if tool.results.length}
		<h4>{m.resultsTitle}</h4>
		<div class="table-scroll" role="region" aria-label={`${tool.name} · ${m.resultsTitle}`} tabindex="0">
			<table>
				<thead><tr><th scope="col">{m.pName}</th><th scope="col">{m.pType}</th></tr></thead>
				<tbody>{#each tool.results as field (field.name)}<tr><th scope="row"><code>{field.name}</code></th><td><code>{field.type}</code></td></tr>{/each}</tbody>
			</table>
		</div>
	{/if}
	<details class="errors">
		<summary>{m.exampleTitle}</summary>
		<div class="example"><DocCodeBlock command={{ label: `${m.exampleTitle} · ${tool.name}`, code: JSON.stringify(tool.example, null, 2) }} {locale} /></div>
	</details>
	<details class="errors">
		<summary>{m.errorsTitle} ({errors.length})</summary>
		<ul>{#each errors as error (error.id)}<li><code>{error.message}</code><span>{m.err[error.id]}</span></li>{/each}</ul>
	</details>
	<p class="console">
		{#if tool.console}
			<span>{m.consoleTitle}:</span> <a href={tool.console}>{screenLabel(tool.console, locale)}<span aria-hidden="true"> →</span></a>
		{:else}
			<span>{m.consoleTitle}:</span> {m.none}
		{/if}
	</p>
</article>

<style>
	.tool { min-width: 0; padding-block: 1.5rem; border-bottom: 1px solid var(--color-line); scroll-margin-top: 5.5rem; }
	.tool-name { margin: 0; scroll-margin-top: 5.5rem; font-size: 0.9375rem; font-weight: 600; overflow-wrap: anywhere; }
	code { font-family: var(--font-mono); font-size: 0.8125rem; overflow-wrap: anywhere; }
	.badges { display: flex; flex-wrap: wrap; gap: 0.375rem; margin: 0.5rem 0 0; }
	.badge { border: 1px solid var(--color-line); border-radius: 999px; padding: 0.125rem 0.625rem; color: var(--color-ink-1); font-size: 0.75rem; font-weight: 600; }
	.badge.write { border-color: var(--color-accent); color: var(--color-accent); }
	.badge.danger { border-color: var(--color-danger, currentColor); color: var(--color-danger, var(--color-ink-0)); }
	.description { margin: 0.75rem 0; max-inline-size: 72ch; }
	.facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(13rem, 1fr)); gap: 0.5rem 1.25rem; margin: 1rem 0; }
	.facts div { min-width: 0; }
	dt { color: var(--color-ink-2); font-size: 0.75rem; }
	dd { margin: 0.125rem 0 0; color: var(--color-ink-0); font-size: 0.8125rem; line-height: 1.6; }
	h4 { margin: 1.25rem 0 0.5rem; color: var(--color-ink-0); font-size: 0.8125rem; font-weight: 600; }
	.table-scroll { max-width: 100%; overflow-x: auto; border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.table-scroll:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	table { width: 100%; border-collapse: collapse; font-size: 0.8125rem; }
	th, td { padding: 0.5rem 0.75rem; border-bottom: 1px solid var(--color-line); text-align: left; vertical-align: top; line-height: 1.6; }
	thead th { color: var(--color-ink-2); font-size: 0.75rem; font-weight: 600; }
	tbody tr:last-child > * { border-bottom: 0; }
	tbody th { font-weight: 500; white-space: nowrap; }
	.example { padding: 0 0.75rem 0.5rem; }
	.errors { margin-top: 0.75rem; border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.errors summary { min-height: 2.75rem; padding: 0.75rem 1rem; cursor: pointer; font-size: 0.8125rem; font-weight: 500; }
	.errors summary:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-lg); }
	.errors ul { margin: 0; padding: 0 1rem 0.75rem; list-style: none; }
	.errors li { display: grid; gap: 0.125rem; margin: 0; padding: 0.5rem 0; border-top: 1px solid var(--color-line); }
	.errors li span { color: var(--color-ink-2); font-size: 0.8125rem; }
	.console { margin: 1rem 0 0; font-size: 0.8125rem; }
	.console a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-accent); text-underline-offset: 0.25rem; }
	a:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-md); }
</style>
