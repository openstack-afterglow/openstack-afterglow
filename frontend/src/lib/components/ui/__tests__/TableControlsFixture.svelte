<script lang="ts">
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableControls from '../TableControls.svelte';
	let { names = [], compact = false }: { names?: string[]; compact?: boolean } = $props();
	const view = createTableView({ rows: () => names, columns: () => [{ key: 'name', label: 'Name', value: (row: string) => row }] });
</script>

<TableControls {view} {compact} />
<output data-testid="rows">{view.rows.join(',')}</output>
