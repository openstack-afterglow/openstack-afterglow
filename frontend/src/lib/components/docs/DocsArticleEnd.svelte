<script lang="ts">
	import { docsMessages, type DocsLocale } from '$lib/docs/locales';
	import { DOCS_ISSUES_URL, type DocsPagerLink } from '$lib/docs/structure';

	let { locale, previous, next }: { locale: DocsLocale; previous?: DocsPagerLink; next?: DocsPagerLink } = $props();
	const messages = $derived(docsMessages[locale]);
</script>

<div class="article-end">
	<aside class="help-card" aria-labelledby="docs-help-title">
		<h2 id="docs-help-title">{messages.helpTitle}</h2>
		<p>{messages.helpBody}</p>
		<a href={DOCS_ISSUES_URL} target="_blank" rel="noreferrer">{messages.helpIssues}<span aria-hidden="true"> ↗</span></a>
	</aside>
	<nav class="pager" aria-label={messages.pager}>
		{#if previous}
			<a class="pager-link" href={previous.href} rel="prev"><span><span aria-hidden="true">← </span>{messages.previous}</span><strong>{previous.title}</strong></a>
		{/if}
		{#if next}
			<a class="pager-link pager-next" href={next.href} rel="next"><span>{messages.next}<span aria-hidden="true"> →</span></span><strong>{next.title}</strong></a>
		{/if}
	</nav>
</div>

<style>
	.article-end { display: grid; width: 100%; max-width: 46rem; gap: 1rem; margin: 2rem auto 0; overflow-wrap: anywhere; }
	.help-card { border: 1px solid var(--color-line); border-radius: var(--radius-lg); background: var(--color-surface-base); padding: 1.25rem; }
	h2 { margin: 0; color: var(--color-ink-0); font-size: 0.875rem; font-weight: 600; }
	p { margin: 0.375rem 0 0; color: var(--color-ink-2); font-size: 0.8125rem; line-height: 1.7; }
	.help-card a { display: inline-flex; min-height: 2.75rem; align-items: center; color: var(--color-accent); font-size: 0.8125rem; text-decoration: underline; text-underline-offset: 0.25rem; }
	.pager { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.75rem; }
	.pager-link { display: grid; gap: 0.25rem; align-content: start; border: 1px solid var(--color-line); border-radius: var(--radius-lg); padding: 0.875rem 1rem; color: var(--color-ink-2); font-size: 0.75rem; text-decoration: none; }
	.pager-link:hover { background: var(--color-surface-sunken); }
	.pager-link strong { color: var(--color-ink-0); font-size: 0.8125rem; font-weight: 600; }
	.pager-next { grid-column: 2; text-align: right; }
	a:focus-visible { outline: none; border-radius: var(--radius-md); box-shadow: var(--focus-ring); }
</style>
