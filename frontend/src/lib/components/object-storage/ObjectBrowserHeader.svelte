<script lang="ts">
	import { useObjectBrowser } from '$lib/stores/objectBrowser.svelte';
	import { t } from '$lib/i18n/ns/object-storage';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	const s = useObjectBrowser();
	const backHref = $derived(s.mode === 'user' ? '/dashboard/object-storage/buckets' : '/admin/object-storage');
	const numberFormat = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }));
	function formatBytes(bytes: number) {
		const units = bytes >= 1073741824 ? [1073741824, 'GB'] as const : bytes >= 1048576 ? [1048576, 'MB'] as const : [1024, 'KB'] as const;
		return `${numberFormat.format(bytes / units[0])} ${units[1]}`;
	}
</script>

<div class="flex min-w-0 items-center gap-2">
	<Button variant="ghost" size="icon" class="shrink-0" href={backHref} ariaLabel={t('browserHeader.buckets')} title={t('browserHeader.buckets')}>
		<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true"><path d="M19 12H5m7-7-7 7 7 7" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" /></svg>
	</Button>
	<div class="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-3">
		<h1 class="min-w-0 [overflow-wrap:anywhere] text-lg font-semibold text-ink-0">{s.containerName}</h1>
		<dl class="flex flex-wrap gap-x-3 text-xs text-ink-2 tabular-nums" aria-busy={s.containerMeta === null && s.containerMetaLoading}>
			<div class="flex items-baseline gap-1"><dt class="sr-only md:not-sr-only">{t('browserHeader.capacity')}</dt><dd>{#if s.containerMeta}<AnimatedNumber value={s.containerMeta.bytes} format={formatBytes} />{:else}—{/if}</dd></div>
			<div class="flex items-baseline gap-1"><dt class="sr-only md:not-sr-only">{t('browserHeader.objectCount')}</dt><dd>{#if s.containerMeta}<AnimatedNumber value={s.containerMeta.count} format={(value) => numberFormat.format(value)} />{:else}—{/if}</dd></div>
		</dl>
	</div>
</div>

{#if s.breadcrumbs.length}
<div class="flex min-w-0 flex-wrap items-center gap-1 text-sm">
	<button onclick={() => s.navigatePrefix('')} class="min-w-0 break-all text-accent-text hover:underline font-medium">{s.containerName}</button>
	{#each s.breadcrumbs as seg, i}
		<svg class="w-3 h-3 text-ink-2 shrink-0" viewBox="0 0 20 20" fill="currentColor">
			<path fill-rule="evenodd" d="M7.293 14.707a1 1 0 010-1.414L10.586 10 7.293 6.707a1 1 0 011.414-1.414l4 4a1 1 0 010 1.414l-4 4a1 1 0 01-1.414 0z" clip-rule="evenodd"/>
		</svg>
		<button onclick={() => s.navigatePrefix(s.breadcrumbPrefix(i))} class="min-w-0 break-all text-accent-text hover:underline font-medium">{seg}</button>
	{/each}
</div>
{/if}
