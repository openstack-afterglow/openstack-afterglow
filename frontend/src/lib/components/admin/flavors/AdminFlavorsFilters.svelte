<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import { t } from '$lib/i18n/ns/admin-compute';
	let { view, nameFilter = $bindable('') }: { view: TableView<Row>; nameFilter: string } = $props();
</script>

<TableControls {view} id="admin-flavor-search" bind:search={nameFilter} label={t('flavors.fields.name')} placeholder={t('flavors.filters.nameSearch')} class="lg:hidden" />
