<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import ObservationTable from '$lib/components/admin/observation/ObservationTable.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tableT } from '$lib/i18n/ns/common';
	import { createObservationView } from '$lib/components/admin/observation/observationView.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import { onDestroy, onMount, untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import { domainsApi, type AdminDomain } from '$lib/api/domains';
	import { formatCredit, isCreditInput, type UserQuota } from '$lib/api/chatQuotas';
	import {
		formatCount,
		formatCredits,
		formatUsd,
		limitPercent,
		userUsagePath,
		usageActorLabel,
		type UsagePeriod,
		type UsageSort,
		type UserUsageItem,
		type UserUsageResponse
	} from '$lib/api/adminUsageStats';
	import UserUsageDetailModal from '$lib/components/admin/chat/UserUsageDetailModal.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import EmptyState from '$lib/components/ui/EmptyState.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import PageHeader from '$lib/components/ui/PageHeader.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import StatTile from '$lib/components/ui/StatTile.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import ToggleGroup from '$lib/components/ui/ToggleGroup.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
	import Pagination from '$lib/components/ui/Pagination.svelte';
	import ProgressTrack from '$lib/components/ui/ProgressTrack.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { t } from '$lib/i18n/ns/chat-studio';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import RichText from '$lib/i18n/RichText.svelte';
	import KeyCreationDomain from '$lib/components/chat/KeyCreationDomain.svelte';

	let { initialDomainId = '' }: { initialDomainId?: string } = $props();
	let alive = true;

	const PAGE_SIZE = 25;
	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const userId = $derived($auth.userId ?? undefined);

	let period = $state<UsagePeriod>('month');
	let sort = $state<UsageSort>('cost');
	let domainId = $state(untrack(() => initialDomainId));
	let offset = $state(0);
	let domains = $state<AdminDomain[]>([]);
	let data = $state<UserUsageResponse | null>(null);
	let loading = $state(true);
	let error = $state('');
	let editingRow = $state<UserUsageItem | null>(null);
	let usageRow = $state<UserUsageItem | null>(null);
	let monthlyDraft = $state('');
	let weeklyDraft = $state('');
	let monthlyError = $state('');
	let weeklyError = $state('');
	let saving = $state(false);
	let defaultDraft = $state('');
	let defaultError = $state('');
	let savingDefault = $state(false);
	let resettingUserId = $state<string | null>(null);
	let loadGeneration = 0;
	let loadScopeKey = '';

	const items = $derived(data?.items ?? []);
	const domainNames = $derived(new Map(domains.map((domain) => [domain.id, domain.name])));
	const periodOptions = $derived([
		{ value: 'month', label: t('adminUserStats.periodMonth') },
		{ value: '7d', label: t('adminUserStats.period7d') },
		{ value: '30d', label: t('adminUserStats.period30d') },
		{ value: '90d', label: t('adminUserStats.period90d') }
	] satisfies { value: UsagePeriod; label: string }[]);
	const sortOptions = $derived([
		{ value: 'cost', label: t('adminUserStats.sortCost') },
		{ value: 'tokens', label: t('adminUserStats.sortTokens') },
		{ value: 'requests', label: t('adminUserStats.sortRequests') }
	] satisfies { value: UsageSort; label: string }[]);

	function domainLabel(id: string): string {
		return domainNames.get(id) ?? id;
	}

	function domainsOf(row: UserUsageItem): string {
		return row.domain_ids.map(domainLabel).join(', ');
	}

	function monthlyLimit(row: UserUsageItem): string | null {
		return row.quota?.monthly_credit_limit ?? null;
	}

	/** Lumen enforces the weekly limit on the user's own wallet only; domain-pool spend counts toward the monthly limit alone. */
	function weeklyLimitedUsage(quota: UserQuota): number {
		return Number(quota.week_wallet_credited_cost ?? quota.week_credited_cost);
	}

	function usageTone(percent: number): 'accent' | 'warm' | 'danger' {
		return percent >= 100 ? 'danger' : percent >= 80 ? 'warm' : 'accent';
	}

	function weeklyLabel(quota: UserQuota): string {
		if (quota.weekly_credit_limit !== null && Number(quota.weekly_credit_limit) > 0) return formatCredit(quota.weekly_credit_limit);
		return quota.monthly_credit_limit !== null ? t('adminQuotas.weeklyWithinMonthly') : t('adminQuotas.unlimited');
	}

	function canReset(row: UserUsageItem): boolean {
		return Boolean(row.quota && (row.quota.monthly_limit_source === 'user' || row.quota.weekly_limit_source === 'user'));
	}

	async function loadAll(): Promise<void> {
		const generation = ++loadGeneration;
		if (!alive || !token) {
			loading = false;
			return;
		}
		loading = true;
		error = '';
		try {
			const next = await api.get<UserUsageResponse>(userUsagePath({ period, domainId, sort, limit: PAGE_SIZE, offset }), token, projectId);
			if (generation !== loadGeneration) return;
			data = next;
			defaultDraft = next.default_monthly_credit_limit ?? '';
		} catch (caught) {
			if (generation === loadGeneration) {
				error = caught instanceof ApiError ? caught.message : t('adminUserStats.loadFailed');
			}
		} finally {
			if (generation === loadGeneration) loading = false;
		}
	}

	async function loadDomains(): Promise<void> {
		if (!token) return;
		try {
			const result = await domainsApi.list({ token, projectId });
			if (alive) domains = [...result.items].sort((left, right) => left.name.localeCompare(right.name));
		} catch {
			// Names are decoration: raw domain ids stay readable when the directory is unavailable.
		}
	}

	function restart(change: () => void) {
		change();
		offset = 0;
	}

	function previousPage() {
		if (offset > 0 && !loading) offset = Math.max(0, offset - PAGE_SIZE);
	}

	function nextPage() {
		if (data?.has_more && !loading) offset += PAGE_SIZE;
	}

	async function saveDefaultQuota() {
		if (!alive || !token || savingDefault) return;
		defaultError = defaultDraft && !isCreditInput(defaultDraft) ? t('adminQuotas.invalidCredit') : '';
		if (defaultError) return;
		savingDefault = true;
		try {
			await api.put('/api/v1/chat/admin/quotas/defaults', { monthly_credit_limit: defaultDraft || null }, token, projectId);
			if (!alive) return;
			await loadAll();
			if (alive) toast.success(t('adminQuotas.defaultSaved'));
		} catch (caught) {
			if (alive) toast.error(caught instanceof ApiError ? caught.message : t('adminQuotas.defaultSaveFailed'));
		} finally {
			savingDefault = false;
		}
	}

	function openEditor(row: UserUsageItem) {
		const quota = row.quota;
		if (!quota) return;
		editingRow = row;
		monthlyDraft = quota.monthly_limit_source === 'user' ? (quota.configured_monthly_credit_limit ?? '') : (quota.monthly_credit_limit ?? '');
		weeklyDraft = quota.weekly_limit_source === 'user' ? (quota.configured_weekly_credit_limit ?? '') : '';
		monthlyError = '';
		weeklyError = '';
	}

	function closeEditor() {
		if (saving) return;
		editingRow = null;
		monthlyError = '';
		weeklyError = '';
	}

	function applyQuota(updated: UserQuota) {
		if (!data) return;
		// Lumen's quota response carries limits and period usage; the period volume stays as loaded.
		data = { ...data, items: data.items.map((item) => (item.user_id === updated.user_id ? { ...item, quota: updated } : item)) };
	}

	async function saveQuota() {
		if (!alive || !editingRow || !token || saving) return;
		monthlyError = monthlyDraft && !isCreditInput(monthlyDraft) ? t('adminQuotas.invalidCredit') : '';
		weeklyError = weeklyDraft && !isCreditInput(weeklyDraft) ? t('adminQuotas.invalidCredit') : '';
		if (!monthlyError && monthlyDraft && weeklyDraft && Number(weeklyDraft) > Number(monthlyDraft)) {
			weeklyError = t('adminQuotas.weeklyExceedsMonthly');
		}
		if (monthlyError || weeklyError) return;

		saving = true;
		try {
			const updated = await api.put<UserQuota>(
				`/api/v1/chat/admin/quotas/${encodeURIComponent(editingRow.user_id)}`,
				{ monthly_credit_limit: monthlyDraft || null, weekly_credit_limit: weeklyDraft || null },
				token,
				projectId
			);
			if (!alive) return;
			applyQuota(updated);
			editingRow = null;
			toast.success(t('adminQuotas.saved'));
		} catch (caught) {
			if (alive) toast.error(caught instanceof ApiError ? caught.message : t('adminQuotas.saveFailed'));
		} finally {
			saving = false;
		}
	}

	async function resetQuota(row: UserUsageItem) {
		if (!alive || !token || !canReset(row) || resettingUserId !== null) return;
		if (!(await confirmDialog(t('adminQuotas.resetConfirm', { name: usageActorLabel(row) })))) return;
		if (!alive) return;
		resettingUserId = row.user_id;
		try {
			const updated = await api.delete<UserQuota>(`/api/v1/chat/admin/quotas/${encodeURIComponent(row.user_id)}`, token, projectId);
			if (!alive) return;
			applyQuota(updated);
			toast.success(t('adminQuotas.resetSuccess'));
		} catch (caught) {
			if (alive) toast.error(caught instanceof ApiError ? caught.message : t('adminQuotas.resetFailed'));
		} finally {
			resettingUserId = null;
		}
	}

	onMount(() => { void loadDomains(); });
	$effect(() => {
		void token;
		const nextScopeKey = JSON.stringify([userId ?? null, projectId ?? null]);
		if (loadScopeKey !== nextScopeKey) {
			loadScopeKey = nextScopeKey;
			untrack(() => {
				data = null;
				offset = 0;
				defaultDraft = '';
			});
		}
		void period;
		void sort;
		void domainId;
		void offset;
		untrack(() => { void loadAll(); });
	});
	onDestroy(() => { alive = false; loadGeneration += 1; });

	const observationView0 = createObservationView(
		() => items,
		() => [
			{ key: 'user', label: t('adminQuotas.user'), value: (row) => `${usageActorLabel(row)} ${row.user_email ?? ''} ${row.user_id}` },
			{ key: 'tokens', label: t('adminUserStats.tokens'), value: (row) => row.total_tokens },
			{ key: 'requests', label: t('adminUserStats.requests'), value: (row) => row.request_count },
			{ key: 'credits', label: t('adminUserStats.credits'), value: (row) => row.credited_cost },
			{ key: 'quota', label: t('adminUserStats.quotaUse'), value: (row) => (row.quota ? Number(row.quota.month_credited_cost) : null) }
		],
		(row) => [usageActorLabel(row), row.user_email ?? '', row.user_id, domainsOf(row), row.user_domain_name ?? '']
	);
</script>

{#snippet creditRateSecondary(text: string)}<span class="text-[var(--color-ink-3)]">{text}</span>{/snippet}
{#snippet actorCell(row: UserUsageItem)}
	<div class="flex flex-wrap items-center gap-2">
		<span class="font-medium text-[var(--color-ink-1)]">{usageActorLabel(row)}</span>
		{#if row.kind === 'service_key'}
			<Pill tone="info" size="xs">{t('adminUserStats.serviceKey')}</Pill>
			{#if row.service_key && !row.service_key.is_active}<Pill tone="neutral" size="xs">{t('adminUserStats.keyInactive')}</Pill>{/if}
		{:else}
			{#if row.identity_status === 'not_found'}<Pill tone="warm" size="xs">{t('adminUserStats.identityMissing')}</Pill>{/if}
			{#if row.identity_status === 'unavailable'}<Pill tone="neutral" size="xs">{t('adminUserStats.identityUnavailable')}</Pill>{/if}
			{#if row.user_enabled === false}<Pill tone="neutral" size="xs">{t('adminUserStats.accountDisabled')}</Pill>{/if}
		{/if}
	</div>
	{#if row.kind === 'user' && row.user_email}
		<div class="break-all text-xs text-[var(--color-ink-2)]">{row.user_email}</div>
	{/if}
	{#if row.kind === 'user' && row.user_domain_id}
		<div class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.homeDomain', { domain: row.user_domain_name || domainLabel(row.user_domain_id) })}</div>
	{/if}
	{#if row.kind === 'service_key' && row.service_key?.key_prefix}
		<div class="text-xs text-[var(--color-ink-3)]"><code>{row.service_key.key_prefix}…</code></div>
	{/if}
	{#if row.kind === 'service_key' && row.service_key?.owner_domain_id}
		<KeyCreationDomain domainId={row.service_key.owner_domain_id} domainName={domainNames.get(row.service_key.owner_domain_id)} />
	{/if}
	{#if row.domain_ids.length > 0 && !(row.domain_ids.length === 1 && row.domain_ids[0] === row.user_domain_id)}
		<div class="text-xs text-[var(--color-ink-2)]">{t('adminUserStats.usedIn', { domains: domainsOf(row) })}</div>
	{/if}
	{#each (row.kind === 'user' ? (row.api_keys ?? []).filter((key) => key.key_kind !== 'service') : []) as key (key.api_key_id)}
		<div class="text-xs text-[var(--color-ink-2)]">{t('adminUserStats.personalKey', { name: key.name || `#${key.api_key_id}`, count: formatCount(key.request_count) })}</div>
	{/each}
	{#if row.kind === 'user' && (row.api_keys ?? []).some((key) => key.key_kind !== 'service') && row.domain_ids.length === 0}
		<div class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.personalKeyNote')}</div>
	{/if}
	{#if row.last_used_at}
		<div class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.lastUsed', { time: new Date(row.last_used_at).toLocaleString(intlLocale()) })}</div>
	{/if}
{/snippet}
{#snippet quotaCell(row: UserUsageItem)}
	{#if row.quota}
		{@const quota = row.quota}
		<div class="flex items-center gap-2 tabular-nums">
			<span>{formatCredit(quota.monthly_credit_limit, t('adminQuotas.unlimited'))}</span>
			<Pill tone={quota.monthly_limit_source === 'default' ? 'neutral' : 'info'} size="xs">{t(quota.monthly_limit_source === 'default' ? 'adminQuotas.default' : 'adminQuotas.personal')}</Pill>
		</div>
		{#if limitPercent(Number(quota.month_credited_cost), monthlyLimit(row)) !== null}
			{@const percent = limitPercent(Number(quota.month_credited_cost), monthlyLimit(row))!}
			<div class="mt-1 flex items-center gap-2">
				<ProgressTrack value={percent} tone={usageTone(percent)} size="xs" label={t('adminQuotas.monthlyUsage')} valueText={`${percent}%`} />
				<span class="shrink-0 text-xs tabular-nums text-[var(--color-ink-3)]">{percent}%</span>
			</div>
		{/if}
		<p class="mt-1 whitespace-normal text-xs tabular-nums text-[var(--color-ink-3)]">
			{t('adminUserStats.monthUsed', { amount: formatCredit(quota.month_credited_cost, '0') })}
			· {t('adminUserStats.weeklyLine', { limit: weeklyLabel(quota) })}
			{#if limitPercent(weeklyLimitedUsage(quota), quota.weekly_credit_limit) !== null}({limitPercent(weeklyLimitedUsage(quota), quota.weekly_credit_limit)}%){/if}
		</p>
	{:else}
		<p class="max-w-64 whitespace-normal text-xs text-[var(--color-ink-3)]">{t('adminUserStats.serviceKeyQuota')}</p>
	{/if}
{/snippet}
{#snippet actionButtons(row: UserUsageItem)}
	<Button size="sm" variant="secondary" onclick={() => (usageRow = row)}>{t('adminQuotas.usage')}</Button>
	{#if row.quota}
		<Button size="sm" variant="secondary" onclick={() => openEditor(row)}>{t('adminUserStats.adjustQuota')}</Button>
		<Button size="sm" variant="ghost" disabled={!canReset(row) || resettingUserId === row.user_id} ariaBusy={resettingUserId === row.user_id} onclick={() => void resetQuota(row)}>{#if resettingUserId === row.user_id}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{resettingUserId === row.user_id ? t('adminQuotas.resetting') : t('adminQuotas.resetDefault')}</Button>
	{/if}
{/snippet}

{#snippet userStatsState(filtered: boolean)}
	{#if error}
		<Alert class="mb-4">{error}</Alert>
	{:else if loading && items.length === 0}
		<LoadingState variant="surface" />
	{:else if items.length === 0}
		<EmptyState headline={t('adminUserStats.empty')} class="py-4 [&_.motion-enter]:animate-none" />
	{:else if filtered}
		<p class="text-sm text-ink-2" role="status">{tableT('table.noMatches')}</p>
	{/if}
{/snippet}

<PageShell>
	<PageHeader breadcrumb={t('adminUserStats.breadcrumb')} title={t('adminUserStats.title')} subtitle={t('adminUserStats.subtitle')} />

	<div class="mb-4 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-end">
		<ToggleGroup value={period} options={periodOptions} onchange={(value) => restart(() => (period = value as UsagePeriod))} ariaLabel={t('adminUserStats.periodLabel')} />
		<Field label={t('adminUserStats.domainLabel')} for="user-stats-domain" class="w-full sm:w-64">
			<SelectInput id="user-stats-domain" value={domainId} onchange={(event) => restart(() => (domainId = (event.currentTarget as HTMLSelectElement).value))}>
				<option value="">{t('adminUserStats.allDomains')}</option>
				{#each domains as domain (domain.id)}<option value={domain.id}>{domain.name}</option>{/each}
				{#if domainId && !domainNames.has(domainId)}<option value={domainId}>{domainId}</option>{/if}
			</SelectInput>
		</Field>
		<Field label={t('adminUserStats.sortLabel')} for="user-stats-sort" class="w-full sm:w-44">
			<SelectInput id="user-stats-sort" value={sort} onchange={(event) => restart(() => (sort = (event.currentTarget as HTMLSelectElement).value as UsageSort))}>
				{#each sortOptions as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
			</SelectInput>
		</Field>
		{#if loading && items.length}<LoadingState variant="inline" label={t('adminStats.loading')} class="text-xs text-ink-2" />{/if}
	</div>


	{#if data}
		<div class="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="user-stats-totals">
			<StatTile label={t('adminUserStats.activeActors')} value={formatCount(data.totals.active_users)} accent="neutral" />
			<StatTile label={t('adminUserStats.inputTokens')} value={formatCount(data.totals.prompt_tokens)} accent="neutral" />
			<StatTile label={t('adminUserStats.outputTokens')} value={formatCount(data.totals.completion_tokens)} accent="neutral" />
			<StatTile label={t('adminUserStats.requests')} value={formatCount(data.totals.request_count)} accent="neutral" />
			<StatTile label={t('adminUserStats.credits')} value={formatCredits(data.totals.credited_cost)} accent="neutral" />
		</div>
	{/if}

	<section class="mb-5 rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-base)] p-4" aria-labelledby="default-quota-title">
		<div class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
			<div class="max-w-2xl">
				<h2 id="default-quota-title" class="text-base font-semibold text-[var(--color-ink-1)]">{t('adminQuotas.defaultTitle')}</h2>
				<p class="mt-1 break-keep text-sm text-[var(--color-ink-3)]">{t('adminQuotas.defaultHelp')}</p>
				{#if data}
					<p class="mt-2 text-xs text-[var(--color-ink-3)]">
						<RichText segments={t.rich('adminQuotas.creditRate', { credits: Number(data.credit_policy.credit_per_usd).toLocaleString(intlLocale()), usd: Number(data.credit_policy.usd_per_credit).toLocaleString(intlLocale(), { maximumFractionDigits: 8 }) })} tags={{ secondary: creditRateSecondary }} />
						· {t('adminUserStats.tokenNote')}
					</p>
				{/if}
			</div>
			<form class="flex w-full flex-col gap-2 sm:flex-row lg:w-auto lg:min-w-[28rem]" onsubmit={(event) => { event.preventDefault(); void saveDefaultQuota(); }}>
				<Field label={t('adminQuotas.defaultMonthlyLabel')} for="default-monthly-quota" error={defaultError || undefined} class="min-w-0 flex-1">
					<TextInput id="default-monthly-quota" inputmode="decimal" placeholder={t('adminQuotas.unlimitedPlaceholder')} bind:value={defaultDraft} />
				</Field>
				<Button type="submit" variant="accent" disabled={savingDefault || loading} ariaBusy={savingDefault}>{#if savingDefault}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{savingDefault ? t('adminQuotas.saving') : t('adminQuotas.saveDefault')}</Button>
			</form>
		</div>
	</section>

	<ObservationTable model={observationView0} loaded renderNoMatches={false}>
		{#snippet children(tableView)}
			<ResponsiveTable>
				{#snippet cards()}
					{@render userStatsState(tableView.rows.length === 0)}
					{#each tableView.rows as row (row.user_id)}
						<CompactResourceCard>
							<div data-user-id={row.user_id}>{@render actorCell(row)}</div>
							<dl class="grid grid-cols-2 gap-2 tabular-nums">
								<div><dt>{t('adminUserStats.inputTokens')}</dt><dd>{formatCount(row.prompt_tokens)}</dd></div>
								<div><dt>{t('adminUserStats.outputTokens')}</dt><dd>{formatCount(row.completion_tokens)}</dd></div>
								<div><dt>{t('adminUserStats.credits')}</dt><dd>{formatCredits(row.credited_cost)}</dd></div>
								<div><dt>{t('adminUserStats.requests')}</dt><dd>{formatCount(row.request_count)}</dd></div>
							</dl>
							{#snippet details()}
								<p class="font-mono break-all">{row.user_id}</p>
								{@render quotaCell(row)}
							{/snippet}
							{#snippet actions()}{@render actionButtons(row)}{/snippet}
						</CompactResourceCard>
					{/each}
				{/snippet}
				<TableShell>
					<table class="quota-table">
						<thead>
							<tr>
								<TableColumnHeader view={tableView} columnKey="user" />
								<TableColumnHeader view={tableView} columnKey="tokens" />
								<TableColumnHeader view={tableView} columnKey="requests" />
								<TableColumnHeader view={tableView} columnKey="credits" />
								<TableColumnHeader view={tableView} columnKey="quota" />
								<th>{t('adminQuotas.actions')}</th>
							</tr>
						</thead>
						<tbody>
							{#if error || tableView.rows.length === 0}
								<TablePlaceholderRow colspan={6}>{@render userStatsState(tableView.rows.length === 0)}</TablePlaceholderRow>
							{/if}
							{#each tableView.rows as row (row.user_id)}
								<tr data-user-id={row.user_id} in:rowEnter out:rowExit use:rowChanged={row}>
									<td class="user-cell" title={row.user_id}>{@render actorCell(row)}</td>
									<td data-label={t('adminUserStats.tokens')} class="text-right tabular-nums">
										<span class="font-medium text-[var(--color-ink-1)]">{formatCount(row.total_tokens)}</span>
										<p class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.tokenSplit', { input: formatCount(row.prompt_tokens), output: formatCount(row.completion_tokens) })}</p>
									</td>
									<td data-label={t('adminUserStats.requests')} class="text-right tabular-nums">
										{formatCount(row.request_count)}
										<p class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.conversationCount', { count: formatCount(row.conversation_count) })}</p>
										{#if (row.api_request_count ?? 0) > 0}<p class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.requestSplit', { web: formatCount(row.web_request_count ?? 0), api: formatCount(row.api_request_count ?? 0) })}</p>{/if}
									</td>
									<td data-label={t('adminUserStats.credits')} class="text-right tabular-nums">
										<button type="button" class="text-[var(--color-accent)] hover:underline" onclick={() => (usageRow = row)} aria-label={t('adminQuotas.viewMonthlyUsage', { name: usageActorLabel(row) })}>{formatCredits(row.credited_cost)}</button>
										<p class="text-xs text-[var(--color-ink-3)]">{formatUsd(row.raw_cost)}</p>
										{#if row.domain_credited_cost > 0}<p class="text-xs text-[var(--color-ink-3)]">{t('adminUserStats.poolShare', { amount: formatCredits(row.domain_credited_cost) })}</p>{/if}
									</td>
									<td data-label={t('adminUserStats.quotaUse')} class="min-w-56 whitespace-normal">{@render quotaCell(row)}</td>
									<td class="actions-cell" data-label={t('adminQuotas.actions')}>
										<div class="flex flex-col items-start gap-1.5">{@render actionButtons(row)}</div>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</TableShell>
			</ResponsiveTable>
		{/snippet}
	</ObservationTable>
	<Pagination
		page={offset / PAGE_SIZE + 1}
		hasPrev={offset > 0}
		hasNext={data?.has_more ?? false}
		onPrev={previousPage}
		onNext={nextPage}
		note={t('adminUserStats.rowsShown', { count: items.length })}
	/>
</PageShell>

<Modal open={editingRow !== null} onClose={closeEditor} dismissible={!saving} ariaLabel={t('adminQuotas.editorAriaLabel')}>
	{#if editingRow}
		<form
			class="max-h-[calc(100dvh-2rem)] w-[min(30rem,calc(100vw-2rem))] overflow-y-auto rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-raised)] p-5 shadow-[var(--shadow-restraint)]"
			onsubmit={(event) => {
				event.preventDefault();
				void saveQuota();
			}}
		>
			<h2 class="text-base font-semibold text-[var(--color-ink-1)]">{t('adminQuotas.editorTitle')}</h2>
			<p class="mt-1 text-sm text-[var(--color-ink-2)]">{usageActorLabel(editingRow)}</p>
			<div class="mt-5 space-y-4">
				<Field label={t('adminQuotas.personalMonthlyLabel')} for="user-monthly-quota" help={t('adminQuotas.personalMonthlyHelp')} error={monthlyError || undefined}>
					<TextInput id="user-monthly-quota" inputmode="decimal" placeholder={t('adminQuotas.unlimitedPlaceholder')} bind:value={monthlyDraft} />
				</Field>
				<Field label={t('adminQuotas.personalWeeklyLabel')} for="user-weekly-quota" help={t('adminQuotas.personalWeeklyHelp')} error={weeklyError || undefined}>
					<TextInput id="user-weekly-quota" inputmode="decimal" placeholder={t('adminQuotas.weeklyPlaceholder')} bind:value={weeklyDraft} />
				</Field>
			</div>
			<div class="mt-5 flex justify-end gap-2">
				<Button type="button" variant="ghost" onclick={closeEditor} disabled={saving}>{t('adminQuotas.cancel')}</Button>
				<Button type="submit" variant="accent" disabled={saving} ariaBusy={saving}>{#if saving}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{saving ? t('adminQuotas.saving') : t('adminQuotas.save')}</Button>
			</div>
		</form>
	{/if}
</Modal>

<UserUsageDetailModal open={usageRow !== null} user={usageRow ? { id: usageRow.user_id, name: usageActorLabel(usageRow), email: usageRow.user_email ?? '' } : null} onClose={() => (usageRow = null)} />
