<script lang="ts">
	import type { Snippet } from 'svelte';
	import { TableColumnHeader, TableShell } from '$lib/components/ui';
	import { rowChanged, rowEnter, rowExit, rowReflow } from '$lib/utils/rowMotion';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import type { Keypair } from '$lib/types/keypair';
	import { t } from '$lib/i18n/ns/images-keys';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
 import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
 import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
 import Pill from '$lib/components/ui/Pill.svelte';

	let {
		placeholder,
		keypairs,
		view,
		deleting,
		copiedFingerprint,
		highlightName = null,
		loadingLabel,
		onCopy,
		onDelete,
	}: {
		/** Shown in the body while there are no rows. */
		placeholder?: Snippet;
		keypairs: Keypair[];
		view: TableView<Keypair>;
		deleting: string | null;
		copiedFingerprint: string | null;
		/** Keypair just created on this page; only its delete control carries the tutorial anchor. */
		highlightName?: string | null;
		loadingLabel?: string;
		onCopy: (fp: string) => void;
		onDelete: (name: string) => Promise<void>;
	} = $props();
</script>

<ResponsiveTable>
 {#snippet cards()}
  {#if !keypairs.length && placeholder}<div class="col-span-full">{@render placeholder?.()}</div>{/if}
  {#each keypairs as kp (kp.name)}
   <CompactResourceCard>
    <strong class="text-sm break-all">{kp.name}</strong><p class="text-xs text-ink-2">{t('keypairTable.columns.type')}: {kp.type}</p>
    {#snippet details()}<p class="text-xs font-mono break-all">{t('keypairTable.columns.fingerprint')}: {kp.fingerprint}</p>{/snippet}
    {#snippet actions()}<button onclick={() => onCopy(kp.fingerprint)} class="text-xs px-2 py-1 rounded-md bg-surface-sunken text-ink-1 border border-line-2">{copiedFingerprint === kp.fingerprint ? t('keypairTable.actions.copied') : t('keypairTable.actions.copy')}</button><button data-tour={kp.name === highlightName ? 'keypairs-delete' : undefined} onclick={() => onDelete(kp.name)} disabled={deleting === kp.name} class="text-xs px-2 py-1 rounded-md text-state-danger-text border border-line-2 disabled:text-ink-3">{#if deleting === kp.name}<LoadingState variant="control" label={t('keypairTable.actions.deleting')}  />{:else}{t('keypairTable.actions.delete')}{/if}</button>{/snippet}
   </CompactResourceCard>
  {/each}
 {/snippet}
<TableShell>
	<table>
		<thead><tr>
			{#each ['name', 'type', 'fingerprint'] as columnKey}<TableColumnHeader {view} {columnKey} />{/each}
			<th scope="col" class="text-right">{t('keypairTable.columns.actions')}</th>
		</tr></thead>
		<tbody aria-busy={!!loadingLabel}>
			{#if !keypairs.length && placeholder}<tr><td colspan="4">{@render placeholder?.()}</td></tr>{/if}
	{#each keypairs as kp, i (kp.name)}
		<tr class="motion-enter text-[13px]" style="--motion-index: {i}" in:rowEnter out:rowExit animate:rowReflow use:rowChanged={kp}>
			<td><div class="text-ink-0 font-medium flex items-center gap-2.5 min-w-0">
				<svg class="w-4 h-4 text-violet-400 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
					<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
				</svg>
				<span class="truncate">{kp.name}</span>
			</div></td>
			<td>
				<Pill tone="neutral" size="xs">{kp.type}</Pill>
			</td>
			<td class="text-ink-2 font-mono text-xs break-all">{kp.fingerprint}</td>
			<td><div class="flex gap-1.5 justify-end">
				<button
					onclick={() => onCopy(kp.fingerprint)}
					class="text-xs px-2 py-1 rounded-md bg-surface-sunken hover:bg-surface-selected text-ink-1 border border-line-2 transition-colors"
				>{copiedFingerprint === kp.fingerprint ? t('keypairTable.actions.copied') : t('keypairTable.actions.copy')}</button>
				<button
					data-tour={kp.name === highlightName ? 'keypairs-delete' : undefined}
					onclick={() => onDelete(kp.name)}
					disabled={deleting === kp.name}
					class="text-xs px-2 py-1 rounded-md bg-transparent hover:bg-red-950/40 text-red-400 border border-red-900 disabled:text-ink-3 disabled:border-line-2 transition-colors"
				>{#if deleting === kp.name}<LoadingState variant="control" label={t('keypairTable.actions.deleting')}  />{:else}{t('keypairTable.actions.delete')}{/if}</button>
			</div></td>
		</tr>
	{/each}
		</tbody>
	</table>
</TableShell>
</ResponsiveTable>
