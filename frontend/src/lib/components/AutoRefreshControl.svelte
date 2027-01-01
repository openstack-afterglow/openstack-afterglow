<script lang="ts">
	import Button from '$lib/components/ui/Button.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/common';
	import { mobileViewport } from '$lib/utils/mobileViewport';

	interface Props {
		active: boolean;
		intervalSeconds: number;
		intervalOptions?: readonly number[];
		refreshing?: boolean;
		onManualRefresh: () => void;
		/** In a toolbar with a settings menu the button stays in the row and the interval moves into the menu. */
		part?: 'all' | 'button' | 'interval';
	}

	let {
		active = $bindable(),
		intervalSeconds = $bindable(),
		intervalOptions = [10, 15, 30, 60],
		refreshing = false,
		onManualRefresh,
		part = 'all',
	}: Props = $props();

	const selectedInterval = $derived(active ? String(intervalSeconds) : 'off');
	const options = $derived([...new Set([...intervalOptions, intervalSeconds])].filter((value) => Number.isFinite(value) && value > 0).sort((a, b) => a - b));
	const refreshLabel = $derived(refreshing ? t('autoRefresh.loading') : t('autoRefresh.refreshNow'));

	function handleChange(value: string) {
		if (value === 'off') {
			active = false;
			return;
		}
		active = true;
		intervalSeconds = parseInt(value, 10);
	}
</script>

{#snippet refreshGlyph()}
	{#if refreshing}
		<LoadingState variant="control" label="" aria-hidden="true" />
	{:else}
		<svg
			class="refresh-icon"
			aria-hidden="true"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			viewBox="0 0 24 24"
		>
			<path
				stroke-linecap="round"
				stroke-linejoin="round"
				d="M4 4v5h5M20 20v-5h-5M4 9a8 8 0 0114.93-3M20 15a8 8 0 01-14.93 3"
			/>
		</svg>
	{/if}
{/snippet}

{#snippet interval()}
	<SelectInput class="refresh-interval" value={selectedInterval} ariaLabel={t('autoRefresh.label')} onchange={(event) => handleChange((event.currentTarget as HTMLSelectElement).value)}>
		<option value="off">{t('autoRefresh.off')}</option>
		{#each options as seconds (seconds)}
			<option value={String(seconds)}>{t('autoRefresh.seconds', { seconds })}</option>
		{/each}
	</SelectInput>
{/snippet}

{#if part === 'interval'}
	{@render interval()}
{:else if mobileViewport.current}
	<!-- Mobile keeps the bound polling preference as-is and exposes only one explicit refresh. -->
	<div class="auto-refresh-control mobile">
		<Button
			type="button"
			onclick={onManualRefresh}
			disabled={refreshing}
			ariaBusy={refreshing}
			ariaLabel={refreshLabel}
			title={refreshLabel}
			variant="subtle"
			size="icon"
			class="refresh-round"
		>
			{@render refreshGlyph()}
		</Button>
	</div>
{:else}
	<!-- One split control: force refresh on the left, the polling interval attached to its right. -->
	<div class="auto-refresh-control" class:split={part === 'all'}>
		<Button
			type="button"
			onclick={onManualRefresh}
			disabled={refreshing}
			ariaBusy={refreshing}
			ariaLabel={refreshLabel}
			title={refreshLabel}
			variant="secondary"
			size="sm"
			class="refresh-now"
		>
			<span class="refresh-glyph">{@render refreshGlyph()}</span>
		</Button>
		{#if part === 'all'}{@render interval()}{/if}
	</div>
{/if}

<style>
	.auto-refresh-control {
		display: inline-flex;
		flex: 0 0 auto;
		align-items: stretch;
		min-width: 0;
		max-width: 100%;
	}
	.auto-refresh-control.mobile :global(.btn.refresh-round) { border-radius: 9999px; }
	.auto-refresh-control.split :global(.btn.refresh-now) {
		flex: none;
		min-width: 2.75rem;
		padding-inline: 0.5rem;
		border-color: var(--color-line-2);
		border-start-end-radius: 0;
		border-end-end-radius: 0;
	}
	.auto-refresh-control.split :global(select.refresh-interval) {
		width: auto;
		min-width: 0;
		max-width: 12rem;
		margin-inline-start: -1px;
		padding-inline: 0.5rem;
		font-size: var(--type-support);
		border-start-start-radius: 0;
		border-end-start-radius: 0;
	}
	.auto-refresh-control.split :global(:focus-visible) { position: relative; z-index: 1; }
	.refresh-icon {
		width: 0.875rem;
		flex-shrink: 0;
		height: 0.875rem;
	}
	.auto-refresh-control.mobile .refresh-icon { width: 1.125rem; height: 1.125rem; }
	/* The moving status glyph is wider than the icon; one box for both keeps the controls beside it still. */
	.refresh-glyph { display: inline-flex; flex: none; align-items: center; justify-content: center; min-width: 2.6em; }
</style>
