<script lang="ts">
	import SourceMonogram from '$lib/components/ui/SourceMonogram.svelte';
	import { t } from '$lib/i18n/ns/chat-panel';
	import {
		distinctOriginCount,
		sourceBadges,
		sourceCount,
		type MessageSources
	} from '$lib/api/chatSourceIndex';

	interface Props {
		sources: MessageSources;
		/** 열려 있는 출처 패널이 이 답변을 보여주는 중인지. */
		expanded?: boolean;
		onOpen: (tab: 'search' | 'web' | 'documents') => void;
	}
	let { sources, expanded = false, onOpen }: Props = $props();

	const total = $derived(sourceCount(sources));
	const badges = $derived(sourceBadges(sources, 5));
	const origins = $derived(distinctOriginCount(sources));
	const overflow = $derived(Math.max(0, origins - badges.length));
	const firstTab = $derived<'search' | 'web' | 'documents'>(
		sources.web.length ? 'web' : sources.documents.length ? 'documents' : 'search'
	);
</script>

<button
	type="button"
	class="source-strip"
	aria-haspopup="dialog"
	aria-expanded={expanded}
	aria-controls="chat-sources-panel"
	aria-label={t('message.stripOpen')}
	title={t('message.stripOpen')}
	onclick={() => onOpen(firstTab)}
>
	{#if badges.length}
		<span class="stack">
			{#each badges as badge (badge.key)}
				{#if badge.kind === 'web'}
					<SourceMonogram kind="web" monogram={badge.monogram} tone={badge.tone} stacked title={badge.domain} />
				{:else}
					<SourceMonogram kind="document" tone={badge.tone} stacked title={badge.label} />
				{/if}
			{/each}
			{#if overflow > 0}
				<span class="overflow">+{overflow}</span>
			{/if}
		</span>
	{:else}
		<SourceMonogram kind="search" />
	{/if}
	<span class="summary">
		{#if total > 0}
			<span class="primary">{t('message.stripSources', { count: total })}</span>
		{/if}
		{#if sources.searches.length}
			<span class="secondary">{t('message.stripSearches', { count: sources.searches.length })}</span>
		{/if}
		{#if origins > 0}
			<span class="secondary origins">{t('message.stripOrigins', { count: origins })}</span>
		{/if}
	</span>
	<svg class="chevron" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round" /></svg>
</button>

<style>
	.source-strip {
		display: inline-flex;
		align-items: center;
		gap: 0.55rem;
		max-inline-size: 100%;
		min-block-size: 2.25rem;
		margin-top: 0.75rem;
		padding: 0.3rem 0.7rem 0.3rem 0.45rem;
		border: 1px solid var(--color-line);
		border-radius: 999px;
		background: var(--color-surface-base);
		color: var(--color-ink-1);
		font-size: 0.75rem;
		cursor: pointer;
		transition: background var(--motion-duration-fast) var(--motion-ease-standard), border-color var(--motion-duration-fast) var(--motion-ease-standard);
	}
	.source-strip:hover,
	.source-strip[aria-expanded='true'] {
		background: var(--color-surface-sunken);
		border-color: var(--color-line-2);
	}
	.source-strip:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	.stack {
		display: inline-flex;
		align-items: center;
		padding-inline-start: 0.2rem;
	}
	.stack > :global(.source-monogram) {
		margin-inline-start: -0.3rem;
	}
	.overflow {
		margin-inline-start: 0.3rem;
		color: var(--color-ink-2);
		font-variant-numeric: tabular-nums;
	}
	.summary {
		display: inline-flex;
		align-items: baseline;
		gap: 0 0.45rem;
		min-inline-size: 0;
		overflow: hidden;
		white-space: nowrap;
		text-overflow: ellipsis;
	}
	.primary {
		font-weight: 600;
		color: var(--color-ink-0);
	}
	.secondary {
		color: var(--color-ink-2);
	}
	.secondary::before {
		content: '·';
		margin-inline-end: 0.45rem;
	}
	.summary > .secondary:first-child::before {
		content: none;
	}
	.chevron {
		flex: 0 0 auto;
		color: var(--color-ink-2);
	}
	/* 좁은 화면에서는 두 줄로 접히지 않게 "N곳에서 확인"을 숨긴다(패널에서 다시 볼 수 있음). */
	@media (max-width: 30rem) {
		.origins { display: none; }
	}
	@media (prefers-reduced-motion: reduce) {
		.source-strip { transition: none; }
	}
</style>
