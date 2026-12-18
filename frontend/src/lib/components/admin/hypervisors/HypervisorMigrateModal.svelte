<script lang="ts">
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/admin-compute';
	import RichText from '$lib/i18n/RichText.svelte';
	import { toast } from '$lib/stores/toast';

	let {
		open = $bindable(false),
		serverId,
		serverName,
		type,
		onMigrated,
	}: {
		open?: boolean;
		serverId: string;
		serverName: string;
		type: 'live' | 'cold';
		onMigrated: () => void;
	} = $props();

	let hosts = $state<{ name: string; cpu_model?: string | null }[]>([]);
	let selectedHost = $state('');
	let loading = $state(false);
	let error = $state('');

	$effect(() => {
		if (open) {
			selectedHost = '';
			error = '';
			hosts = [];
			fetchHosts();
		}
	});

	// 라이브: server_id 전달 + CPU 모델 필터(기본). 콜드: CPU 필터 없이 전체(소스 제외)
	async function fetchHosts() {
		try {
			const params = new URLSearchParams({ server_id: serverId });
			if (type === 'cold') params.set('cpu_filter', 'false');
			hosts = await api.get<{ name: string; cpu_model?: string | null }[]>(
				`/api/v1/admin/compute-hosts?${params.toString()}`,
				$auth.token ?? undefined,
				$auth.projectId ?? undefined,
			);
		} catch {
			hosts = [];
		}
	}

	// 라이브 마이그레이션 CPU 호환 힌트
	const cpuModelHint = $derived(
		type === 'cold'
			? t('hypervisors.migrate.allHostsHint')
			: hosts.length > 0 && hosts[0].cpu_model
				? t('hypervisors.migrate.compatibleHostsHint', { model: hosts[0].cpu_model })
				: null
	);

	async function doMigrate() {
		loading = true;
		error = '';
		try {
			if (type === 'live') {
				const outcome = await api.post<{ mode?: 'live' | 'cold'; host?: string | null }>(
					`/api/v1/admin/instances/${serverId}/live-migrate`,
					{ host: selectedHost || null, block_migration: 'auto' },
					$auth.token ?? undefined,
					$auth.projectId ?? undefined,
				);
				if (outcome?.mode === 'cold') toast.warning(t('hypervisors.migrate.coldFallback', { host: outcome.host ?? '-' }), 8000);
			} else {
				await api.post(
					`/api/v1/admin/instances/${serverId}/cold-migrate`,
					{ host: selectedHost || null },
					$auth.token ?? undefined,
					$auth.projectId ?? undefined,
				);
			}
			open = false;
			onMigrated();
		} catch (e) {
			error = e instanceof ApiError ? e.message : t('hypervisors.migrate.failed');
		} finally {
			loading = false;
		}
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }}
	class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
	role="dialog" aria-modal="true"
	onclick={(event) => { if (event.target === event.currentTarget) (() => { open = false; })(); }}
	tabindex="-1"
>
	<div class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]">
		<h2 class="text-lg font-semibold text-ink-0 mb-1">{t(type === 'live' ? 'hypervisors.action.liveMigrate' : 'hypervisors.action.coldMigrate')}</h2>
		<p class="text-xs text-ink-2 mb-1"><span class="text-ink-2">{serverName}</span></p>
		<p class="text-xs text-ink-2 mb-5">{t(type === 'live' ? 'hypervisors.migrate.liveHelp' : 'hypervisors.migrate.coldHelp')}</p>
		{#if error}
			<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>
		{/if}
		<div>
			<div class="flex items-baseline justify-between mb-1.5">
				{#snippet automaticHint(text: string)}<span class="text-ink-2">{text}</span>{/snippet}
				<label class="text-xs text-ink-2 uppercase tracking-wide" for="field-hypervisormigratemodal-102"><RichText segments={t.rich('hypervisors.migrate.targetHost')} tags={{ automaticHint }} /></label>
				{#if cpuModelHint}
					<span class="text-xs text-ink-2">{cpuModelHint}</span>
				{/if}
			</div>
			<select id="field-hypervisormigratemodal-102" bind:value={selectedHost} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm">
				<option value="">{t('hypervisors.migrate.autoSelect')}</option>
				{#each hosts as h}
					<option value={h.name}>{h.name}</option>
				{/each}
			</select>
		</div>
		<div class="flex justify-end gap-3 mt-6">
			<button onclick={() => { open = false; }} class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg">{t('hypervisors.cancel')}</button>
			<button onclick={doMigrate} disabled={loading} class="px-4 py-2 bg-cyan-700 hover:bg-cyan-600 text-ink-0 text-sm font-medium rounded-lg disabled:opacity-30">
				{#if loading}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{t(loading ? 'hypervisors.migrate.pending' : 'hypervisors.migrate.action')}
			</button>
		</div>
	</div>
</div>
