<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-external';
	import { t as tr } from '$lib/i18n/ns/gpu-resident';
	import { copyText } from '$lib/utils/clipboard';

	/** `collapsed`: a long command is copied first and read on demand. It is never cut off in a small scroll box. */
	let { command, label, collapsed = false }: { command: string; label: string; collapsed?: boolean } = $props();
	let copied = $state<boolean | null>(null);
	$effect(() => {
		void command;
		copied = null;
	});
</script>

{#snippet text()}
	<pre class="whitespace-pre-wrap rounded-lg border border-line bg-surface-sunken p-3 font-mono text-xs leading-relaxed text-ink-1 [overflow-wrap:anywhere]" role="group" aria-label={label}>{command}</pre>
{/snippet}

<div class="min-w-0 space-y-2">
	{#if !collapsed}{@render text()}{/if}
	<div class="flex flex-wrap items-center gap-3">
		<Button type="button" variant="secondary" size="sm" ariaLabel={`${t('copy')}: ${label}`} onclick={async () => { copied = await copyText(command); }}>{t('copy')}</Button>
		<span role="status" class="text-sm text-ink-2">{copied === null ? '' : copied ? tr('management.copied') : tr('management.copyFailed')}</span>
	</div>
	{#if collapsed}
		<details>
			<summary class="flex min-h-11 w-fit cursor-pointer items-center gap-2 text-sm font-medium text-accent before:content-['▸'] [[open]>&]:before:content-['▾']">{t('setup.show')}</summary>
			{@render text()}
		</details>
	{/if}
</div>
