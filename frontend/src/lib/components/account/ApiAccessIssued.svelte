<script lang="ts">
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { t } from '$lib/i18n/ns/account';
	import type { IssuedAccess } from '$lib/stores/apiAccessController.svelte';
	import type { ApiEndpoints } from '$lib/types/apiAccess';
	import { accessKeyFiles, applicationFiles, type ApiAccessFile } from '$lib/utils/apiAccessFiles';
	import { downloadBlobAs } from '$lib/utils/downloadBlob';

	let { issued, endpoints, onclose }: { issued: IssuedAccess; endpoints: ApiEndpoints; onclose: () => void } = $props();
	const application = $derived(issued.kind === 'application');
	const values = $derived(issued.kind === 'application'
		? [{ id: 'id', label: t('apiAccess.issued.id'), value: issued.row.id }, { id: 'secret', label: t('apiAccess.issued.secret'), value: issued.row.secret }]
		: [{ id: 'id', label: t('apiAccess.key.access'), value: issued.row.access }, { id: 'secret', label: t('apiAccess.issued.secretKey'), value: issued.row.secret }]);
	const files = $derived(issued.kind === 'application'
		? applicationFiles(endpoints, issued.row.id, issued.row.secret)
		: accessKeyFiles(endpoints, issued.row.access, issued.row.secret));
	let notice = $state<{ failed: boolean; text: string } | null>(null);
	let active = true;
	$effect(() => () => { active = false; });

	async function copy(label: string, value: string) {
		try {
			await navigator.clipboard.writeText(value);
			if (active) notice = { failed: false, text: t('apiAccess.issued.copied', { label }) };
		} catch {
			if (active) notice = { failed: true, text: t('apiAccess.issued.copyFailed') };
		}
	}
	const save = (file: ApiAccessFile) => downloadBlobAs(new Blob([file.content], { type: 'text/plain;charset=utf-8' }), file.name);
</script>

<div class="space-y-4" data-tour="api-access-issued">
	<Alert tone="warning">{t('apiAccess.issued.once')}</Alert>
	<dl class="space-y-3 text-sm">
		{#each values as item (item.id)}
			<div>
				<dt class="text-ink-2">{item.label}</dt>
				<dd class="mt-1 flex flex-wrap items-center gap-2">
					<code class="min-w-0 flex-1 select-all break-all rounded-md border border-line-2 bg-surface-sunken px-3 py-2 font-mono text-xs text-ink-0">{item.value}</code>
					<Button variant="secondary" size="sm" onclick={() => copy(item.label, item.value)}>{t('apiAccess.issued.copy', { label: item.label })}</Button>
				</dd>
			</div>
		{/each}
	</dl>
	{#if notice}<p role={notice.failed ? 'alert' : 'status'} class="text-sm {notice.failed ? 'text-state-danger-text' : 'text-ink-1'}">{notice.text}</p>{/if}
	{#if files.length}
		<div class="space-y-2 text-sm text-ink-2">
			<div class="flex flex-wrap gap-2">
				{#each files as file (file.name)}<Button variant="secondary" size="sm" onclick={() => save(file)}>{t('apiAccess.issued.download', { file: file.name })}</Button>{/each}
			</div>
			<p>{t(application ? 'apiAccess.issued.useClouds' : 'apiAccess.issued.useAws')}</p>
			<p>{t('apiAccess.issued.fileWarning')}</p>
		</div>
	{:else}
		<Alert tone="info">{t(application ? 'apiAccess.issued.noAuthUrl' : 'apiAccess.issued.noS3Url')}</Alert>
	{/if}
	<div class="flex justify-end"><Button onclick={onclose} dataTour="api-access-issued-done">{t('apiAccess.issued.done')}</Button></div>
</div>
