<script lang="ts">
	import { useObjectBrowser } from '$lib/stores/objectBrowser.svelte';
	import { t } from '$lib/i18n/ns/object-storage';
	import RichText from '$lib/i18n/RichText.svelte';

	const s = useObjectBrowser();

	const backHref = $derived(
		s.mode === 'user'
			? '/dashboard/object-storage/buckets'
			: '/admin/object-storage'
	);
</script>
{#snippet itemUnit(text: string)}<span class="text-xs text-ink-2 font-normal">{text}</span>{/snippet}


<div class="flex items-center gap-1 mb-2 flex-wrap text-sm">
	<a href={backHref} class="text-ink-2 hover:text-ink-2 flex items-center gap-1">
		<svg class="w-4 h-4" viewBox="0 0 20 20" fill="currentColor">
			<path fill-rule="evenodd" d="M9.707 16.707a1 1 0 01-1.414 0l-6-6a1 1 0 010-1.414l6-6a1 1 0 011.414 1.414L5.414 9H17a1 1 0 110 2H5.414l4.293 4.293a1 1 0 010 1.414z" clip-rule="evenodd"/>
		</svg>
		{t('browserHeader.buckets')}
	</a>
</div>

<div class="flex min-w-0 flex-wrap items-start justify-between gap-2 mb-2">
	<div class="min-w-0">
		<h1 class="break-all text-xl font-bold text-ink-0">{s.containerName}</h1>
		{#if s.containerMeta}<p class="text-ink-2 text-xs mt-1">{t('browserHeader.synced')}</p>{/if}
	</div>
	{#if s.containerMeta}
		<div class="flex min-w-0 flex-wrap gap-2 text-center">
			<div class="bg-surface-base border border-line rounded-lg px-4 py-2">
				<div class="text-xs text-ink-2 uppercase tracking-wider">{t('browserHeader.capacity')}</div>
				<div class="text-lg font-bold text-ink-0">
					{s.containerMeta.bytes >= 1073741824
						? (s.containerMeta.bytes / 1073741824).toFixed(2)
						: s.containerMeta.bytes >= 1048576
						? (s.containerMeta.bytes / 1048576).toFixed(1)
						: Math.round(s.containerMeta.bytes / 1024).toString()}
					<span class="text-xs text-ink-2 font-normal">
						{s.containerMeta.bytes >= 1073741824 ? 'GB' : s.containerMeta.bytes >= 1048576 ? 'MB' : 'KB'}
					</span>
				</div>
			</div>
			<div class="bg-surface-base border border-line rounded-lg px-4 py-2">
				<div class="text-xs text-ink-2 uppercase tracking-wider">{t('browserHeader.objectCount')}</div>
				<div class="text-lg font-bold text-ink-0"><RichText segments={t.rich('browserHeader.items', { count: s.containerMeta.count })} tags={{ unit: itemUnit }} /></div>
			</div>
		</div>
	{/if}
</div>

<div class="flex min-w-0 flex-wrap items-center gap-1 mb-2 text-sm">
	<button onclick={() => s.navigatePrefix('')} class="min-w-0 break-all text-indigo-400 hover:text-indigo-300 font-medium">{s.containerName}</button>
	{#each s.breadcrumbs as seg, i}
		<svg class="w-3 h-3 text-ink-2 shrink-0" viewBox="0 0 20 20" fill="currentColor">
			<path fill-rule="evenodd" d="M7.293 14.707a1 1 0 010-1.414L10.586 10 7.293 6.707a1 1 0 011.414-1.414l4 4a1 1 0 010 1.414l-4 4a1 1 0 01-1.414 0z" clip-rule="evenodd"/>
		</svg>
		<button onclick={() => s.navigatePrefix(s.breadcrumbPrefix(i))} class="min-w-0 break-all text-indigo-400 hover:text-indigo-300 font-medium">{seg}</button>
	{/each}
</div>
