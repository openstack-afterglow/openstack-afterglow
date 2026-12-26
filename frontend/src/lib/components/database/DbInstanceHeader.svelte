<script lang="ts">
	import { t as tr } from '$lib/i18n/ns/database';
	import { useDbInstanceDetailController } from '$lib/stores/dbInstanceDetailController.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import { beginExperienceAction } from '$lib/utils/experience';

	interface Props {
		onClose?: () => void;
	}

	let { onClose }: Props = $props();

	const s = useDbInstanceDetailController();

	const statusColor: Record<string, string> = {
		ACTIVE: 'text-green-400',
		BUILD: 'text-yellow-400',
		ERROR: 'text-red-400',
		SHUTDOWN: 'text-ink-2',
	};
	const statusLabel: Record<string, string> = { SHUTDOWN: tr('state.deletingShort') };
</script>

<div class="flex flex-wrap items-start justify-between gap-3">
	<div class="min-w-0 flex-1 basis-40">
		{#if s.instance}
			<h1 class="break-words text-xl font-bold text-ink-0">{s.instance?.name ?? ''}</h1>
			<span class="text-xs font-medium {statusColor[s.instance?.status ?? ''] ?? 'text-ink-2'}">
				{statusLabel[s.instance?.status ?? ''] ?? s.instance?.status ?? ''}
			</span>
		{/if}
	</div>
	<div class="flex min-w-0 max-w-full flex-wrap items-center gap-2">
		<AutoRefreshControl
			bind:active={s.ar.active}
			bind:intervalSeconds={s.ar.intervalSeconds}
			intervalOptions={s.ar.intervalOptions}
			refreshing={s.loading}
			onManualRefresh={() => s.refresh(beginExperienceAction('database', 'refresh', 'resource.detail'))}
		/>

		<!-- 닫기 버튼은 SlidePanel 이 제공한다(`[data-slide-panel-close]`) -->
	</div>
</div>
