<script lang="ts" generics="Row">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { TableView } from '$lib/utils/tableView.svelte';
	import { t } from '$lib/i18n/ns/admin-compute';
	let { view }: { view: TableView<Row> } = $props();
</script>

<TableControls {view} class="lg:hidden" />
