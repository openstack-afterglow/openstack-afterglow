<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { copyText } from '$lib/utils/clipboard';

	let { command, label }: { command: string; label: string } = $props();
	let copied = $state<boolean | null>(null);
	$effect(() => {
		void command;
		copied = null;
	});
</script>

<div class="min-w-0 space-y-2">
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<pre class="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-surface-base p-3 font-mono text-xs text-ink-1 [overflow-wrap:anywhere]" role="region" aria-label={label} tabindex="0">{command}</pre>
	<div class="flex flex-wrap items-center gap-3">
		<Button type="button" variant="secondary" size="sm" ariaLabel={`${t('copy')}: ${label}`} onclick={async () => { copied = await copyText(command); }}>{t('copy')}</Button>
		<span role="status" class="text-sm text-ink-2">{copied === null ? '' : copied ? tr('management.copied') : tr('management.copyFailed')}</span>
	</div>
</div>
