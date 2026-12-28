<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	let { view, class: className = 'lg:hidden' }: { view: TableView<Row>; class?: string } = $props();
</script>

<TableControls {view} class={className} />
