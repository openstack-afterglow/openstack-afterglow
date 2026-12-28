<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import type { SecurityGroup, SecurityGroupInstance, SecurityGroupRule, SecurityGroupRuleDraft } from '$lib/types/securityGroup';
	import AddRuleForm from './AddRuleForm.svelte';
	import { t } from '$lib/i18n/ns/network-pages';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import AnimatedNumber from '$lib/components/ui/AnimatedNumber.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import { createTableView, type TableColumn, type TableViewState } from '$lib/utils/tableView.svelte';
	import TableColumnControl from '$lib/components/ui/TableColumnControl.svelte';
	import { untrack } from 'svelte';

	let {
		group,
		viewState,
		groups,
		instances,
		instancesError,
		instancesLoading,
		instancesSettled = false,
		addRuleOpen,
		originalRuleId,
		requiresRemovalFirst,
		addingRule,
		canSaveRule,
		addError,
		ruleForm = $bindable(),
		targetType = $bindable(),
		onStartAdd,
		onEditRule,
		onCancelAdd,
		onSaveRule,
		onDeleteRule,
		onDeleteGroup,
		onSelectGroup,
		onRetryInstances,
		onCloseMobile,
		highlightDelete = false,
	}: {
		group: SecurityGroup;
		viewState: TableViewState;
		groups: SecurityGroup[];
		instances: SecurityGroupInstance[];
		instancesError: string;
		instancesLoading: boolean;
		instancesSettled?: boolean;
		addRuleOpen: boolean;
		originalRuleId: string | null;
		requiresRemovalFirst: boolean;
		addingRule: boolean;
		canSaveRule: boolean;
		addError: string;
		ruleForm: SecurityGroupRuleDraft;
		targetType: 'cidr' | 'group';
		onStartAdd: () => void;
		onEditRule: (rule: SecurityGroupRule) => void;
		onCancelAdd: () => void;
		onSaveRule: () => Promise<void>;
		onDeleteRule: (ruleId: string) => Promise<void>;
		onDeleteGroup: () => Promise<void>;
		onSelectGroup: (id: string) => void;
		onRetryInstances: () => Promise<void>;
		onCloseMobile: () => void;
		/** True when this group was just created on the page; only then the delete control carries the tutorial anchor. */
		highlightDelete?: boolean;
	} = $props();

	function targetName(id: string): string {
		return groups.find((item) => item.id === id)?.name ?? id;
	}
	const columns = (): TableColumn<SecurityGroupRule>[] => [
		{ key: 'direction', label: t('securityGroupRules.direction'), value: row => row.direction, format: value => t(value === 'ingress' ? 'securityGroupRules.ingress' : 'securityGroupRules.egress') },
		{ key: 'version', label: t('securityGroupRules.ipVersion'), value: row => row.ethertype },
		{ key: 'protocol', label: t('securityGroupRules.protocol'), value: row => row.protocol ?? 'any', format: (_value, row) => row.protocol?.toUpperCase() ?? t('securityGroupRules.anyProtocol') },
		{ key: 'port', label: t('securityGroupRules.port'), value: row => row.port_range_min == null ? null : row.port_range_max === row.port_range_min ? String(row.port_range_min) : `${row.port_range_min}-${row.port_range_max}` },
		{
			key: 'remote',
			label: t('securityGroupRules.sourceTarget'),
			value: row => row.remote_group_id ? targetName(row.remote_group_id) : row.remote_ip_prefix ?? (row.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0'),
			filterValues: row => [row.remote_group_id ? `group:${row.remote_group_id}` : `cidr:${row.remote_ip_prefix ?? (row.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0')}`],
			format: (_value, row) => row.remote_group_id ? `${t('securityGroupRules.remoteGroup', { name: targetName(row.remote_group_id) })} (${row.remote_group_id})` : row.remote_ip_prefix ?? (row.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0'),
		},
	];
	const view = createTableView({ rows: () => group.rules, columns, state: untrack(() => viewState) });
	const locked = $derived(!!group.waygate_managed);
	const lockTitle = $derived(locked ? t('securityGroups.waygateManagedNote') : undefined);
</script>

<!-- 모바일: 전체화면 오버레이 / 태블릿·데스크톱: 인라인. 모바일에서 fixed 레이어이므로 opacity 진입만 쓴다. -->
<div class="security-group-rules motion-fade fixed inset-0 bg-surface-canvas overflow-y-auto p-4 md:static md:inset-auto md:bg-surface-base md:border md:border-line md:rounded-lg md:p-5 md:overflow-visible">
	<div class="flex items-center mb-4 gap-2">
		<button type="button" aria-label={t('securityGroupRules.backToList')} onclick={onCloseMobile} disabled={addingRule} class="md:hidden text-ink-2 hover:text-ink-0 p-2">
			<svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7"/></svg>
		</button>
		<div class="min-w-0">
			<div class="text-ink-0 text-sm font-semibold font-mono truncate">{group.name}</div>
			{#if group.description}<div class="text-xs text-ink-2 mt-0.5">{group.description}</div>{/if}
		</div>
		{#if group.name !== 'default'}
			<button type="button" data-tour={highlightDelete ? 'security-groups-delete' : undefined} onclick={onDeleteGroup} disabled={addingRule || locked} title={lockTitle} class="ml-auto text-xs text-state-danger-text border border-state-danger rounded-md px-3 py-1.5 shrink-0 disabled:opacity-50">{t('securityGroupRules.delete')}</button>
		{/if}
	</div>
	{#if locked}
		<p role="note" class="mb-4 rounded-md border border-line-2 bg-surface-sunken px-3 py-2 text-xs text-ink-1">
			<span data-testid="waygate-sg-note">{t('securityGroups.waygateManagedNote')}</span>
			<a href="/dashboard/network/waygate" class="ml-1 font-medium text-accent underline underline-offset-4">{t('securityGroups.openWaygate')}</a>
		</p>
	{/if}

	<section class="border-t border-line pt-3 mb-4" aria-label={t('securityGroupRules.instancesLabel')}>
		<h2 class="text-sm font-medium text-ink-0 mb-2">{!instancesSettled ? t('securityGroupRules.instancesTitle') : t('securityGroupRules.instancesCount', { count: instances.length })}</h2>
		{#if instancesLoading}
			<LoadingState variant="control" label={t('securityGroupRules.instancesLoading')} />
		{/if}
		{#if instancesError}
			<p role="alert" class="text-xs text-state-danger-text">{instancesError} <button type="button" onclick={onRetryInstances} class="underline">{t('securityGroupRules.retryInstances')}</button></p>
		{/if}
		{#if instancesSettled && instances.length === 0}
			<p class="text-xs text-ink-2">{t('securityGroupRules.noInstances')}</p>
		{:else if instances.length > 0}
			<ul class="flex flex-wrap gap-2">
				{#each instances as instance (instance.id)}
					<li><a class="inline-flex items-center gap-1.5 border border-line-2 rounded-md px-2 py-1 text-xs text-accent hover:underline" href={`/dashboard/compute/instances/${instance.id}`} title={instance.id}>{instance.name || instance.id} <span class="text-ink-2">{instance.status}</span></a></li>
				{/each}
			</ul>
		{/if}
	</section>

	<section aria-label={t('securityGroupRules.rulesLabel')} class="border-t border-line pt-3">
		<div class="flex items-center justify-between gap-2 lg:px-3 pb-2">
			<h2 class="text-sm font-medium text-ink-0"><AnimatedNumber value={group.rules.length} format={(value) => t('securityGroupRules.rulesCount', { count: Math.round(value) })} /></h2>
			{#if !addRuleOpen}
				<button type="button" onclick={onStartAdd} aria-expanded={false} disabled={addingRule || locked} title={lockTitle} class="text-xs text-warm-text border border-action-warm rounded-md px-2 py-1.5 shrink-0 disabled:opacity-50">{t('securityGroupRules.add')}</button>
			{/if}
		</div>
		<TableControls {view} class="lg:hidden" />
		<ResponsiveTable embedded>
			{#snippet cards()}
				{#each view.rows as rule (rule.id)}
					<CompactResourceCard>
						<p class="font-medium">{rule.direction === 'ingress' ? t('securityGroupRules.ingress') : t('securityGroupRules.egress')} · {rule.protocol?.toUpperCase() ?? t('securityGroupRules.anyProtocol')}</p>
						<dl><div><dt>{t('securityGroupRules.port')}</dt><dd>{rule.port_range_min != null ? rule.port_range_min + (rule.port_range_max !== rule.port_range_min ? '-' + rule.port_range_max : '') : '—'}</dd></div><div><dt>{t('securityGroupRules.sourceTarget')}</dt><dd>{#if rule.remote_group_id}<button type="button" onclick={() => onSelectGroup(rule.remote_group_id!)} title={rule.remote_group_id} class="min-h-11 text-accent text-left">{t('securityGroupRules.remoteGroup', { name: targetName(rule.remote_group_id) })}</button>{:else}{rule.remote_ip_prefix ?? (rule.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0')}{/if}</dd></div></dl>
						{#if addRuleOpen && originalRuleId === rule.id}<AddRuleForm bind:ruleForm bind:targetType {groups} {originalRuleId} {requiresRemovalFirst} adding={addingRule} canAdd={canSaveRule} error={addError} onSubmit={onSaveRule} onCancel={onCancelAdd} />{/if}
						{#snippet details()}<p>{t('securityGroupRules.ipVersion')}: {rule.ethertype}</p>{/snippet}
						{#snippet actions()}<button type="button" onclick={() => onEditRule(rule)} aria-expanded={addRuleOpen && originalRuleId === rule.id} disabled={addingRule || locked} title={lockTitle} class="text-accent disabled:opacity-50">{t('securityGroupRules.edit')}</button><button type="button" onclick={() => onDeleteRule(rule.id)} disabled={addingRule || locked} title={lockTitle} class="text-state-danger-text disabled:opacity-50">{t('securityGroupRules.remove')}</button>{/snippet}
					</CompactResourceCard>
				{:else}<p class="p-3 text-xs text-ink-2">{t('securityGroupRules.noRules')}</p>{/each}
			{/snippet}
		<div class="@container/rules overflow-x-auto">
			<div class="min-w-[42rem]">
				<div class="grid grid-cols-[6.5rem_3.5rem_5rem_5rem_minmax(8rem,1fr)_8rem] gap-2 px-3 py-2.5 border-b border-line text-xs text-ink-2 font-medium items-center">
					<TableColumnControl {view} columnKey="direction" /><TableColumnControl {view} columnKey="version" /><TableColumnControl {view} columnKey="protocol" /><TableColumnControl {view} columnKey="port" /><TableColumnControl {view} columnKey="remote" /><div>{t('securityGroupRules.actions')}</div>
				</div>
				{#if view.rows.length === 0}
					<div class="text-xs text-ink-2 px-3 py-5">{t('securityGroupRules.noRules')}</div>
				{/if}
				<div class="motion-stagger">
				{#each view.rows as rule (rule.id)}
					<div>
					<div class="grid grid-cols-[6.5rem_3.5rem_5rem_5rem_minmax(8rem,1fr)_8rem] gap-2 px-3 py-2.5 text-xs items-center border-b border-line">
						<div><span class="text-state-info-text">{rule.direction === 'ingress' ? t('securityGroupRules.ingress') : t('securityGroupRules.egress')}</span></div>
						<div class="text-ink-1 font-mono">{rule.ethertype}</div>
						<div class="text-ink-1 font-mono uppercase">{rule.protocol ?? t('securityGroupRules.anyProtocol')}</div>
						<div class="text-ink-1 font-mono">{rule.port_range_min != null ? rule.port_range_min + (rule.port_range_max !== rule.port_range_min ? '-' + rule.port_range_max : '') : '—'}</div>
						<div class="min-w-0 text-ink-1 font-mono">
							{#if rule.remote_group_id}
								<button type="button" onclick={() => onSelectGroup(rule.remote_group_id!)} title={rule.remote_group_id} class="text-accent hover:underline text-left truncate max-w-full">{t('securityGroupRules.remoteGroup', { name: targetName(rule.remote_group_id) })}</button>
							{:else}
								<span title={rule.remote_ip_prefix ?? ''}>{rule.remote_ip_prefix ?? (rule.ethertype === 'IPv6' ? '::/0' : '0.0.0.0/0')}</span>
							{/if}
						</div>
						<div class="flex gap-2 justify-end">
							<button type="button" onclick={() => onEditRule(rule)} aria-expanded={addRuleOpen && originalRuleId === rule.id} disabled={addingRule || locked} title={lockTitle} class="text-accent hover:underline disabled:opacity-50">{t('securityGroupRules.edit')}</button>
							<button type="button" onclick={() => onDeleteRule(rule.id)} disabled={addingRule || locked} title={lockTitle} class="text-state-danger-text hover:underline disabled:opacity-50">{t('securityGroupRules.remove')}</button>
						</div>
					</div>
						{#if addRuleOpen && originalRuleId === rule.id}
							<div class="sticky left-0 w-[100cqw] max-w-full">
								<AddRuleForm bind:ruleForm bind:targetType {groups} {originalRuleId} {requiresRemovalFirst} adding={addingRule} canAdd={canSaveRule} error={addError} onSubmit={onSaveRule} onCancel={onCancelAdd} />
							</div>
						{/if}
					</div>
				{/each}
				</div>
			</div>
		</div>
		</ResponsiveTable>
		{#if addRuleOpen && (!originalRuleId || !view.rows.some((rule) => rule.id === originalRuleId))}
			<AddRuleForm bind:ruleForm bind:targetType {groups} {originalRuleId} {requiresRemovalFirst} adding={addingRule} canAdd={canSaveRule} error={addError} onSubmit={onSaveRule} onCancel={onCancelAdd} />
		{/if}
		{#if addError && !addRuleOpen}<p role="alert" class="text-xs text-state-danger-text p-3">{addError}</p>{/if}
	</section>
</div>

<style>
	.security-group-rules { z-index: var(--z-modal); }
	@media (min-width: 768px) {
		.security-group-rules { z-index: auto; min-width: 0; }
	}
</style>
