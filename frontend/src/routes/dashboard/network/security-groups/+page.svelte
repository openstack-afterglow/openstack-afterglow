<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { t as tl } from '$lib/i18n/ns/common';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { api, ApiError } from '$lib/api/client';
	import { Card, ContentSlot } from '$lib/components/ui';
	import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
	import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import QuotaBar from '$lib/components/ui/QuotaBar.svelte';
	import BulkSelectionOverlay from '$lib/components/ui/BulkSelectionOverlay.svelte';
	import type { SecurityGroup, SecurityGroupInstance, SecurityGroupQuota, SecurityGroupRule, SecurityGroupRuleDraft } from '$lib/types/securityGroup';
	import SecurityGroupList from '$lib/components/dashboard/network/security-groups/SecurityGroupList.svelte';
	import SecurityGroupRulesPanel from '$lib/components/dashboard/network/security-groups/SecurityGroupRulesPanel.svelte';
	import SecurityGroupCreateModal from '$lib/components/dashboard/network/security-groups/SecurityGroupCreateModal.svelte';
	import { toast } from '$lib/stores/toast';
	import { createResourceSelection } from '$lib/utils/resourceSelection.svelte';
	import { executeBulkMutations, partitionBulkIds } from '$lib/utils/bulkActions';
	import { t } from '$lib/i18n/ns/network-pages';
	import { createTableView, type TableColumn, type TableViewState } from '$lib/utils/tableView.svelte';
	import { t as tr } from '$lib/i18n/ns/network-resources';
	import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';

	function emptyRule(): SecurityGroupRuleDraft {
		return { direction: 'ingress', protocol: '', port_range_min: '', port_range_max: '', remote_ip_prefix: '', remote_group_id: '', ethertype: 'IPv4' };
	}

	let securityGroups = $state<SecurityGroup[]>([]);
	const quotaKeys = ['security_group', 'security_group_rule'] as const;
	let quota = $state<SecurityGroupQuota | null>(null);
	let quotaError = $state('');
	let instances = $state<SecurityGroupInstance[]>([]);
	let instancesError = $state('');
	let instancesLoading = $state(false);
	let instancesSettled = $state(false);
	let groupsBusy = $state(false);
	let quotaBusy = $state(false);
	let loading = $state(true);

	let selection = createResourceSelection();
	let busy = $state(false);
	let sgError = $state('');
	let showSgModal = $state(false);
	let selectedSg = $state<string | null>(null);
	const ruleViewState = $state<TableViewState>({ sort: null, filters: {} });
	let addRuleOpen = $state(false);
	let originalRuleId = $state<string | null>(null);
	let originalRuleRemoved = $state(false);
	let targetType = $state<'cidr' | 'group'>('cidr');
	let ruleForm = $state<SecurityGroupRuleDraft>(emptyRule());
	let sgCreating = $state(false);
	let sgCreateError = $state('');
	let lastCreated = $state<string | null>(null);
	let projectGeneration = 0;
	let groupRequest = 0;
	let quotaRequest = 0;
	let instanceRequest = 0;
	let search = $state('');
	const columns = (): TableColumn<SecurityGroup>[] => [
		{ key: 'name', label: tr('network.labels.name'), value: row => row.name },
		{ key: 'description', label: t('securityGroupCreate.description'), value: row => row.description },
		{ key: 'rules', label: t('securityGroupRules.rulesLabel'), value: row => row.rules.length },
	];
	const view = createTableView({ rows: () => securityGroups, columns, search: () => search, searchable: row => [row.id, row.name, row.description ?? ''] });
	// The default group and Waygate-owned groups cannot be deleted here.
	const visibleSelectableIds = $derived(new Set(view.rows.filter(row => row.name !== 'default' && !row.waygate_managed).map(row => row.id)));
	$effect(() => { const ids = visibleSelectableIds; untrack(() => selection.retain(ids)); });

	let selectableIds = $derived(new Set(securityGroups.filter((group) => group.name !== 'default' && !group.waygate_managed).map((group) => group.id)));
	let curSg = $derived(securityGroups.find((group) => group.id === selectedSg) ?? null);
	let canCreateGroup = $derived(quota !== null && (quota.security_group.limit < 0 || quota.security_group.in_use < quota.security_group.limit));
	let canCreateRule = $derived(quota !== null && (quota.security_group_rule.limit < 0 || quota.security_group_rule.in_use < quota.security_group_rule.limit));
	let canSaveRule = $derived(quota !== null && (quota.security_group_rule.limit < 0 || quota.security_group_rule.in_use - (originalRuleId && !originalRuleRemoved ? 1 : 0) < quota.security_group_rule.limit));

	function mutationMessage(e: unknown): string {
		if (e instanceof ApiError && e.code === 'waygate_managed_resource') return t('securityGroups.waygateManagedNote');
		return e instanceof ApiError ? e.message : String(e);
	}
	function waygateManaged(sgId: string): boolean {
		return !!securityGroups.find((group) => group.id === sgId)?.waygate_managed;
	}

	async function fetchSecurityGroups(opts?: { refresh?: boolean }) {
		const project = $auth.projectId;
		const generation = projectGeneration;
		const request = ++groupRequest;
		groupsBusy = true;
		try {
			const groups = await api.get<SecurityGroup[]>('/api/v1/security-groups', $auth.token ?? undefined, project ?? undefined, opts);
			if (generation !== projectGeneration || request !== groupRequest) return;
			securityGroups = groups;
			sgError = '';
			if (selection.count > 0) selection.retain(groups.map((group) => group.id));
			if (!selectedSg && groups.length > 0 && window.matchMedia('(min-width: 768px)').matches) selectedSg = groups[0].id;
		} catch (e) {
			if (generation === projectGeneration && request === groupRequest) sgError = e instanceof ApiError ? t('securityGroups.loadStatusFailed', { status: e.status, message: e.message }) : t('securityGroups.loadFailed');
		} finally {
			if (generation === projectGeneration && request === groupRequest) { loading = false; groupsBusy = false; }
		}
	}

	async function fetchQuota(opts?: { refresh?: boolean }) {
		const project = $auth.projectId;
		const generation = projectGeneration;
		const request = ++quotaRequest;
		quotaBusy = true;
		try {
			const result = await api.get<SecurityGroupQuota>('/api/v1/security-groups/quota', $auth.token ?? undefined, project ?? undefined, ...(opts ? [opts] : []));
			if (generation !== projectGeneration || request !== quotaRequest) return;
			quota = result;
			quotaError = '';
		} catch (e) {
			if (generation !== projectGeneration || request !== quotaRequest) return;
			quotaError = e instanceof ApiError ? e.message : t('securityGroups.quotaLoadFailed');
		} finally {
			if (generation === projectGeneration && request === quotaRequest) quotaBusy = false;
		}
	}

	async function fetchInstances(sgId: string, opts?: { refresh?: boolean }) {
		const project = $auth.projectId;
		const generation = projectGeneration;
		const request = ++instanceRequest;
		instancesError = '';
		instancesLoading = true;
		try {
			const result = await api.get<SecurityGroupInstance[]>(`/api/v1/security-groups/${sgId}/instances`, $auth.token ?? undefined, project ?? undefined, opts);
			if (generation === projectGeneration && request === instanceRequest && selectedSg === sgId) { instances = result; instancesSettled = true; }
		} catch (e) {
			if (generation === projectGeneration && request === instanceRequest && selectedSg === sgId) instancesError = e instanceof ApiError ? e.message : t('securityGroups.instancesLoadFailed');
		} finally {
			if (generation === projectGeneration && request === instanceRequest && selectedSg === sgId) instancesLoading = false;
		}
	}

	function refreshReads(opts?: { refresh?: boolean }, skipBusy = false) {
		const reads: Promise<void>[] = [];
		if (!$auth.projectId) return reads;
		if (!skipBusy || !groupsBusy) reads.push(fetchSecurityGroups(opts));
		if (!skipBusy || !quotaBusy) reads.push(fetchQuota(opts));
		if (curSg && (!skipBusy || !instancesLoading)) reads.push(fetchInstances(curSg.id, opts));
		return reads;
	}

	async function refreshResources(opts?: { refresh?: boolean }) {
		// Mutations can wait for acknowledgments; each reader still applies its own result.
		await Promise.allSettled(refreshReads(opts));
	}

	function forceRefresh() { refreshReads({ refresh: true }); }

	const ar = createAutoRefresh(() => { refreshReads(undefined, true); }, {
		storageKey: 'dashboard-network-sg',
		defaultActive: true,
		defaultInterval: 60,
		intervalOptions: [10, 15, 30, 60],
		invokeOnMount: false,
	});

	async function bulkDeleteGroups() {
		const snapshotIds = [...selection.ids];
		const { eligible, skipped } = partitionBulkIds(snapshotIds, selectableIds);
		if (eligible.length === 0) return;
		const message = skipped.length > 0
			? t('securityGroups.bulkDeleteConfirmSkipped', { count: eligible.length, skippedCount: skipped.length })
			: t('securityGroups.bulkDeleteConfirm', { count: eligible.length });
		if (!await confirmDialog(message)) return;
		const tokenSnapshot = $auth.token ?? undefined;
		const projectSnapshot = $auth.projectId ?? undefined;
		busy = true;
		try {
			const results = await executeBulkMutations(eligible, (id) => api.delete(`/api/v1/security-groups/${id}`, tokenSnapshot, projectSnapshot));
			const succeeded = results.filter((result) => result.ok).map((result) => result.id);
			if (projectSnapshot === ($auth.projectId ?? undefined)) {
				selection.remove(succeeded);
				if (selectedSg && succeeded.includes(selectedSg)) selectedSg = null;
			}
			if (succeeded.length > 0) toast.success(t('securityGroups.bulkDeleteSuccess', { count: succeeded.length }));
			const failedCount = results.length - succeeded.length;
			if (failedCount > 0) toast.error(t('securityGroups.bulkDeleteFailed', { count: failedCount }));
			if (skipped.length > 0) toast.warning(t('securityGroups.bulkDeleteSkipped', { count: skipped.length }));
			if (projectSnapshot === ($auth.projectId ?? undefined)) await refreshResources();
		} finally {
			busy = false;
		}
	}

	async function createSecurityGroup(form: { name: string; description: string }): Promise<boolean> {
		if (!form.name.trim() || !canCreateGroup) return false;
		sgCreating = true;
		sgCreateError = '';
		try {
			const created = await api.post<SecurityGroup>('/api/v1/security-groups', form, $auth.token ?? undefined, $auth.projectId ?? undefined);
			lastCreated = created.id;
			showSgModal = false;
			await refreshResources();
			return true;
		} catch (e) {
			sgCreateError = e instanceof ApiError ? mutationMessage(e) : t('securityGroups.createFailed');
			return false;
		} finally {
			sgCreating = false;
		}
	}

	async function deleteSecurityGroup(sgId: string, name: string) {
		if (waygateManaged(sgId) || !await confirmDialog(t('securityGroups.deleteConfirm', { name }))) return;
		try {
			await api.delete(`/api/v1/security-groups/${sgId}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			if (selectedSg === sgId) selectedSg = null;
			await refreshResources();
		} catch (e) {
			toast.error(t('securityGroups.deleteFailed', { message: mutationMessage(e) }));
		}
	}

	function startAddRule() {
		if (sgCreating || curSg?.waygate_managed) return;
		ruleForm = emptyRule();
		targetType = 'cidr';
		originalRuleId = null;
		originalRuleRemoved = false;
		sgCreateError = '';
		addRuleOpen = true;
	}

	function editRule(rule: SecurityGroupRule) {
		if (sgCreating || curSg?.waygate_managed) return;
		ruleForm = {
			direction: rule.direction,
			protocol: rule.protocol ?? '',
			port_range_min: rule.port_range_min?.toString() ?? '',
			port_range_max: rule.port_range_max?.toString() ?? '',
			remote_ip_prefix: rule.remote_ip_prefix ?? '',
			remote_group_id: rule.remote_group_id ?? '',
			ethertype: rule.ethertype,
		};
		targetType = rule.remote_group_id ? 'group' : 'cidr';
		originalRuleId = rule.id;
		originalRuleRemoved = false;
		sgCreateError = '';
		addRuleOpen = true;
	}

	function cancelAddRule() {
		addRuleOpen = false;
		originalRuleId = null;
		originalRuleRemoved = false;
		sgCreateError = '';
	}

	function validPort(value: string): boolean {
		return /^[0-9]+$/.test(value) && Number(value) >= 1 && Number(value) <= 65535;
	}

	function cidrVersion(value: string): 'IPv4' | 'IPv6' | null {
		const [address, prefix, ...extra] = value.split('/');
		if (extra.length > 0) return null;
		const ipv4 = (ip: string) => /^(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){3}$/.test(ip) && ip.split('.').every((part) => Number(part) <= 255);
		if (ipv4(address)) {
			if (prefix === undefined || (/^[0-9]+$/.test(prefix) && Number(prefix) <= 32)) return 'IPv4';
			if (ipv4(prefix)) {
				const mask = prefix.split('.').reduce((bits, part) => (bits << 8) | Number(part), 0) >>> 0;
				const inverse = ~mask >>> 0;
				if ((inverse & (inverse + 1)) === 0 || (mask & (mask + 1)) === 0) return 'IPv4';
			}
			return null;
		}
		if (!/^[0-9a-f:.]+$/i.test(address) || !address.includes(':') || (prefix !== undefined && (!/^[0-9]+$/.test(prefix) || Number(prefix) > 128))) return null;
		try { new URL(`http://[${address}]/`); return 'IPv6'; }
		catch { return null; }
	}

	async function saveSgRule(sgId: string) {
		if (sgCreating || waygateManaged(sgId)) return;
		if (!canSaveRule) { sgCreateError = t('securityGroups.ruleQuotaRequired'); return; }
		const original = securityGroups.find((group) => group.id === sgId)?.rules.find((rule) => rule.id === originalRuleId);
		const body: Record<string, unknown> = { direction: ruleForm.direction, ethertype: ruleForm.ethertype };
		if (ruleForm.protocol) body.protocol = ruleForm.protocol;
		if (ruleForm.protocol === 'tcp' || ruleForm.protocol === 'udp') {
			const min = ruleForm.port_range_min.trim();
			const max = ruleForm.port_range_max.trim();
			if ((min && !validPort(min)) || (max && (!validPort(max) || !min || Number(max) < Number(min)))) {
				sgCreateError = t('securityGroups.invalidPorts');
				return;
			}
			if (min) { body.port_range_min = Number(min); body.port_range_max = max ? Number(max) : Number(min); }
		} else if (original && ruleForm.protocol === original.protocol) {
			if (original.port_range_min !== null) body.port_range_min = original.port_range_min;
			if (original.port_range_max !== null) body.port_range_max = original.port_range_max;
		}
		if (ruleForm.remote_group_id && ruleForm.remote_ip_prefix.trim()) {
			sgCreateError = t('securityGroups.remoteTargetConflict');
			return;
		}
		if (targetType === 'group') {
			if (!ruleForm.remote_group_id || !securityGroups.some((group) => group.id === ruleForm.remote_group_id)) {
				sgCreateError = t('securityGroups.remoteGroupRequired');
				return;
			}
			body.remote_group_id = ruleForm.remote_group_id;
		} else {
			body.remote_ip_prefix = ruleForm.remote_ip_prefix.trim() || (ruleForm.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0');
			const version = cidrVersion(body.remote_ip_prefix as string);
			if (!version) { sgCreateError = t('securityGroups.invalidCidr'); return; }
			if (version !== ruleForm.ethertype) { sgCreateError = t('securityGroups.cidrVersionMismatch'); return; }
		}
		const editingRuleId = originalRuleId;
		const originalBody = original ? {
			direction: original.direction, ethertype: original.ethertype, protocol: original.protocol,
			port_range_min: original.port_range_min, port_range_max: original.port_range_max,
			remote_group_id: original.remote_group_id,
			remote_ip_prefix: original.remote_group_id ? null : original.remote_ip_prefix ?? (original.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0'),
		} : null;
		if (originalBody && !originalRuleRemoved && Object.entries(originalBody).every(([key, value]) => value === (body[key] ?? null))) {
			cancelAddRule();
			return;
		}
		const missing = !!editingRuleId && !originalRuleRemoved && !original;
		const token = $auth.token ?? undefined;
		const project = $auth.projectId ?? undefined;
		const generation = projectGeneration;
		let removed = originalRuleRemoved;
		const removeFirst = !!editingRuleId && !removed && !missing && !canCreateRule;
		let created = false;
		sgCreating = true;
		sgCreateError = '';
		try {
			if (removeFirst) {
				await api.delete(`/api/v1/security-groups/${sgId}/rules/${editingRuleId}`, token, project);
				removed = true;
				if (generation === projectGeneration && selectedSg === sgId) originalRuleRemoved = true;
			}
			await api.post(`/api/v1/security-groups/${sgId}/rules`, body, token, project);
			created = true;
			if (editingRuleId && !removed && !missing) await api.delete(`/api/v1/security-groups/${sgId}/rules/${editingRuleId}`, token, project);
			if (generation === projectGeneration) {
				if (selectedSg === sgId) cancelAddRule();
				await refreshResources({ refresh: true });
			}
		} catch (e) {
			if (removed && originalBody) {
				try {
					const restored = await api.post<SecurityGroupRule>(`/api/v1/security-groups/${sgId}/rules`, originalBody, token, project);
					removed = false;
					if (generation === projectGeneration && selectedSg === sgId) {
						originalRuleId = restored.id;
						originalRuleRemoved = false;
					}
				} catch { /* Report the lost-rule state below; never present a failed restore as success. */ }
			}
			const message = mutationMessage(e);
			const failure = editingRuleId
				? t(created ? 'securityGroups.removeReplacedRuleFailed' : removed ? 'securityGroups.replaceRuleFailed' : 'securityGroups.saveRuleFailed', { message })
				: e instanceof ApiError ? mutationMessage(e) : t('securityGroups.addRuleFailed');
			if (generation === projectGeneration) {
				if (created && selectedSg === sgId) cancelAddRule();
				if (removed || originalBody || created) await refreshResources({ refresh: true });
			}
			if (generation === projectGeneration && selectedSg === sgId) sgCreateError = failure;
			else toast.error(failure);
		} finally {
			sgCreating = false;
		}
	}

	async function deleteSgRule(sgId: string, ruleId: string): Promise<boolean> {
		if (waygateManaged(sgId)) return false;
		try {
			await api.delete(`/api/v1/security-groups/${sgId}/rules/${ruleId}`, $auth.token ?? undefined, $auth.projectId ?? undefined);
			if (originalRuleId === ruleId) cancelAddRule();
			await refreshResources();
			return true;
		} catch (e) {
			toast.error(t('securityGroups.deleteRuleFailed', { message: mutationMessage(e) }));
			return false;
		}
	}


	const viewOwner = $derived(sessionScopeKey($auth));
	$effect(() => {
		viewOwner;
		const pid = untrack(() => $auth.projectId);
		untrack(() => {
			projectGeneration++;
			groupRequest++;
			quotaRequest++;
			instanceRequest++;
			securityGroups = [];
			quota = null;
			quotaError = sgError = '';
			groupsBusy = quotaBusy = false;
			instances = [];
			selectedSg = null;
			selection.clear();
			search = ''; view.reset();
			cancelAddRule();
			loading = !!pid;
			if (pid) void refreshResources();
		});
	});

	$effect(() => {
		viewOwner;
		const pid = untrack(() => $auth.projectId);
		const id = selectedSg;
		untrack(() => {
			ruleViewState.sort = null;
			ruleViewState.filters = {};
			instanceRequest++;
			instances = [];
			instancesError = '';
			instancesLoading = instancesSettled = false;
			cancelAddRule();
			if (pid && id) void fetchInstances(id);
		});
	});
</script>

<PageShell class="bulk-selection-page">
	<PageHeader breadcrumb={t('securityGroups.breadcrumb')} title={t('securityGroups.title')}>
		{#snippet actions()}
			<AutoRefreshControl bind:active={ar.active} bind:intervalSeconds={ar.intervalSeconds} intervalOptions={ar.intervalOptions} refreshing={groupsBusy && quotaBusy} onManualRefresh={forceRefresh} />
			<TutorialStartButton tour="security-groups" compactOnMobile />
			<button type="button" data-tour="security-groups-create-open" onclick={() => { showSgModal = true; sgCreateError = ''; }} disabled={!canCreateGroup} title={!canCreateGroup ? t('securityGroups.quotaUnavailable') : undefined} class="bg-action-warm hover:bg-action-warm-hover text-action-on-warm text-sm px-4 py-2 rounded-lg transition-colors disabled:opacity-50">{t('securityGroups.create')}</button>
		{/snippet}
	</PageHeader>

	<div class="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-5" aria-label={t('securityGroups.projectQuota')}>
		{#each quotaKeys as key (key)}
			{@const label = key === 'security_group' ? t('securityGroups.groupQuota') : t('securityGroups.ruleQuota')}
			<Card padding="sm">
				<ContentSlot loading={!quota && quotaBusy} busy={quotaBusy} label={t('securityGroups.quotaLoading')} minBlockSize="2.75rem">
					{#if quota}<QuotaBar {label} used={quota[key].in_use} limit={quota[key].limit} size="sm" />{/if}
				</ContentSlot>
			</Card>
		{/each}
		{#if quotaError}<p role="alert" class="text-sm text-ink-2 sm:col-span-2">{t('securityGroups.quotaError', { message: quotaError })}</p>{/if}
	</div>
	<TableControls {view} id="security-group-search" bind:search />
	{#if securityGroups.length > 0 && view.rows.length === 0}<p class="text-sm text-ink-2">{tl('table.noMatches')}</p>{/if}
	{#if sgError}<p role="alert" class="text-sm text-state-danger-text mb-4">{sgError}</p>{/if}
	<div data-tour="security-groups-list">
	{#if loading}
		<div class="security-group-workspace"><Card padding="sm"><ContentSlot loading minBlockSize="4rem" label={tl('state.loadingNamed', { name: t('securityGroups.title') })} /></Card></div>
	{:else if securityGroups.length === 0}
		<div class="text-center py-20 text-ink-2"><div class="text-lg">{t('securityGroups.empty')}</div></div>
	{:else}
		<div class="security-group-workspace">
			<div class="security-group-list">
				<SecurityGroupList groups={view.rows} bind:selectedSg highlightId={lastCreated} selectedIds={selection.ids} selectableIds={visibleSelectableIds} selectionDisabled={busy} onToggleSelect={(id) => selection.toggle(id)} onToggleAll={() => selection.toggleAll(visibleSelectableIds)} />
			</div>
			{#if curSg}
				<SecurityGroupRulesPanel
					viewState={ruleViewState}
					group={curSg} groups={securityGroups} {instances} {instancesError} instancesLoading={instancesLoading && !instancesSettled} {instancesSettled} highlightDelete={curSg.id === lastCreated}
					{addRuleOpen} {originalRuleId} addingRule={sgCreating} canSaveRule={canSaveRule} addError={sgCreateError} bind:ruleForm bind:targetType
					requiresRemovalFirst={originalRuleId !== null && !originalRuleRemoved && quota !== null && !canCreateRule && curSg.rules.some((rule) => rule.id === originalRuleId)}
					onStartAdd={startAddRule} onEditRule={editRule} onCancelAdd={cancelAddRule}
					onSaveRule={() => saveSgRule(curSg!.id)}
					onDeleteRule={async (id) => { await deleteSgRule(curSg!.id, id); }}
					onDeleteGroup={() => deleteSecurityGroup(curSg!.id, curSg!.name)}
					onSelectGroup={(id) => { if (securityGroups.some((group) => group.id === id)) selectedSg = id; }}
					onRetryInstances={() => fetchInstances(curSg!.id)} onCloseMobile={() => selectedSg = null}
				/>
			{:else}
				<div class="bg-surface-base border border-line rounded-lg p-5 flex items-center justify-center text-ink-2 text-sm min-h-[200px] max-md:hidden">{t('securityGroups.selectGroup')}</div>
			{/if}
		</div>
	{/if}
	</div>
</PageShell>

<BulkSelectionOverlay count={selection.count} ariaLabel={t('securityGroups.bulkActions')} actions={[{ key: 'delete', label: t('securityGroups.delete'), tone: 'danger', disabled: partitionBulkIds(selection.ids, selectableIds).eligible.length === 0, onAction: bulkDeleteGroups }]} {busy} onClear={() => selection.clear()} />
<SecurityGroupCreateModal bind:open={showSgModal} creating={sgCreating} error={sgCreateError} onCreate={createSecurityGroup} />

<style>
	.security-group-workspace { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; gap: 1.5rem; }
	@media (min-width: 1024px) {
		.security-group-workspace { grid-template-columns: minmax(17.5rem, 22rem) minmax(0, 1fr); gap: clamp(1.5rem, 2.5vw, 3rem); }
	}
</style>
