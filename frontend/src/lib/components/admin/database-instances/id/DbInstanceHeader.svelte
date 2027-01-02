<script lang="ts">
	import type { DbInstance } from '$lib/types/database';

	const statusColor: Record<string, string> = {
		ACTIVE: 'text-green-400',
		BUILD: 'text-yellow-400',
		ERROR: 'text-red-400',
		SHUTDOWN: 'text-ink-2'
	};

	let { instance, fallbackName = '' }: { instance: DbInstance | null; fallbackName?: string } = $props();
</script>

<div class="flex min-w-0 flex-wrap items-baseline gap-x-2">
	<h1 class="min-w-0 [overflow-wrap:anywhere] text-lg font-semibold text-ink-0">{instance?.name ?? fallbackName}</h1>
	{#if instance}<span class="text-xs font-medium {statusColor[instance.status] ?? 'text-ink-2'}">{instance.status}</span>{/if}
</div>
