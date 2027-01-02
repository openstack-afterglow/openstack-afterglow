<script lang="ts">
 import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { useObjectBrowser } from '$lib/stores/objectBrowser.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import { Button, Field, ResourceToolbar, SelectInput, TextInput, ToggleGroup } from '$lib/components/ui';
	import type { ObjectView } from '$lib/utils/objectViewPreference';
	import { t } from '$lib/i18n/ns/object-storage';

	interface ArState { active: boolean; intervalSeconds: number; intervalOptions: number[]; }
	interface Props { ar: ArState; onManualRefresh: () => void; }
	let { ar, onManualRefresh }: Props = $props();

	const componentId = $props.id();
	const s = useObjectBrowser();
	let filtersOpen = $state(false);
</script>

<ResourceToolbar label={t('browserToolbar.filter')} class="mb-2">
	{#snippet actions()}
		<Button variant={s.filterText ? 'secondary' : 'ghost'} size="icon" ariaLabel={t('browserToolbar.filter')} title={t('browserToolbar.filter')} ariaExpanded={filtersOpen} onclick={() => { filtersOpen = !filtersOpen; }}>
			<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="m21 21-4.35-4.35m1.35-5.65a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z" stroke-width="2" stroke-linecap="round" /></svg>
		</Button>
		{#if s.prefix}
			<Button variant="outline" size="sm" class="max-w-full !whitespace-normal" onclick={() => {
				const parts = s.prefix.replace(/\/$/, '').split('/');
				parts.pop();
				s.navigatePrefix(parts.length ? parts.join('/') + '/' : '');
			}}>{t('browserToolbar.parent')}</Button>
		{/if}
		<Button variant="outline" size="sm" ariaLabel={t('browserToolbar.newFolder')} title={t('browserToolbar.newFolder')} class="max-w-full !whitespace-normal" onclick={() => { s.showNewDir = true; s.newDirName = ''; }}><svg class="size-4 md:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M3 6h7l2 2h9v12H3Zm9 5v6m-3-3h6" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" /></svg><span class="hidden md:inline">{t('browserToolbar.newFolder')}</span></Button>
		<Button variant="primary" size="sm" class="max-w-full !whitespace-normal" onclick={() => { s.showUpload = true; }}>{t('browserToolbar.upload')}</Button>
		<AutoRefreshControl
			bind:active={ar.active}
			bind:intervalSeconds={ar.intervalSeconds}
			intervalOptions={ar.intervalOptions}
			refreshing={s.loading}
			{onManualRefresh}
		/>
	{/snippet}
</ResourceToolbar>

{#if filtersOpen}
	<div class="mb-2 flex min-w-0 flex-wrap items-end gap-2 rounded-lg border border-line bg-surface-base p-2">
		<Field label={t('browserToolbar.filter')} for={`${componentId}-filter`} class="min-w-0 w-full md:w-auto">
			<TextInput id={`${componentId}-filter`} type="search" bind:value={s.filterText} />
		</Field>
		{#if s.mode === 'user' && s.filterText.length > 0}
			<Field label={t('browserToolbar.searchScope')} for={`${componentId}-scope`} class="min-w-0 max-w-full w-full md:w-auto">
				<SelectInput id={`${componentId}-scope`} bind:value={() => s.searchScope, (value) => s.searchScope = value as 'current' | 'expanded' | 'all'}>
					<option value="current">{t('browserToolbar.currentFolder')}</option>
					{#if s.viewMode === 'list'}
						<option value="expanded">{t('browserToolbar.expandedTree')}</option>
					{/if}
					<option value="all">{t('browserToolbar.allBuckets')}</option>
				</SelectInput>
			</Field>
			{#if s.searchScope === 'all' && s.allObjectsLoading}
				<LoadingState variant="inline" label={t('browserToolbar.indexing')} class="text-xs" />
			{/if}
		{/if}
		{#if s.mode === 'user'}
			<ToggleGroup
				size="xs"
				ariaLabel={t('browserToolbar.viewLabel')}
				value={s.viewMode}
				options={[
					{ value: 'grid', label: t('browserToolbar.grid') },
					{ value: 'list', label: t('browserToolbar.list') },
				]}
				onchange={(v) => { s.viewMode = v as ObjectView; }}
			/>
		{/if}
		<TableViewControls view={s.view} class={(s.mode === 'user' && s.viewMode === 'grid') ? '' : 'lg:hidden'} />
	</div>
{/if}
