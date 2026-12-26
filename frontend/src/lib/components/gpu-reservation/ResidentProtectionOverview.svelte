<script lang="ts">
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { Alert, Button, Pill } from '$lib/components/ui';
	import { t as tc } from '$lib/i18n/ns/common';
	import { t } from '$lib/i18n/ns/gpu-protection';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import type { ProtectionEntry, ProtectionOverview } from '$lib/types/residentProtection';
	import { protectionRunErrorText, protectionStateLabel, protectionStateTone } from '$lib/utils/residentProtection';
	import ResidentProtectionDialog from './ResidentProtectionDialog.svelte';

	/** Which boot disks are protected, and one policy for several of them at once. */
	let { residents, projects, token, projectId }: {
		residents: readonly ResidentInstance[];
		projects: readonly { id: string; name: string }[];
		token: string;
		projectId: string;
	} = $props();
	const id = $props.id();
	let view = $state.raw<ProtectionOverview | null>(null);
	let loadError = $state(false);
	let picked = $state.raw<ReadonlySet<string>>(new Set());
	let editing = $state.raw<ProtectionEntry[] | null>(null);
	let reads = 0;

	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
	}));
	// Read again when an instance was added, became ready or is being removed, not on every refresh of the page.
	const inventory = $derived(residents.filter(row => row.management !== 'linked')
		.map(row => `${row.resident_id}:${row.status}`).sort().join());
	const selectable = $derived(view?.residents.filter(row => row.status !== 'removing') ?? []);
	const chosen = $derived(selectable.filter(row => picked.has(row.resident_id)));

	$effect(() => {
		void token;
		void projectId;
		if (!inventory) return;
		untrack(() => void load());
		return () => { reads += 1; };
	});

	async function load(): Promise<void> {
		const mine = ++reads;
		try {
			const next = await api.get<ProtectionOverview>('/api/v1/gpu-reservations/resident-protection', token, projectId, { refresh: true });
			if (mine !== reads) return;
			view = next;
			loadError = false;
		} catch {
			if (mine === reads) loadError = true;
		}
	}

	function pick(residentId: string, on: boolean): void {
		const next = new Set(picked);
		if (on) next.add(residentId);
		else next.delete(residentId);
		picked = next;
	}

	function nextRun(row: ProtectionEntry): string | undefined {
		return [row.snapshot, row.backup].flatMap(lane => lane?.enabled && lane.next_run_at ? [lane.next_run_at] : []).sort()[0];
	}
</script>

{#if inventory}
	<section aria-labelledby={`${id}-title`} class="space-y-3 border-t border-line pt-5">
		<div>
			<h3 id={`${id}-title`} class="font-medium text-ink-0">{t('title')}</h3>
			<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('overview.description')}</p>
		</div>
		{#if loadError}
			<Alert flat tone="warning">
				{t('detail.loadFailed')}
				{#snippet actions()}<Button size="sm" variant="secondary" onclick={() => void load()}>{tc('autoRefresh.refreshNow')}</Button>{/snippet}
			</Alert>
		{/if}
		{#if view?.residents.length}
			<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-1">
				<input type="checkbox" class="accent-accent" checked={selectable.length > 0 && chosen.length === selectable.length} disabled={!selectable.length}
					onchange={(event) => { picked = new Set(event.currentTarget.checked ? selectable.map(row => row.resident_id) : []); }} />
				{t('overview.selectAll')}
			</label>
			<ul class="max-w-3xl divide-y divide-line border-y border-line" role="list">
				{#each view.residents as row (row.resident_id)}
					{@const next = nextRun(row)}
					<li class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 py-1 text-sm lg:grid-cols-[minmax(0,1fr)_6rem_18rem]">
						<label class="inline-flex min-h-11 min-w-0 items-center gap-2 text-ink-0">
							<input type="checkbox" class="shrink-0 accent-accent" checked={picked.has(row.resident_id)} disabled={row.status === 'removing'}
								onchange={(event) => pick(row.resident_id, event.currentTarget.checked)} />
							<span class="min-w-0 break-words">{row.name}</span>
						</label>
						<div class="justify-self-end lg:justify-self-start"><Pill tone={protectionStateTone(row.state)}>{protectionStateLabel(row.state)}</Pill></div>
						{#if next}<span class="col-span-full pb-2 text-ink-2 lg:col-span-1 lg:pb-0">{t('lane.next')} <time datetime={next}>{date.format(new Date(next))}</time></span>{/if}
						{#if row.error_code}<p class="col-span-full pb-2 text-state-danger-text">{protectionRunErrorText(row.error_code)}</p>{/if}
					</li>
				{/each}
			</ul>
			<Button size="sm" variant="secondary" disabled={!chosen.length} onclick={() => { editing = chosen; }}>{t('overview.setSelected', { count: chosen.length })}</Button>
		{/if}
	</section>
{/if}

{#if view && editing}
	<ResidentProtectionDialog residents={editing} window={view.window} {token} {projectId} {projects}
		initial={{ snapshotDaily: view.defaults.snapshot_daily, backupWeekly: view.defaults.backup_weekly }}
		onclose={() => { editing = null; }} onsaved={load} />
{/if}
