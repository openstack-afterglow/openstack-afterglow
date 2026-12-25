<script lang="ts">
	import UsageBar from '$lib/components/ui/UsageBar.svelte';

	/** An allocated share: always a bar with "used / total", so it never looks like a measured trend line. */
	let { used, total, label, note = '' }: { used: number; total: number; label: string; note?: string } = $props();
</script>

<div class="min-w-0 space-y-1 text-xs">
	<span class="block truncate tabular-nums text-ink-0" title={label}>{label}</span>
	<UsageBar value={used} max={total} showValue={false} size="sm" class="w-full" />
	<span class="block h-4 truncate text-ink-2" title={note || undefined}>{note}</span>
</div>
