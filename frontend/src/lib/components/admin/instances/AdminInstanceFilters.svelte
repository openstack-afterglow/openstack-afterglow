<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import { t } from '$lib/i18n/ns/admin-compute';
	import type { Snippet } from 'svelte';
	import { mobileViewport } from '$lib/utils/mobileViewport';
	import ResourceToolbar from '$lib/components/ui/ResourceToolbar.svelte';
	import { Button, Field, TextInput } from '$lib/components/ui';
	import { t as commonT } from '$lib/i18n/ns/common';
	let {
		view, controlsClass = 'lg:hidden', nameSearch = $bindable(''), ip = $bindable(''), cidr = $bindable(''), cidrs, ipError, onApply, actions,
	}: {
		view: TableView<Row>;
		controlsClass?: string;
		nameSearch: string;
		ip: string;
		cidr: string;
		cidrs: string[];
		ipError: 'ip' | 'ip_cidr' | null;
		onApply: () => void;
		actions?: Snippet;
	} = $props();
</script>

{#snippet addressFilter()}
		<form class="flex min-w-0 flex-[3_1_26rem] flex-wrap items-end gap-2" title={t('instances.filters.ipScope')} onsubmit={(event) => { event.preventDefault(); onApply(); }}>
			<Field class="min-w-0 flex-[1_1_10rem]" label={t('instances.filters.exactIp')} for="admin-instance-ip" error={ipError === 'ip' ? t('instances.filters.invalidIp') : undefined}>
				<TextInput id="admin-instance-ip" bind:value={ip} placeholder="10.0.0.1" autocomplete="off" ariaInvalid={ipError === 'ip'} />
			</Field>
			<Field class="min-w-0 flex-[1_1_10rem]" label={t('instances.filters.ipRange')} for="admin-instance-cidr" error={ipError === 'ip_cidr' ? t('instances.filters.invalidCidr') : undefined}>
				<TextInput id="admin-instance-cidr" bind:value={cidr} list={cidrs.length ? 'admin-instance-cidrs' : undefined} placeholder="10.0.0.0/24" autocomplete="off" ariaInvalid={ipError === 'ip_cidr'} />
				<datalist id="admin-instance-cidrs">
					{#each cidrs as value (value)}<option {value}></option>{/each}
				</datalist>
			</Field>
			<Button type="submit" variant="secondary" size="sm">{commonT('table.apply')}</Button>
		</form>
		<p class="sr-only">{t('instances.filters.ipScope')}</p>
{/snippet}

<ResourceToolbar label={t('instances.filters.toolbar')} {actions}>
	{#snippet filters()}
		<TableControls {view} id="admin-instance-search" bind:search={nameSearch} class={controlsClass} />
		{#if mobileViewport.current}
			<!-- A phone keeps the address filters folded so that the list stays on the first screen. -->
			<details class="w-full" open={Boolean(ip || cidr || ipError)}>
				<summary class="flex min-h-11 cursor-pointer items-center text-sm text-ink-1">{commonT('table.filtersTitle')} · IP</summary>
				{@render addressFilter()}
			</details>
		{:else}{@render addressFilter()}{/if}
	{/snippet}
</ResourceToolbar>
