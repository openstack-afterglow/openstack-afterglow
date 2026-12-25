<script lang="ts">
	import Button from '$lib/components/ui/Button.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import type { HostHealthSnapshot } from '$lib/types/hostHealth';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { observationTime } from './observationTime';
	import type { HostSources, SourceState } from './hostInventory';

	/**
	 * One collection time and one state per source. The message area is always as tall as its resting text, so
	 * a source that fails, recovers or answers late replaces words here instead of moving the table.
	 */
	let { sources, times, snapshot, paused }: {
		sources: HostSources;
		times: { allocation: string | null; gpu: string | null; observation: string | null };
		snapshot: HostHealthSnapshot | null;
		paused: boolean;
	} = $props();

	const entries = $derived([
		{ key: 'allocation', state: sources.allocation, time: times.allocation },
		{ key: 'gpu', state: sources.gpu.state, time: times.gpu },
		{ key: 'observation', state: sources.observation, time: times.observation },
	] as const);
	const valid = (value: string | null): value is string => Boolean(value && Number.isFinite(Date.parse(value)));
	// The oldest collected source, so the time never claims the table is newer than its oldest part.
	const oldest = $derived(entries.map((entry) => entry.time).filter(valid).toSorted((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null);
	const tone = (state: SourceState) => state === 'current' ? 'success' : state === 'failed' ? 'danger' : state === 'stale' || state === 'partial' ? 'warning' : 'neutral';
	const problems = $derived.by(() => {
		const list: { key: string; text: string; code?: string }[] = [];
		if (sources.allocation === 'failed') list.push({ key: 'allocation', text: `${t('hypervisors.page.listRefreshFailed')}${sources.allocationKnown ? ` ${t('hostTable.allocationKept')}` : ''}` });
		if (sources.allocation === 'stale') list.push({ key: 'allocation', text: t('hostTable.allocationStale') });
		if (sources.gpu.state === 'failed') list.push({ key: 'gpu', text: t('hostTable.gpuFailed') });
		if (sources.gpu.state === 'partial') list.push({ key: 'gpu', text: t('hostTable.gpuUnread', { hosts: (sources.gpu.data?.unread_hosts ?? []).join(', ') }) });
		if (sources.observation === 'failed') list.push({ key: 'observation', text: t('hostHealth.loadFailed') });
		if (sources.observation === 'stale') list.push({ key: 'observation', text: `${t('hostHealth.stale')}${paused ? ` ${t('hostTable.paused')}` : ''}` });
		if (sources.observation === 'disabled') list.push({ key: 'observation', text: t('hostHealth.disabled') });
		if (snapshot?.enabled && snapshot.error) list.push({ key: 'collector', text: t('hostHealth.collectionFailed'), code: snapshot.error });
		else if (sources.observation === 'current' && snapshot && !snapshot.hosts.length) list.push({ key: 'collector', text: t('hostHealth.noHosts') });
		return list;
	});
</script>

<section class="host-sources" aria-label={t('hostTable.sources')}>
	<div class="host-sources-line">
		<p class="host-sources-time tabular-nums" title={t('hostTable.lastCollectedHelp')}>{t('hostTable.lastCollected', { time: oldest ? observationTime(oldest) : '—' })}</p>
		<ul>
			{#each entries as entry (entry.key)}
				<li data-source={entry.key} data-state={entry.state}>
					<span>{t(`hostTable.source.${entry.key}`)}</span>
					<Pill dot tone={tone(entry.state)}>{t(`hostTable.sourceState.${entry.state}`)}</Pill>
					{#if entry.state !== 'current' && valid(entry.time)}<span class="tabular-nums">{observationTime(entry.time)}</span>{/if}
				</li>
			{/each}
		</ul>
		<Button variant="outline" size="sm" href="/admin/infrastructure-topology">{t('hostHealth.topology')}</Button>
	</div>
	<div class="host-sources-message">
		<p class:covered={problems.length > 0} aria-hidden={problems.length > 0}>{t('hostTable.explain')}</p>
		<div aria-live="polite">
			{#each problems as problem (problem.key)}<p class="problem">{problem.text}{#if problem.code}{' '}<code>{problem.code}</code>{/if}</p>{/each}
		</div>
	</div>
</section>

<style>
	.host-sources { margin-bottom: 0.75rem; font-size: 0.75rem; line-height: 1.125rem; color: var(--color-ink-2); }
	.host-sources-line { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 1.25rem; min-height: var(--control-height); }
	.host-sources-line ul { display: flex; flex-wrap: wrap; flex: 1 1 auto; gap: 0.25rem 1.25rem; margin: 0; padding: 0; list-style: none; }
	.host-sources-line li { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.5rem; min-height: 1.5rem; }
	.host-sources-line li :global(.pill) { font-size: 0.75rem; }
	.host-sources-time { margin: 0; color: var(--color-ink-1); }
	/* Both texts share one cell: the resting text keeps reserving its height while a problem is shown. */
	.host-sources-message { display: grid; margin-top: 0.5rem; }
	.host-sources-message > * { grid-area: 1 / 1; margin: 0; min-width: 0; }
	.host-sources-message .covered { visibility: hidden; }
	.host-sources-message .problem { margin: 0; color: var(--color-ink-0); overflow-wrap: anywhere; }
	@media (max-width: 767px) {
		.host-sources-line ul { flex-direction: column; flex-basis: 100%; }
	}
</style>
