<script lang="ts">
	import AnimatedNumber from '../ui/AnimatedNumber.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/volume';
	import type { Snapshot, Volume, VolumeBackup } from '$lib/types/volume';

	interface QuotaItem { limit: number; in_use: number; }
	interface VolumeQuotas { storage: { volumes: QuotaItem; gigabytes: QuotaItem; }; }

	let {
		volumes,
		volumesKnown = true,
		snapshots,
		quotas,
		showSnapshots = true,
		snapshotsKnown = true,
		backups = null,
		backupsKnown = true,
	}: {
		volumes: Volume[];
		volumesKnown?: boolean;
		snapshots: Snapshot[];
		quotas: VolumeQuotas | null;
		showSnapshots?: boolean;
		snapshotsKnown?: boolean;
		/** null hides the backup figures (page without a backup inventory). */
		backups?: VolumeBackup[] | null;
		backupsKnown?: boolean;
	} = $props();

	let totalGb = $derived(volumes.reduce((s, v) => s + v.size, 0));
	let attachedCount = $derived(volumes.filter((v) => v.attachments.length > 0).length);
	// Cinder reports a snapshot/backup size as the source volume size, not the space it consumes.
	let snapshotGb = $derived(snapshots.reduce((s, v) => s + v.size, 0));
	let backupGb = $derived((backups ?? []).reduce((s, v) => s + v.size, 0));

	const number = (value: number) => value.toLocaleString(intlLocale());
</script>

<section class="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-line bg-surface-base px-4 py-3 text-sm" aria-label={t('page.provisioned')}>
	<p class="text-ink-2">{t('page.provisioned')} <strong class="font-medium tabular-nums text-ink-0">{#if volumesKnown}<AnimatedNumber value={totalGb} format={number} /> GiB{:else}—{/if}</strong></p>
	<p class="text-ink-2">{t('summaryCards.volumes')} <strong class="font-medium tabular-nums text-ink-0">{#if volumesKnown}<AnimatedNumber value={volumes.length} format={number} />{:else}—{/if}</strong></p>
	<p class="text-ink-2">{#if volumesKnown}<AnimatedNumber value={attachedCount} format={(count) => t('summaryCards.attachedCount', { count })} />{:else}—{/if}</p>
	<p class="text-ink-2">{t('page.storageLimit')} <strong class="font-medium tabular-nums text-ink-0">{#if quotas === null}—{:else if quotas.storage.gigabytes.limit === -1}{t('summaryCards.unlimitedStorage')}{:else}<AnimatedNumber value={quotas.storage.gigabytes.limit} format={number} /> GiB{/if}</strong></p>
	{#if showSnapshots}
		<p class="text-ink-2">{t('summaryCards.snapshots')} <strong class="font-medium tabular-nums text-ink-0">{#if snapshotsKnown}<AnimatedNumber value={snapshots.length} format={number} />{:else}—{/if}</strong></p>
		<p class="text-ink-2" title={t('summaryCards.capacityHelp')}>{t('summaryCards.snapshotCapacity')} <strong class="font-medium tabular-nums text-ink-0">{#if snapshotsKnown}<AnimatedNumber value={snapshotGb} format={number} /> GiB{:else}—{/if}</strong></p>
	{/if}
	{#if backups !== null}
		<p class="text-ink-2">{t('summaryCards.backups')} <strong class="font-medium tabular-nums text-ink-0">{#if backupsKnown}<AnimatedNumber value={backups.length} format={number} />{:else}—{/if}</strong></p>
		<p class="text-ink-2" title={t('summaryCards.capacityHelp')}>{t('summaryCards.backupCapacity')} <strong class="font-medium tabular-nums text-ink-0">{#if backupsKnown}<AnimatedNumber value={backupGb} format={number} /> GiB{:else}—{/if}</strong></p>
	{/if}
</section>

