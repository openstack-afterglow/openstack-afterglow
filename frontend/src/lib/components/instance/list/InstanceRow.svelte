<script lang="ts">
	import { t } from '$lib/i18n/ns/instance';
	import { tourTargetId } from '$lib/tutorial/target.svelte';
	import type { Instance } from '$lib/types/compute';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import InstanceIpCell from './InstanceIpCell.svelte';
	import InstanceRowActions from './InstanceRowActions.svelte';
	import SelectionCheckbox from '$lib/components/ui/SelectionCheckbox.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { ResourceIdentifier } from '$lib/components/ui';
	import { consumerInstanceFlavorLabel } from '$lib/utils/flavorDisplay';
	import { createdInstance } from '$lib/tutorial/createdInstance.svelte';
	import { mobileViewport } from '$lib/utils/mobileViewport';
	import UsageExpiryNotice from '$lib/components/instance/UsageExpiryNotice.svelte';

	const strategyKeys: Record<string, 'row.strategy.prebuilt' | 'row.strategy.dynamic'> = {
		prebuilt: 'row.strategy.prebuilt',
		dynamic: 'row.strategy.dynamic',
	};

	let {
		instance,
		isUnderutilized = false,
		selected = false,
		selectable = true,
		selectionDisabled = false,
		compact = false,
		acting = $bindable(false),
		onSelect,
		onAction,
		onToggleSelect,
	}: {
		instance: Instance;
		isUnderutilized?: boolean;
		selected?: boolean;
		selectable?: boolean;
		selectionDisabled?: boolean;
		compact?: boolean;
		acting?: boolean;
		onSelect: (id: string) => void;
		onAction: (kind: 'console' | 'shelve' | 'unshelve' | 'delete' | 'start' | 'stop', instance: Instance) => Promise<void>;
		onToggleSelect: () => void;
	} = $props();
	// Tutorial anchor only on the instance the instance-detail-delete tour just created.
	const tourCreated = $derived(tourTargetId('instance', createdInstance.id) === instance.id ? 'instance-created-row' : undefined);
</script>

{#snippet waygateBadge()}
	{#if instance.waygate_managed}
		<span class="inline-flex shrink-0 rounded border border-line-2 bg-surface-selected px-1.5 py-0.5 text-xs font-medium text-ink-1" title={t('waygate.managedNote')} data-testid="waygate-managed-badge">{t('waygate.badge')}</span>
	{/if}
{/snippet}

{#snippet cardActions()}<InstanceRowActions {instance} {onAction} bind:acting />{/snippet}
{#snippet cardDetails()}
	<dl class="space-y-2 text-xs">
		<div><dt class="text-ink-2">ID</dt><dd><ResourceIdentifier id={instance.id} compact={false} /></dd></div>
		<div><dt class="text-ink-2">IP</dt><dd class="space-y-1 break-all font-mono">{#each instance.ip_addresses as ip}<p>{ip.addr} · {ip.network_name} · {ip.type}</p>{:else}—{/each}</dd></div>
		<div><dt class="text-ink-2">{t('table.library')}</dt><dd class="break-all">{instance.union_libraries.filter(Boolean).join(', ') || '—'}</dd></div>
		<div><dt class="text-ink-2">{t('table.strategy')}</dt><dd>{instance.union_strategy ? (strategyKeys[instance.union_strategy] ? t(strategyKeys[instance.union_strategy]) : instance.union_strategy) : '—'}</dd></div>
	</dl>
{/snippet}

{#if compact}
	<!-- Mobile (<768px) cards keep only name, status, flavor, IP and actions, with the menu in the name row;
	     image, ID, the details disclosure and the footer action row stay on tablet. -->
	<CompactResourceCard {selected} actions={mobileViewport.current ? undefined : cardActions} details={mobileViewport.current ? undefined : cardDetails}>
		<div class="flex min-w-0 gap-2 {mobileViewport.current ? 'items-center' : 'items-start'}">
			<SelectionCheckbox checked={selected} disabled={!selectable || selectionDisabled} unavailable={!selectable} title={!selectable ? t('row.selectionUnavailable') : undefined} onclick={onToggleSelect} ariaLabel={t('row.select', { name: instance.name || instance.id })} />
			<button type="button" data-tour={tourCreated} onclick={() => onSelect(instance.id)} title={instance.name || instance.id} class="min-h-11 min-w-0 flex-1 text-left font-medium text-ink-0 underline-offset-4 hover:text-warm-text-hover hover:underline"><span class="line-clamp-2 break-words">{instance.name || instance.id.slice(0, 8)}</span></button>
			<StatusChip status={instance.status} kind="server" />
			{#if mobileViewport.current}<div class="shrink-0">{@render cardActions()}</div>{/if}
		</div>
		{#if !mobileViewport.current}<ResourceIdentifier id={instance.id} />{/if}
		{@render waygateBadge()}
		{#if instance.usage_expires_at || instance.usage_never_expires}<UsageExpiryNotice expiresAt={instance.usage_expires_at ?? null} />{/if}
		{#if acting}<LoadingState variant="control" label={t('rowActions.processing')} />{/if}
		{#if !mobileViewport.current}
			<div class="line-clamp-2 text-xs text-ink-2 break-words" title={instance.image_name ?? t('row.bootFromVolume')}>{instance.image_name ?? t('row.bootFromVolume')}</div>
		{/if}
		<div class="text-xs text-ink-2 break-words"><span class="line-clamp-2">{consumerInstanceFlavorLabel(instance)}</span>{#if isUnderutilized}<span class="text-warm-text">{t('row.resizeRecommended')}</span>{/if}</div>
		<p class="break-all font-mono text-xs text-ink-2">{instance.ip_addresses.find((ip) => ip.type === 'floating')?.addr ?? instance.ip_addresses[0]?.addr ?? '—'}</p>
	</CompactResourceCard>
{:else}
<tr class="motion-fade instance-row resource-selection-surface" data-selected={selected}>
	<td class="text-left">
		<SelectionCheckbox
			checked={selected}
			disabled={!selectable || selectionDisabled}
			unavailable={!selectable}
			title={!selectable ? t('row.selectionUnavailable') : undefined}
			onclick={onToggleSelect}
			ariaLabel={t('row.select', { name: instance.name || instance.id })}
		/>
	</td>
	<td>
		<button
			type="button"
			data-tour={tourCreated}
			onclick={() => onSelect(instance.id)}
			class="flex min-w-0 max-w-full items-center gap-2.5 text-left text-ink-0 underline-offset-4 transition-colors hover:text-warm-text-hover hover:underline"
		>
			<span class="max-w-56 truncate font-medium" title={instance.name || instance.id}>{instance.name || instance.id.slice(0, 8)}</span>
		</button>
		<ResourceIdentifier id={instance.id} />
		{@render waygateBadge()}
		{#if instance.usage_expires_at || instance.usage_never_expires}<UsageExpiryNotice expiresAt={instance.usage_expires_at ?? null} />{/if}
	</td>
	<td>
		<StatusChip status={instance.status} kind="server" class="max-w-full truncate" />
		{#if acting}<div class="mt-1"><LoadingState variant="control" label={t('rowActions.processing')} /></div>{/if}
	</td>
	<td class="narrow-secondary text-xs">
		<div class="truncate text-ink-2" title={instance.image_name ?? undefined}>{instance.image_name ?? t('row.bootFromVolume')}</div>
			<div class="mt-0.5 flex items-center gap-1.5 text-ink-2">
				<span class="min-w-0 truncate" title={consumerInstanceFlavorLabel(instance)}>{consumerInstanceFlavorLabel(instance)}</span>
				{#if isUnderutilized}
					<span class="shrink-0 rounded border border-action-warm/60 bg-surface-selected px-1.5 py-0.5 text-xs font-medium text-warm-text">{t('row.resizeRecommended')}</span>
				{/if}
			</div>
	</td>
	<td class="narrow-secondary text-xs"><InstanceIpCell addresses={instance.ip_addresses} /></td>
	<td class="narrow-secondary">
		<div class="flex flex-wrap gap-1">
			{#each instance.union_libraries.filter(Boolean) as lib}
				<span class="max-w-full break-all rounded bg-surface-selected px-1.5 py-0.5 text-xs text-ink-1">{lib}</span>
			{/each}
		</div>
	</td>
	<td class="narrow-secondary break-words text-xs text-ink-2">{instance.union_strategy ? (strategyKeys[instance.union_strategy] ? t(strategyKeys[instance.union_strategy]) : instance.union_strategy) : '—'}</td>
	<td class="text-right"><InstanceRowActions {instance} {onAction} bind:acting /></td>
</tr>
{/if}

