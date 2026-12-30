<script lang="ts">
	import type { DbInstance } from '$lib/types/database';

	const statusColor: Record<string, string> = {
		ACTIVE: 'text-green-400',
		BUILD: 'text-yellow-400',
		ERROR: 'text-red-400',
		SHUTDOWN: 'text-ink-2'
	};

	let { instance }: { instance: DbInstance } = $props();
</script>

<div class="flex items-start justify-between mb-2 min-w-0">
	<div class="min-w-0">
		<h1 class="break-all text-xl font-bold text-ink-0">{instance.name}</h1>
		<span class="text-xs font-medium {statusColor[instance.status] ?? 'text-ink-2'}">{instance.status}</span>
	</div>
</div>
