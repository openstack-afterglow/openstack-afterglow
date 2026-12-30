<script lang="ts">
	import type { Snippet } from 'svelte';
	import Tabs from '$lib/components/ui/Tabs.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import { t } from '$lib/i18n/ns/database';
	import { detailTabs, type DbDetailTab } from './detailTabs';

	let { active, onselect, children, compactMobile = false }: {
		active: DbDetailTab;
		compactMobile?: boolean;
		onselect: (tab: DbDetailTab) => void;
		children: Snippet<[DbDetailTab]>;
	} = $props();
	const id = $props.id();
	const labels = { overview: 'tabs.overview', connection: 'connection.title', databases: 'labels.databases', users: 'users.title', backups: 'labels.backups' } as const;
	const items = $derived(detailTabs.map(value => ({ value, label: t(labels[value]), panelId: `${id}-panel-${value}` })));
</script>

<div class={compactMobile ? 'hidden md:block' : undefined}>
	<Tabs {id} {items} value={active} onchange={(value) => onselect(value as DbDetailTab)} ariaLabel={t('instances.detail')} />
</div>
{#if compactMobile}
	<div class="md:hidden">
		<SelectInput value={active} ariaLabel={t('instances.detail')} onchange={(event) => onselect((event.currentTarget as HTMLSelectElement).value as DbDetailTab)}>
			{#each items as item (item.value)}<option value={item.value}>{item.label}</option>{/each}
		</SelectInput>
	</div>
{/if}
{#each items as item (item.value)}
	<div role="tabpanel" id={item.panelId} aria-labelledby={`${id}-${item.value}`} hidden={active !== item.value} tabindex="0" class="min-w-0 pt-4">
		{#if active === item.value}{@render children(item.value)}{/if}
	</div>
{/each}
