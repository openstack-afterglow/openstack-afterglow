<script lang="ts">
	import { t } from '$lib/i18n/ns/instance-traffic';
	import { Button, Pill, ResponsiveTable, CompactResourceCard, TableShell } from '$lib/components/ui';
	import type { DesignTone } from '$lib/design/tokens';
	import type { TrafficNodeState } from '$lib/types/networkTraffic';
	import { formatCount, fullTime } from '$lib/utils/networkTraffic';
	import TrafficPanel from './TrafficPanel.svelte';

	interface Props {
		nodes: TrafficNodeState[] | null;
		failed: boolean;
		actionFailed: boolean;
		busy: string;
		onretry: () => void;
		onpause: (node: TrafficNodeState) => void;
	}
	let { nodes, failed, actionFailed, busy, onretry, onpause }: Props = $props();
	const TONES: Record<TrafficNodeState['state'], DesignTone> = { on: 'success', off: 'neutral', paused: 'neutral', tripped: 'warning', silent: 'danger' };
	// A node that was just told to stop reports it a minute later; the page shows the instruction.
	const shown = (node: TrafficNodeState) => (node.paused && node.state === 'on' ? 'paused' : node.state);
	const number = (value: number | null) => (value === null ? '—' : formatCount(value));
	const sample = (node: TrafficNodeState) => (node.sample === null ? '—' : node.sample === 1 ? t('nodes.sampleAll') : t('nodes.sampleOne', { count: node.sample }));
	const last = (node: TrafficNodeState) => (node.last_report_at === null ? '—' : fullTime(node.last_report_at));
</script>

{#snippet state(node: TrafficNodeState)}<Pill tone={TONES[shown(node)]} dot>{t(`nodes.${shown(node)}`)}</Pill>{/snippet}
{#snippet action(node: TrafficNodeState)}
	{#if node.paused_by_config}<span class="muted">{t('nodes.byConfig')}</span>
	{:else}<Button size="xs" variant="secondary" disabled={busy === node.host_id} ariaLabel={`${node.host_id}: ${node.paused ? t('nodes.resume') : t('nodes.pause')}`} onclick={() => onpause(node)}>{node.paused ? t('nodes.resume') : t('nodes.pause')}</Button>{/if}
{/snippet}

<TrafficPanel title={t('nodes.title')} hint={t('nodes.hint')} loading={!nodes && !failed} hasData={!!nodes} error={failed || null} {onretry}>
	{#if actionFailed}<p class="failed" role="alert">{t('nodes.failed')}</p>{/if}
	{#if nodes && !nodes.length}<p class="muted">{t('nodes.empty')}</p>
	{:else if nodes}
		<ResponsiveTable>
			{#snippet cards()}
				{#each nodes as node (node.host_id)}
					<CompactResourceCard>
						<div class="card-head"><b>{node.host_id}</b>{@render state(node)}</div>
						<dl><div><dt>{t('nodes.taps')}</dt><dd>{number(node.taps)}</dd></div><div><dt>{t('nodes.pps')}</dt><dd>{number(node.pps)}</dd></div><div><dt>{t('nodes.sample')}</dt><dd>{sample(node)}</dd></div><div><dt>{t('nodes.last')}</dt><dd>{last(node)}</dd></div></dl>
						{@render action(node)}
					</CompactResourceCard>
				{/each}
			{/snippet}
			<TableShell>
				<table class="w-full text-xs tabular-nums">
					<thead><tr><th scope="col">{t('nodes.host')}</th><th scope="col">{t('nodes.state')}</th><th scope="col">{t('nodes.taps')}</th><th scope="col">{t('nodes.pps')}</th><th scope="col">{t('nodes.sample')}</th><th scope="col">{t('nodes.last')}</th><th scope="col"><span class="sr-only">{t('nodes.pause')}</span></th></tr></thead>
					<tbody>
						{#each nodes as node (node.host_id)}
							<tr><td>{node.host_id}</td><td>{@render state(node)}</td><td>{number(node.taps)}</td><td>{number(node.pps)}</td><td>{sample(node)}</td><td>{last(node)}</td><td class="text-right">{@render action(node)}</td></tr>
						{/each}
					</tbody>
				</table>
			</TableShell>
		</ResponsiveTable>
	{/if}
</TrafficPanel>

<style>
	.muted { font-size: var(--type-support); color: var(--color-ink-2); }
	.failed { margin-bottom: 0.5rem; font-size: var(--type-support); color: var(--color-state-danger-text); }
	.card-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 0.5rem; }
	dl { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.375rem 0.75rem; margin-block: 0.5rem; font-size: var(--type-support); }
	dt { color: var(--color-ink-2); }
	dd { color: var(--color-ink-0); overflow-wrap: anywhere; }
</style>
