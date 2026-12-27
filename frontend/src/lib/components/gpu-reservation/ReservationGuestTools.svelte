<script lang="ts">
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import type { GuestToolsStatus } from '$lib/types/compute';

	let { tools }: { tools: GuestToolsStatus } = $props();
	const date = $derived(new Intl.DateTimeFormat(intlLocale(), {
		dateStyle: 'medium', timeStyle: 'short',
	}));
</script>

<div class="min-w-0">
	<dt class="text-sm text-ink-2">{t('tools.title')}</dt>
	<dd class="mt-1 break-words">{t(`tools.${tools.state}`)}</dd>
	{#if tools.retry_at}
		<dd class="mt-1 text-sm text-ink-2">{t('tools.retry', { time: date.format(tools.retry_at * 1000) })}</dd>
	{/if}
</div>
