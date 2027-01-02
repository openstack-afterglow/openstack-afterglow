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

{#if tools.docker}
	<div class="min-w-0">
		<dt class="text-sm text-ink-2">Rootless Docker</dt>
		<dd class="mt-1 break-words">{t(`tools.${tools.docker.state}`)}</dd>
		{#if tools.docker.stages && tools.docker.stages.engine === 'docker_installed'}
			<dd class="mt-1 text-sm text-ink-2">Docker: {t(`tools.${tools.docker.stages.engine}`)}</dd>
			<dd class="mt-1 text-sm text-ink-2">NVIDIA Container Toolkit: {t(`tools.${tools.docker.stages.toolkit}`)}</dd>
			<dd class="mt-1 text-sm text-ink-2">Rootless GPU: {t(`tools.${tools.docker.stages.gpu}`)}</dd>
		{/if}
		{#if tools.docker.retry_at}
			<dd class="mt-1 text-sm text-ink-2">{t('tools.retry', { time: date.format(tools.docker.retry_at * 1000) })}</dd>
		{/if}
	</div>
{/if}
