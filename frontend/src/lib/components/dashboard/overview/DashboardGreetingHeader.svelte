<script lang="ts">
	import { t } from '$lib/i18n/ns/dashboard-home';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import RichText from '$lib/i18n/RichText.svelte';
	import type { AutoRefreshController } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';

	let {
		username,
		projectName,
		ar,
		refreshing,
		onForceRefresh,
		syncStatus,
		lastSuccessfulSyncAt,
	}: {
		username: string;
		projectName: string;
		ar: AutoRefreshController;
		refreshing: boolean;
		onForceRefresh: () => void;
		syncStatus: 'waiting' | 'partial' | 'complete';
		lastSuccessfulSyncAt: number | null;
	} = $props();

	function formatSyncTime(timestamp: number | null): string {
		if (timestamp === null) return '--:--:--';
		return new Intl.DateTimeFormat(intlLocale(), {
			hour: '2-digit',
			minute: '2-digit',
			second: '2-digit',
			hour12: false,
		}).format(new Date(timestamp));
	}

	const syncLabel = $derived(
		syncStatus === 'waiting'
			? t('greeting.waiting')
			: t(syncStatus === 'partial' ? 'greeting.partial' : 'greeting.complete', { time: formatSyncTime(lastSuccessfulSyncAt) }),
	);
</script>

{#snippet userName(text: string)}<span>{text}</span>{/snippet}

<div class="dashboard-greeting flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
	<div class="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
		<h1 class="m-0 min-w-0 break-words text-xl font-semibold leading-7 text-ink-0"><RichText segments={t.rich('greeting.hello', { username })} tags={{ user: userName }} /></h1>
		<div class="text-[var(--color-ink-2)] text-[13px] break-words">
			{projectName} · {syncLabel}
		</div>
	</div>
	<AutoRefreshControl
		bind:active={ar.active}
		bind:intervalSeconds={ar.intervalSeconds}
		intervalOptions={ar.intervalOptions}
		{refreshing}
		onManualRefresh={onForceRefresh}
	/>
</div>
