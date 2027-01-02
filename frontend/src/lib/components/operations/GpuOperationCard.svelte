<script lang="ts">
	import { Button } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-operations';
	import { gpuOperations, type GpuOperation } from '$lib/stores/gpuOperations.svelte';
	import { copyText } from '$lib/utils/clipboard';
	import { operationView } from '$lib/utils/gpuOperationView';
	import OperationCard from './OperationCard.svelte';

	let { entry, now, folded, ontoggle }: { entry: GpuOperation; now: number; folded: boolean; ontoggle: () => void } = $props();
	const view = $derived(operationView(entry, now));
	const vpn = $derived(entry.kind === 'booking' && entry.vpnRequired && entry.state === 'done');
	const href = $derived.by(() => {
		const page = '/dashboard/compute/gpu-reservations';
		if (entry.state === 'gone') return null;
		if (entry.kind !== 'booking') return `${page}?tab=manage&resident=${encodeURIComponent(entry.id)}`;
		return vpn ? `${page}?tab=vpn` : `${page}?booking=${encodeURIComponent(entry.id)}`;
	});
	let copied = $state<boolean | null>(null);
	async function copy(): Promise<void> {
		if (entry.command) copied = await copyText(entry.command);
	}
</script>

<OperationCard title={view.title} name={entry.name} headline={view.headline} tone={view.tone} active={view.active} state={entry.state}
	steps={entry.state === 'gone' ? null : { position: view.position, total: view.total }} positionText={t('dock.position', { current: view.position, total: view.total })} elapsed={entry.state === 'scheduled' || entry.state === 'gone' ? null : view.elapsed} message={view.message} hint={view.action}
	{folded} {ontoggle} foldLabel={t('dock.collapse')} unfoldLabel={t('dock.expand')} ondismiss={() => gpuOperations.dismiss(entry.id)} dismissLabel={t('dock.dismiss')}
	onretry={!entry.readable && entry.finishedAt === null ? () => gpuOperations.refresh() : undefined} retryLabel={t('dock.retry')}
	{href} hrefLabel={vpn ? t('dock.openVpn') : t('dock.open')}>
	{#if entry.state === 'done' && entry.command}
		<div class="mt-2 flex items-start gap-2 rounded-md border border-line bg-surface-sunken p-2">
			<code class="min-w-0 flex-1 select-all break-all text-xs">{entry.command}</code>
			<Button variant="secondary" size="sm" onclick={() => void copy()}>{t('dock.copy')}</Button>
		</div>
		<p class="min-h-4 text-xs text-ink-2" role="status">{#if copied !== null}{copied ? t('dock.copied') : t('dock.copyFailed')}{/if}</p>
	{/if}
</OperationCard>
