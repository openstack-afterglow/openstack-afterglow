<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { api, ApiError } from '$lib/api/client';
	import { Alert, Button, CompactResourceCard, PageHeader, PageShell, Pill, ResponsiveTable, TableShell, ToggleGroup } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as nav } from '$lib/i18n/ns/nav';
	import { t } from '$lib/i18n/ns/usage-schedule';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import type { UsageExtensionPage, UsageExtensionRequest } from '$lib/types/instanceUsage';

	const endpoint = '/api/v1/admin/usage-extension-requests';
	let filter = $state<'pending' | 'all'>('pending');
	let rows = $state<UsageExtensionRequest[] | null>(null);
	let nextCursor = $state<string | null>(null);
	let loading = $state(false);
	let reviewing = $state(false);
	let failed = $state(false);
	let controller: AbortController | null = null;
	let disposed = false;
	const context = $derived($authDisplayContext.key);

	function authority() {
		const state = get(auth);
		if (!get(authReady) || get(projectSwitching) || !state.isSystemAdmin || !state.token) return null;
		return { key: get(authDisplayContext).key, token: state.token, project: state.projectId ?? undefined };
	}

	function current(key: string, signal?: AbortSignal) {
		return !disposed && !signal?.aborted && key === get(authDisplayContext).key;
	}

	async function load(cursor: string | null = null) {
		const owner = authority();
		if (!owner || disposed) return;
		controller?.abort();
		controller = new AbortController();
		const { signal } = controller;
		const status = filter;
		if (cursor === null) { rows = null; nextCursor = null; }
		loading = true;
		failed = false;
		const query = new URLSearchParams({ status });
		if (cursor !== null) query.set('cursor', cursor);
		try {
			const response = await api.get<UsageExtensionPage>(`${endpoint}?${query}`, owner.token, owner.project, { signal, cache: 'no-store' });
			if (!current(owner.key, signal) || filter !== status) return;
			if (!Array.isArray(response.items) || (response.next_cursor !== null && (typeof response.next_cursor !== 'string'
				|| !response.next_cursor || response.next_cursor === cursor))
				|| response.items.some(row => !row.id || !row.revision || row.approval !== 'system' || (status === 'pending' && row.status !== 'pending'))) {
				throw new Error('Invalid system review queue');
			}
			const merged = new Map((rows ?? []).map(row => [row.id, row]));
			for (const row of response.items) merged.set(row.id, row);
			rows = [...merged.values()];
			nextCursor = response.next_cursor;
		} catch {
			if (current(owner.key, signal)) failed = true;
		} finally {
			if (current(owner.key, signal)) loading = false;
		}
	}

	function canReview(row: UsageExtensionRequest) {
		return row.status === 'pending' && row.can_review;
	}

	async function review(row: UsageExtensionRequest, decision: 'approve' | 'reject') {
		const initial = authority();
		if (!initial || loading || reviewing || failed || !canReview(row)) return;
		reviewing = true;
		try {
			const confirmed = await confirmDialog(t(decision === 'approve' ? 'admin.confirmApprove' : 'admin.confirmReject', {
				instance: row.instance_name || row.instance_id, expires: date(row.expires_at),
			}), { confirmLabel: t(decision), confirmVariant: decision === 'approve' ? 'primary' : 'danger' });
			const owner = authority();
			if (!confirmed || !owner || !current(initial.key)
				|| !rows?.some(item => item.id === row.id && item.revision === row.revision && canReview(item))) return;
			controller = new AbortController();
			const { signal } = controller;
			try {
				const result = await api.post<UsageExtensionRequest>(`${endpoint}/${encodeURIComponent(row.id)}/review`,
					{ decision, revision: row.revision }, owner.token, owner.project, { signal, replayOnUnauthorized: false });
				if (!current(owner.key, signal)) return;
				if (result.id === row.id && result.approval === 'system' && result.status === (decision === 'approve' ? 'approved' : 'rejected')) {
					toast.success(t('reviewSaved'));
				} else {
					toast.warning(t('operationFailed'));
				}
			} catch (cause) {
				if (!current(owner.key, signal)) return;
				// 410: the instance was deleted and the server closed the request.
				if (cause instanceof ApiError && cause.status === 410) toast.warning(t('requestInstanceDeleted'));
				else if (cause instanceof ApiError && cause.status === 409) toast.warning(t('admin.conflict'));
				else toast.error(cause instanceof ApiError ? cause.message : t('operationFailed'));
			}
			await load();
		} finally {
			if (current(initial.key)) reviewing = false;
		}
	}

	function date(value: string) {
		return new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
	}

	$effect.pre(() => {
		void context;
		void filter;
		untrack(() => {
			controller?.abort();
			rows = null;
			nextCursor = null;
			loading = false;
			reviewing = false;
			failed = false;
			void load();
		});
	});
	onDestroy(() => { disposed = true; controller?.abort(); });
</script>

<svelte:head><title>{nav('items.usageRequests')} — Afterglow</title></svelte:head>

{#snippet instance(row: UsageExtensionRequest)}
	{#if row.instance_name}<p class="font-semibold text-ink-0">{row.instance_name}</p>{/if}
	<p class="break-all font-mono text-xs text-ink-2">{row.instance_id}</p>
{/snippet}

{#snippet timestamp(value: string)}
	<time class="tabular-nums" datetime={value}>{date(value)}</time>
{/snippet}

{#snippet status(row: UsageExtensionRequest)}
	<Pill tone={row.status === 'approved' ? 'success' : ['uncertain', 'stale'].includes(row.status) ? 'danger' : row.status === 'instance_deleted' ? 'warning' : 'neutral'}
		class="max-w-full whitespace-normal">{t(`request.${row.status}`)}</Pill>
{/snippet}

{#snippet rowActions(row: UsageExtensionRequest)}
	<div class="flex flex-wrap gap-2">
		<Button size="sm" disabled={loading || reviewing || failed} onclick={() => void review(row, 'approve')}>{t('approve')}</Button>
		<Button size="sm" variant="secondary" disabled={loading || reviewing || failed} onclick={() => void review(row, 'reject')}>{t('reject')}</Button>
	</div>
{/snippet}

{#snippet requestState()}
	{#if loading}<LoadingState variant="surface" label={t('admin.loading')} />
	{:else if failed}<Alert tone="danger">{t('requestsFailed')}</Alert>
	{:else if rows?.length === 0}<p class="text-sm text-ink-2">{t(filter === 'pending' ? 'admin.emptyPending' : 'requestsEmpty')}</p>
	{/if}
{/snippet}

<PageShell>
	<PageHeader breadcrumb={`${nav('routes.admin')} / ${nav('sections.compute')}`} title={nav('items.usageRequests')} subtitle={t('admin.subtitle')}>
		{#snippet actions()}
			<ToggleGroup ariaLabel={t('admin.status')} value={filter} options={[
				{ value: 'pending', label: t('admin.pending'), disabled: reviewing },
				{ value: 'all', label: t('admin.all'), disabled: reviewing },
			]} onchange={(value) => { filter = value === 'all' ? 'all' : 'pending'; }} />
			<Button variant="secondary" disabled={loading || reviewing} onclick={() => void load()}>{t('admin.refresh')}</Button>
		{/snippet}
	</PageHeader>
	<section aria-label={nav('items.usageRequests')} aria-busy={loading || reviewing} class="min-w-0 space-y-3 [overflow-wrap:anywhere]">
		{#if loading && rows?.length}<LoadingState variant="inline" label={t('admin.loading')} />{/if}
		{#if failed && rows?.length}<Alert tone="danger">{t('requestsFailed')}</Alert>{/if}
			<ResponsiveTable>
				{#snippet cards()}
					{#each rows ?? [] as row (row.id)}
						{#snippet cardActions()}{@render rowActions(row)}{/snippet}
						<CompactResourceCard actions={canReview(row) ? cardActions : undefined}>
							<div class="flex flex-wrap justify-between gap-2">
								<div class="min-w-0">{@render instance(row)}</div>
								{@render status(row)}
							</div>
							<dl>
								<div><dt>{t('admin.projectId')}</dt><dd class="break-all">{row.project_id}</dd></div>
								<div><dt>{t('requestedBy')}</dt><dd class="break-all">{row.requested_by}</dd></div>
								<div><dt>{t('admin.requestedAt')}</dt><dd>{@render timestamp(row.requested_at)}</dd></div>
								<div><dt>{t('requestedExpiry')}</dt><dd>{@render timestamp(row.expires_at)}</dd></div>
								<div class="col-span-full"><dt>{t('requestReason')}</dt><dd class="whitespace-pre-wrap">{row.reason}</dd></div>
							</dl>
						</CompactResourceCard>
					{/each}
					{#if !rows?.length}{@render requestState()}{/if}
				{/snippet}
				<TableShell density="compact">
					<table aria-label={nav('items.usageRequests')}>
						<thead>
							<tr>
								<th scope="col">{t('admin.instance')}</th>
								<th scope="col">{t('admin.projectId')}</th>
								<th scope="col">{t('requestedBy')}</th>
								<th scope="col">{t('admin.requestedAt')}</th>
								<th scope="col">{t('requestedExpiry')}</th>
								<th scope="col">{t('requestReason')}</th>
								<th scope="col">{t('admin.status')}</th>
								<th scope="col">{t('admin.actions')}</th>
							</tr>
						</thead>
						<tbody>
							{#if !rows?.length}<TablePlaceholderRow colspan={8}>{@render requestState()}</TablePlaceholderRow>{/if}
							{#each rows ?? [] as row (row.id)}
								<tr>
									<th scope="row"><div class="min-w-28 max-w-48 py-2">{@render instance(row)}</div></th>
									<td><div class="max-w-40 break-all font-mono text-xs">{row.project_id}</div></td>
									<td><div class="max-w-40 break-all font-mono text-xs">{row.requested_by}</div></td>
									<td><div class="min-w-24 max-w-36">{@render timestamp(row.requested_at)}</div></td>
									<td><div class="min-w-24 max-w-36">{@render timestamp(row.expires_at)}</div></td>
									<td><div class="min-w-28 max-w-64 whitespace-pre-wrap py-2">{row.reason}</div></td>
									<td><div class="max-w-40">{@render status(row)}</div></td>
									<td>{#if canReview(row)}{@render rowActions(row)}{/if}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</TableShell>
			</ResponsiveTable>
		{#if nextCursor}
			<Button variant="secondary" disabled={loading || reviewing} onclick={() => void load(nextCursor)}>{t('loadMore')}</Button>
		{/if}
	</section>
</PageShell>
