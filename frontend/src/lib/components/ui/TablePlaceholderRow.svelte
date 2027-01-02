<script lang="ts">
	import type { Snippet } from 'svelte';

	/**
	 * A full-width body row for loading, empty or error states, so the column header stays
	 * on top and the state sits directly under it. Inline style outranks the shell's cell sizing.
	 */
	let { colspan, children }: { colspan: number; children: Snippet } = $props();
</script>

<tr class="table-placeholder-row">
	<td {colspan} style="height: auto; padding: 0; border-bottom: 0;">
		{@render children()}
	</td>
</tr>

<style>
	.table-placeholder-row,
	.table-placeholder-row:hover { background: transparent; }
</style>
