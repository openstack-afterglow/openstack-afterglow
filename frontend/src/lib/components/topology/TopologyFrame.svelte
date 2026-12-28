<script lang="ts">
	import type { Snippet } from 'svelte';
	import { t } from '$lib/i18n/ns/topology';
	import Button from '$lib/components/ui/Button.svelte';

	// 토폴로지 작업 영역: 남은 높이를 모두 쓰는 면 하나와, 개수·범례를 담는 한 줄 바닥글.
	let { children, summary, legend, dataTour, footerTour }: {
		children: Snippet;
		summary?: Snippet;
		/** 바닥글의 `범례` 버튼이 여는 팝오버 */
		legend?: Snippet;
		dataTour?: string;
		footerTour?: string;
	} = $props();

	let legendOpen = $state(false);
	let footerEl = $state<HTMLElement | null>(null);
	const legendId = $props.id();

	function closeLegend(event: Event) {
		if (!legendOpen) return;
		if (event instanceof KeyboardEvent) {
			if (event.key !== 'Escape') return;
			event.preventDefault();
			footerEl?.querySelector('button')?.focus();
		} else if (event.target instanceof Node && footerEl?.contains(event.target)) return;
		legendOpen = false;
	}
</script>

<svelte:window onkeydown={closeLegend} onpointerdown={closeLegend} />

<div class="topology-frame" data-tour={dataTour}>
	<div class="work" data-topology-work>{@render children()}</div>
	{#if summary || legend}
		<div class="footer" bind:this={footerEl} data-tour={footerTour}>
			<div class="summary">{#if summary}{@render summary()}{/if}</div>
			{#if legend}
				<Button variant="ghost" size="xs" ariaExpanded={legendOpen} onclick={() => { legendOpen = !legendOpen; }}>{t('canvasLegend.label')}</Button>
				<div class="popover" id={legendId} hidden={!legendOpen}>{@render legend()}</div>
			{/if}
		</div>
	{/if}
</div>

<style>
	.topology-frame {
		display: flex;
		flex: 1 1 0;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
	}
	.topology-frame > .work {
		position: relative;
		display: flex;
		flex: 1 1 0;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
		overflow: hidden;
		border-radius: inherit;
	}
	.footer {
		position: relative;
		display: flex;
		flex: none;
		align-items: center;
		justify-content: space-between;
		gap: 0.5rem;
		min-width: 0;
		border-top: 1px solid var(--color-line);
		padding: 0.25rem 0.75rem;
	}
	.summary {
		display: flex;
		flex: 1 1 0;
		flex-wrap: wrap;
		column-gap: 1rem;
		min-width: 0;
		font-size: var(--type-support);
		color: var(--color-ink-2);
	}
	.popover {
		position: absolute;
		right: 0.5rem;
		bottom: calc(100% + 0.25rem);
		z-index: 40;
		max-width: min(36rem, calc(100% - 1rem));
		max-height: min(16rem, 50dvh);
		overflow: auto;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
		padding: 0.75rem;
		box-shadow: var(--shadow-restraint);
	}
</style>
