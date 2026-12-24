<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	let { view, nameSearch = $bindable(''), class: className = 'lg:hidden' }: { view: TableView<Row>; nameSearch: string; class?: string } = $props();
</script>

<TableControls {view} id="admin-volume-search" bind:search={nameSearch} class={className} />
