<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import { t } from '$lib/i18n/ns/admin-compute';
	import type { Snippet } from 'svelte';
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

<ResourceToolbar label={t('instances.filters.toolbar')} {actions}>
	{#snippet filters()}
		<TableControls {view} id="admin-instance-search" bind:search={nameSearch} class={controlsClass} />
		<form class="flex w-full flex-wrap items-end gap-2" onsubmit={(event) => { event.preventDefault(); onApply(); }}>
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
		<p class="w-full text-xs text-ink-2">{t('instances.filters.ipScope')}</p>
	{/snippet}
</ResourceToolbar>
