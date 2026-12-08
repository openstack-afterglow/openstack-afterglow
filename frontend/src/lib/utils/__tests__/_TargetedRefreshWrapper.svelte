<script lang="ts">
	import { createAutoRefresh } from '../autoRefresh.svelte';
	import { createTargetedRefresh } from '../targetedRefresh.svelte';

	let { scope, rows, read, apply, refresh }: {
		scope: string;
		rows: readonly { id: string; transitioning: boolean }[];
		read: (id: string, signal: AbortSignal) => Promise<string>;
		apply: (id: string, status: string) => void;
		refresh: () => void;
	} = $props();
	const ar = createAutoRefresh(() => refresh(), { storageKey: 'targeted-test-list', defaultInterval: 10, invokeOnMount: false });
	createTargetedRefresh({
		enabled: () => ar.active,
		scope: () => scope,
		targets: () => rows.filter(row => row.transitioning).map(row => row.id),
		read: (id, signal) => read(id, signal),
		apply: (id, status) => apply(id, status),
	});
</script>

<button onclick={() => { ar.active = !ar.active; }}>Automatic refresh</button>
