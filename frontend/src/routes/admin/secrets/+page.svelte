<script lang="ts">
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { t } from '$lib/i18n/ns/admin-system';
	import { t as tc } from '$lib/i18n/ns/common';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { page } from '$app/stores';
	import { auth } from '$lib/stores/auth';
	import { toast } from '$lib/stores/toast';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import { api as baseApi, ApiError } from '$lib/api/client';
	import { createAdminInventoryApi } from '$lib/api/adminInventoryScope';
	const api = createAdminInventoryApi(baseApi);
	import { onDestroy, untrack } from 'svelte';
	onDestroy(api.dispose);
	import { betaFeatures } from '$lib/stores/betaFeatures';
	import BetaFeatureGate from '$lib/components/ui/BetaFeatureGate.svelte';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';

	interface ProjectQuota {
		project_id: string;
		project_quotas: {
			secrets?: number;
			orders?: number;
			containers?: number;
			consumers?: number;
			cas?: number;
		};
	}

	let quotas = $state<ProjectQuota[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let error = $state('');
	let search = $state('');
	const view = createTableView<ProjectQuota>({
		rows: () => quotas,
		search: () => search,
		searchable: (q) => [q.project_id, q.project_quotas.secrets ?? -1, q.project_quotas.orders ?? -1, q.project_quotas.containers ?? -1].map(String),
		locale: intlLocale,
		columns: () => [
			{ key: 'project', label: t('secrets.projectId'), value: (q) => q.project_id },
			{ key: 'secrets', label: t('secrets.secrets'), value: (q) => q.project_quotas.secrets ?? -1 },
			{ key: 'orders', label: t('secrets.orders'), value: (q) => q.project_quotas.orders ?? -1 },
			{ key: 'containers', label: t('secrets.containers'), value: (q) => q.project_quotas.containers ?? -1 },
		],
	});

	// 쿼터 설정 모달
	let showSetQuota = $state(false);
	let editProjectId = $state('');
	let editSecrets = $state<number | null>(null);
	let editOrders = $state<number | null>(null);
	let editContainers = $state<number | null>(null);
	let submitting = $state(false);
	let resettingProjects = $state<Record<string, boolean>>({});
	const keyManagerEnabled = $derived(
		$betaFeatures.keyManager || ($page.data.mockup?.active === true && $page.data.mockup.profile === 'admin'),
	);

	function clearKeyManagerState() {
		quotas = [];
		error = '';
	}


	async function fetchQuotas() {
		if (!keyManagerEnabled) {
			clearKeyManagerState();
			loading = false;
			return;
		}
		try {
			quotas = await api.get<ProjectQuota[]>('/api/v1/admin/key-manager/project-quotas', $auth.token ?? undefined, $auth.projectId ?? undefined);
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? (e.message || t('secrets.loadFailed', { status: e.status })) : t('secrets.serverError');
		} finally {
			loading = false;
		}
	}

	async function forceRefresh() {
		refreshing = true;
		try { await fetchQuotas(); }
		finally { refreshing = false; }
	}

	const ar = createAutoRefresh(() => fetchQuotas(), {
		storageKey: 'admin-key-manager',
		defaultActive: false,
		defaultInterval: 60,
	});

	$effect(() => {
		const token = $auth.token;
		if (!keyManagerEnabled) {
			clearKeyManagerState();
			loading = false;
			return;
		}
		if (!token) return;
		untrack(() => fetchQuotas());
	});

	function openEdit(q: ProjectQuota) {
		if (!keyManagerEnabled) return;
		editProjectId = q.project_id;
		editSecrets = q.project_quotas.secrets ?? null;
		editOrders = q.project_quotas.orders ?? null;
		editContainers = q.project_quotas.containers ?? null;
		showSetQuota = true;
	}

	async function handleSetQuota() {
		if (!keyManagerEnabled) return;
		submitting = true;
		const body: Record<string, number> = {};
		if (editSecrets !== null) body.secrets = editSecrets;
		if (editOrders !== null) body.orders = editOrders;
		if (editContainers !== null) body.containers = editContainers;
		try {
			await api.put(`/api/v1/admin/key-manager/project-quotas/${encodeURIComponent(editProjectId)}`, body, $auth.token ?? undefined, $auth.projectId ?? undefined);
			toast.success(t('secrets.setSuccess'));
			showSetQuota = false;
			await fetchQuotas();
		} catch (e) {
			if (!api.isCurrent()) return;
			toast.error(t('secrets.setFailed', { message: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			submitting = false;
		}
	}

	async function handleResetQuota(projectId: string) {
		if (!keyManagerEnabled) return;
		resettingProjects[projectId] = true;
		try {
			await api.delete(`/api/v1/admin/key-manager/project-quotas/${encodeURIComponent(projectId)}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			toast.success(t('secrets.resetSuccess'));
			await fetchQuotas();
		} catch (e) {
			if (!api.isCurrent()) return;
			toast.error(t('secrets.resetFailed', { message: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			delete resettingProjects[projectId];
		}
	}

	type FieldEntry = [string, number | null, (v: number | null) => void];

	const quotaFields = $derived<FieldEntry[]>([
		[t('secrets.secretField'), editSecrets, (v) => { editSecrets = v; }],
		[t('secrets.orderField'), editOrders, (v) => { editOrders = v; }],
		[t('secrets.containerField'), editContainers, (v) => { editContainers = v; }],
	]);
</script>

{#if !keyManagerEnabled}
	<PageShell>
		<BetaFeatureGate title={t('secrets.betaTitle')} />
	</PageShell>
{:else}
<FormModal
	bind:open={showSetQuota}
	title={t('secrets.dialogTitle')}
	submitLabel={t('secrets.save')}
	submitting={submitting}
	onSubmit={handleSetQuota}
	onClose={() => { showSetQuota = false; }}
>
	{#snippet actions()}
		<Button variant="secondary" onclick={() => { showSetQuota = false; }} disabled={submitting}>{tc('actions.cancel')}</Button>
		<Button variant="primary" onclick={handleSetQuota} disabled={submitting}>
			{#if submitting}
				<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{t('secrets.saving')}</span></span>
			{:else}{t('secrets.save')}{/if}
		</Button>
	{/snippet}
	<div class="space-y-4">
		<div class="text-xs text-ink-2 font-mono">{editProjectId}</div>
		<p class="text-xs text-ink-2">{t('secrets.quotaHelp')}</p>
		{#each quotaFields as [label, val, setter]}
			<div>
				<label class="block text-sm text-ink-2 mb-1" for="field-page-155">{label}</label>
				<input id="field-page-155"
					type="number"
					value={val ?? ''}
					oninput={(e) => setter(e.currentTarget.value ? Number(e.currentTarget.value) : null)}
					class="w-full bg-surface-selected border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0"
					placeholder={t('secrets.unlimitedPlaceholder')}
				/>
			</div>
		{/each}
	</div>
</FormModal>

{#snippet quotaState()}
	{#if error}
<div class="bg-red-900/40 border border-red-700 text-red-300 rounded-lg px-4 py-3 text-sm mb-4">{error}</div>
	{:else if loading}
		<LoadingState variant="surface" />
	{:else}
		<div class="text-center py-16 text-ink-2" data-tour="admin-key-manager-ready">
			<div class="text-4xl mb-3">📊</div>
			<p class="text-sm">{quotas.length ? tc('table.noMatches') : t('secrets.empty')}</p>
		</div>
	{/if}
{/snippet}

<PageShell>
	<div data-tour="admin-key-manager-header">
	<PageHeader breadcrumb={t('secrets.breadcrumb')} title={t('secrets.title')}>
		{#snippet actions()}
			<TutorialStartButton tour="admin-key-manager" compactOnMobile />
			<AutoRefreshControl
				bind:active={ar.active}
				bind:intervalSeconds={ar.intervalSeconds}
				intervalOptions={ar.intervalOptions}
				refreshing={refreshing}
				onManualRefresh={forceRefresh}
			/>
		{/snippet}
	</PageHeader>
	</div>

	{#if error && view.rows.length}{@render quotaState()}{/if}

	<div data-tour="admin-key-manager-table">
	<div class="mb-4 space-y-3">
		<RegexSearch id="admin-secrets-search" bind:value={search} label={tc('table.search')} />
		<TableViewControls {view} class={view.rows.length ? 'lg:hidden' : ''} />
	</div>
		<div data-tour={view.rows.length ? 'admin-key-manager-ready' : undefined}>
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as q, index (q.project_id)}
					<CompactResourceCard>
						<div><span class="text-xs text-ink-2">{t('secrets.projectId')}</span><p class="font-mono font-medium">{q.project_id}</p></div>
						<dl>
							<div><dt>{t('secrets.secrets')}</dt><dd>{q.project_quotas.secrets ?? -1}</dd></div>
							<div><dt>{t('secrets.orders')}</dt><dd>{q.project_quotas.orders ?? -1}</dd></div>
							<div><dt>{t('secrets.containers')}</dt><dd>{q.project_quotas.containers ?? -1}</dd></div>
						</dl>
						{#snippet actions()}
							<div class="flex flex-wrap gap-2" data-tour={index === 0 ? 'admin-key-manager-actions' : undefined}>
								<Button variant="secondary" size="sm" onclick={() => openEdit(q)}>{t('secrets.configure')}</Button>
								<Button variant="subtle" size="sm" onclick={() => handleResetQuota(q.project_id)} disabled={resettingProjects[q.project_id]}>
									{#if resettingProjects[q.project_id]}
										<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{t('secrets.resetting')}</span></span>
									{:else}{t('secrets.reset')}{/if}
								</Button>
							</div>
						{/snippet}
					</CompactResourceCard>
				{/each}
				{#if !view.rows.length}{@render quotaState()}{/if}
			{/snippet}
			<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead>
					<tr class="text-left text-ink-2 border-b border-line-2">
						<TableColumnHeader {view} columnKey="project" />
						<TableColumnHeader {view} columnKey="secrets" />
						<TableColumnHeader {view} columnKey="orders" />
						<TableColumnHeader {view} columnKey="containers" />
						<th class="pb-3 font-medium">{t('secrets.action')}</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-line">
					{#if !view.rows.length}<TablePlaceholderRow colspan={5}>{@render quotaState()}</TablePlaceholderRow>{/if}
					{#each view.rows as q, index (q.project_id)}
						<tr class="hover:bg-surface-sunken/30" in:rowEnter out:rowExit use:rowChanged={q}>
							<td class="py-3 pr-4 font-mono text-xs text-ink-2">{q.project_id}</td>
							<td class="py-3 pr-4 text-ink-2">{q.project_quotas.secrets ?? -1}</td>
							<td class="py-3 pr-4 text-ink-2">{q.project_quotas.orders ?? -1}</td>
							<td class="py-3 pr-4 text-ink-2">{q.project_quotas.containers ?? -1}</td>
							<td class="py-3 flex gap-3" data-tour={index === 0 ? 'admin-key-manager-actions' : undefined}>
								<button onclick={() => openEdit(q)} class="text-xs text-warm-text hover:text-warm-text-hover">{t('secrets.configure')}</button>
								<button onclick={() => handleResetQuota(q.project_id)} disabled={resettingProjects[q.project_id]} class="text-xs text-ink-2 hover:text-ink-1">
									{#if resettingProjects[q.project_id]}
										<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" /><span>{t('secrets.resetting')}</span></span>
									{:else}{t('secrets.reset')}{/if}
								</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
			</div>
		</ResponsiveTable>
		</div>
	</div>
</PageShell>
{/if}
