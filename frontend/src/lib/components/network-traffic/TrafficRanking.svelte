<script module lang="ts">
	export interface RankingRow {
		key: string;
		label: string;
		detail?: string;
		value: number;
		text: string;
		/** Folded or remaining traffic: a sum, not something to filter by. */
		rest?: boolean;
	}
</script>

<script lang="ts">
	import { t } from '$lib/i18n/ns/instance-traffic';
	import { Button } from '$lib/components/ui';
	import BklitChart from '$lib/components/charts/BklitChart.svelte';
	import { formatShare } from '$lib/utils/networkTraffic';

	interface Props {
		label: string;
		rows: RankingRow[];
		total: number;
		color?: string;
		mono?: boolean;
		selected?: string;
		onselect?: (key: string) => void;
		empty?: string;
	}
	let { label, rows, total, color = 'var(--color-chart-1)', mono = false, selected = '', onselect, empty }: Props = $props();
	const SHORT = 7;
	let open = $state(false);
	const named = $derived(rows.filter(row => !row.rest));
	const shown = $derived([...(open ? named : named.slice(0, SHORT)), ...rows.filter(row => row.rest && row.value > 0)]);
	const share = (row: RankingRow) => (total > 0 ? Math.min(100, (row.value / total) * 100) : 0);
</script>

{#snippet content(row: RankingRow)}
	<span class="line">
		<span class="text">
			<span class="name" class:mono={mono && !row.rest} title={row.label}>{row.label}</span>
			{#if row.detail}<span class="detail" title={row.detail}>{row.detail}</span>{/if}
		</span>
		<span class="value">{row.text}</span>
		<span class="share">{formatShare(row.value, total)}</span>
	</span>
	<BklitChart spec={{ kind: 'gauge', value: share(row), color: row.rest ? 'var(--color-ink-3)' : color }} height={4} decorative />
{/snippet}

{#if named.length === 0}
	<p class="empty">{empty ?? t('state.none')}</p>
{:else}
	<ul aria-label={label}>
		{#each shown as row (row.key)}
			<li class:rest={row.rest}>
				{#if onselect && !row.rest}
					<button type="button" aria-pressed={selected === row.key} onclick={() => onselect(selected === row.key ? '' : row.key)}>{@render content(row)}</button>
				{:else}
					<div>{@render content(row)}</div>
				{/if}
			</li>
		{/each}
	</ul>
	{#if named.length > SHORT}
		<Button variant="link" size="xs" ariaExpanded={open} onclick={() => { open = !open; }}>{open ? t('list.less') : t('list.more', { count: named.length })}</Button>
	{/if}
{/if}

<style>
	ul { display: grid; gap: 0.125rem; margin: 0; padding: 0; list-style: none; }
	li > button, li > div { display: block; width: 100%; padding: 0.3125rem 0.375rem; border-radius: var(--radius-md); text-align: left; color: inherit; }
	li > button { cursor: pointer; }
	li > button:hover { background: var(--color-surface-sunken); }
	li > button:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	li > button[aria-pressed='true'] { background: var(--color-surface-sunken); box-shadow: inset 0 0 0 1px var(--color-accent); }
	.line { display: flex; align-items: baseline; gap: 0.5rem; min-width: 0; margin-bottom: 0.1875rem; font-size: var(--type-support); }
	/* A detail that does not fit beside a long address or name takes the next line instead of becoming "…". */
	.text { display: flex; flex: 1 1 0; flex-wrap: wrap; column-gap: 0.5rem; min-width: 0; }
	.name { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-ink-0); }
	.mono { font-family: var(--font-mono); white-space: normal; overflow-wrap: anywhere; } /* An address is only useful whole. */
	.detail { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--color-ink-2); }
	.value { flex: none; margin-left: auto; font-variant-numeric: tabular-nums; color: var(--color-ink-0); }
	.share { flex: none; min-width: 3rem; text-align: right; font-variant-numeric: tabular-nums; color: var(--color-ink-2); }
	.rest .name { color: var(--color-ink-2); }
	.empty { padding-block: 1.5rem; text-align: center; font-size: var(--type-support); color: var(--color-ink-2); }
	@media (pointer: coarse) { li > button { min-height: 2.75rem; } }
</style>
