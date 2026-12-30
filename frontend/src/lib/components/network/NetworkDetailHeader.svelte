<script lang="ts">
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import { useNetworkDetailController } from '$lib/stores/networkDetailController.svelte';
	import { siteConfig } from '$lib/config/site';
	import { t } from '$lib/i18n/ns/instance-traffic';
	import type { AutoRefreshController } from '$lib/utils/autoRefresh.svelte';

	interface Props {
		onClose?: () => void;
		/** The project's own page of this network's traffic; absent on the administrator's pages. */
		trafficHref?: string;
		ar: AutoRefreshController;
	}

	let { onClose, ar, trafficHref }: Props = $props();
	const s = useNetworkDetailController();
</script>

<div class="flex items-center justify-between px-5 py-4 border-b border-line flex-shrink-0">
	<h2 class="text-sm font-semibold text-ink-0 truncate">{s.network?.name || ''}</h2>
	<div class="flex items-center gap-2 ml-3 flex-shrink-0">
		{#if trafficHref && $siteConfig.services?.network_traffic}<a class="text-xs text-accent hover:underline whitespace-nowrap" href={trafficHref}>{t('link.open')}</a>{/if}
		<AutoRefreshControl
			bind:active={ar.active}
			bind:intervalSeconds={ar.intervalSeconds}
			intervalOptions={ar.intervalOptions}
			refreshing={s.loading}
			onManualRefresh={ar.refresh}
		/>
		<!-- 닫기 버튼은 SlidePanel 이 제공한다(`[data-slide-panel-close]`) -->
	</div>
</div>
