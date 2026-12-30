<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/instance-traffic';
	import { Button, Card, LoadingState } from '$lib/components/ui';

	/** One area of the page: its own title, waiting line, failure and retry. The frame keeps its height. */
	interface Props {
		title: string;
		hint?: string;
		loading: boolean;
		hasData: boolean;
		error: unknown;
		minHeight?: string;
		onretry: () => void;
		actions?: Snippet;
		class?: string;
		children: Snippet;
	}
	let { title, hint, loading, hasData, error, minHeight = '14rem', onretry, actions, class: className = '', children }: Props = $props();
</script>

<Card class="traffic-panel {className}">
	<div class="head">
		<h2>{title}</h2>
		{#if hint}<p>{hint}</p>{/if}
		{#if actions}<div class="actions">{@render actions()}</div>{/if}
	</div>
	<div class="body" style:min-block-size={minHeight} aria-busy={loading}>
		{#if hasData}
			{#if error}<p class="stale" role="status">{t('state.stale')} <Button variant="link" size="xs" onclick={onretry}>{t('action.retry')}</Button></p>{/if}
			{@render children()}
		{:else if error}
			<div class="failed" role="alert">
				<p>{t('state.failed')}</p>
				<Button variant="secondary" size="xs" onclick={onretry}>{t('action.retry')}</Button>
			</div>
		{:else}
			<LoadingState variant="section" label={title} />
		{/if}
	</div>
</Card>

<style>
	.head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.75rem; margin-bottom: 0.75rem; }
	h2 { font-size: var(--type-body); font-weight: 600; color: var(--color-ink-0); }
	.head p { min-width: 0; font-size: var(--type-support); color: var(--color-ink-2); }
	.actions { margin-left: auto; max-width: 100%; }
	.stale { margin-bottom: 0.5rem; font-size: var(--type-support); color: var(--color-state-warning-text); }
	.failed { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 0.75rem; min-height: inherit; font-size: var(--type-body); color: var(--color-ink-1); }
</style>
