<script lang="ts">
	import type { TableViewState } from '$lib/utils/tableView.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { ApiError } from '$lib/api/client';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { adminDomainBudgets, clearedFields, quotaBlocked, quotaFields, type DomainBudgets, type QuotaField, type QuotaMap } from '$lib/api/workspaceIam';
	import { quotaAmount, quotaFailure, quotaFieldLabel, serviceFailures } from '$lib/components/iam/quotaMessages';
	import { t } from '$lib/i18n/ns/workspace-iam';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import PageShell from '$lib/components/ui/PageShell.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import BudgetSummary from '$lib/components/iam/BudgetSummary.svelte';
	import QuotaEditor from '$lib/components/iam/QuotaEditor.svelte';
	let { domainId, embedded = false, onSaved }: { domainId: string; /** The caller already provides the page frame. */ embedded?: boolean; onSaved?: () => void } = $props();
	let data = $state<DomainBudgets | null>(null);
	let loading = $state(false);
	let busy = $state(false);
	let error = $state('');
	let outcome = $state('');
	let unfinished = $state<string[]>([]);
	let reloadRequired = $state(false);
	let confirmed = $state<Record<string, boolean>>({});
	let revision = $state(0);
	const authority = $derived(JSON.stringify([$auth.sessionId, $auth.userId, $auth.domainId, $auth.projectId, $auth.isSystemAdmin, $authReady, $projectSwitching, domainId]));
	let verified = $state('');
	let live = true;
	onDestroy(() => { live = false; });
	function client() {
		const owner = authority; const target = domainId;
		return adminDomainBudgets(target, {
			token: () => $auth.token ?? '', projectId: () => $auth.projectId ?? undefined,
			isCurrent: () => live && authority === owner && domainId === target && $authReady && !$projectSwitching && $auth.isSystemAdmin === true && !!$auth.token
		});
	}
	function accept(snapshot: DomainBudgets) {
		if (snapshot.domain_id !== domainId || snapshot.enforcement_scope !== 'afterglow_project_allocations') throw new Error(t('scopeMismatch'));
		data = snapshot;
	}
	$effect(() => {
		const owner = authority; const pending = revision;
		let live = true;
		untrack(() => { if (verified !== owner) { data = null; verified = ''; quotaViewState = { searches: {}, sections: {} }; } loading = true; busy = false; error = ''; confirmed = {}; reloadRequired = false; outcome = ''; unfinished = []; });
		if (!untrack(() => $authReady && !$projectSwitching && $auth.isSystemAdmin && !!$auth.token)) { untrack(() => { loading = false; error = t('denied'); }); return; }
		untrack(() => client().load()).then(snapshot => {
			if (live && authority === owner && revision === pending) { accept(snapshot); verified = owner; }
		}).catch(cause => {
			if (live && authority === owner) { error = quotaFailure(cause); reloadRequired = true; }
		}).finally(() => { if (live && authority === owner) loading = false; });
		return () => { live = false; };
	});
	/** Changed limits below what projects already hold, or next to an unlimited project. */
	function belowAllocation(snapshot: DomainBudgets, values: QuotaMap) {
		return Object.values(quotaFields).flat().filter(field => {
			const value = values[field], allocated = snapshot.allocations[field];
			if (value == null || value === -1 || value === snapshot.ceilings[field] || !allocated) return false;
			return allocated.status === 'unlimited' || (allocated.limit != null && allocated.limit > value);
		});
	}
	const notes = $derived.by(() => {
		const result: Partial<Record<QuotaField, string>> = {};
		if (data) for (const field of Object.values(quotaFields).flat()) {
			const allocated = data.allocations[field];
			if (allocated) result[field] = t('allocatedUse', { allocated: quotaAmount(allocated.limit), used: quotaAmount(data.usage?.[field]?.in_use) });
		}
		return result;
	});
	async function save(values: QuotaMap) {
		if (busy || loading || !data || quotaBlocked(data) || reloadRequired || verified !== authority) return;
		const owner = authority, current = data;
		const below = belowAllocation(current, values);
		if (below.length && !await confirmDialog(t('confirmLower', { fields: below.map(quotaFieldLabel).join(', ') }), { confirmLabel: t('confirmLowerAction') })) return;
		if (busy || owner !== authority || data !== current) return;
		busy = true; error = ''; outcome = ''; unfinished = [];
		try { const snapshot = await client().save(current.revision, values, { confirmOverAllocation: below.length > 0, cleared: clearedFields(current.ceilings, values) }); if (owner === authority) { accept(snapshot); outcome = t('budgetSaved'); onSaved?.(); } }
		catch (cause) { if (owner === authority) { error = quotaFailure(cause); outcome = cause instanceof ApiError && cause.status < 500 ? '' : t('unknownOutcome'); } }
		finally { if (owner === authority) { busy = false; reloadRequired = true; } }
	}
	async function retry(operationId: string) {
		if (busy || loading || !data || reloadRequired || verified !== authority) return;
		const owner = authority;
		busy = true; error = ''; outcome = ''; unfinished = [];
		try {
			const result = await client().retry(operationId);
			if (owner !== authority) return;
			outcome = result.status === 'updated' ? t('retryDone') : result.status === 'partial' ? t('partialOutcome') : t('unknownOutcome');
			unfinished = serviceFailures(result.errors);
		} catch (cause) { if (owner === authority) error = quotaFailure(cause); }
		finally { if (owner === authority) { busy = false; reloadRequired = true; } }
	}
	async function reconcile(operationId: string) {
		if (busy || loading || reloadRequired || !confirmed[operationId] || verified !== authority || !data?.operations.some(row => row.id === operationId && ['applying', 'unknown', 'partial'].includes(row.status))) return;
		const owner = authority;
		busy = true; error = ''; outcome = '';
		try { const snapshot = await client().reconcile(operationId); if (owner === authority) { accept(snapshot); outcome = t('reconciledOutcome'); onSaved?.(); } }
		catch (cause) { if (owner === authority) { error = quotaFailure(cause); outcome = t('unknownOutcome'); } }
		finally { if (owner === authority) { busy = false; reloadRequired = true; confirmed = {}; } }
	}
	let quotaViewState = $state<{ searches: Record<string, string>; sections: Record<string, TableViewState> }>({ searches: {}, sections: {} });
</script>

{#snippet body()}
	<div class="space-y-4">
		<div class="flex flex-wrap items-center gap-2"><h2 class="mr-auto text-lg font-semibold text-ink-0">{t('domainBudget')}</h2><Button variant="secondary" disabled={loading || busy} onclick={() => revision++}>{t('reload')}</Button></div>
		<Alert tone="info">{t('adminHelp')}</Alert>
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		{#if outcome}<Alert tone="warning">{outcome}{#if unfinished.length}<ul class="mt-2 list-disc pl-5">{#each unfinished as line}<li>{line}</li>{/each}</ul>{/if}</Alert>{/if}
		{#if reloadRequired}<Alert tone="warning">{t('reloadRequired')}</Alert>{/if}
		{#if loading}<LoadingState variant="section" label={t('loading')} />{/if}
		{#if data && verified === authority}
			<BudgetSummary {data} busy={busy || loading || reloadRequired} onRetry={retry} />
			{#each data.operations.filter(row => ['applying', 'unknown', 'partial'].includes(row.status)) as operation (operation.id)}
				<section class="space-y-3 rounded-lg border border-line p-4">
					<h3 class="text-sm font-semibold text-ink-0 [overflow-wrap:anywhere]">{t('reconcile')} · {operation.id}</h3>
					<p class="text-sm text-ink-2">{t('reconcileHelp')}</p>
					<label class="flex items-start gap-2 text-sm text-ink-1"><input type="checkbox" bind:checked={confirmed[operation.id]} disabled={busy || reloadRequired} />{t('settledConfirm')}</label>
					<Button variant="secondary" disabled={busy || reloadRequired || !confirmed[operation.id]} onclick={() => reconcile(operation.id)}>{t('reconcile')}</Button>
				</section>
			{/each}
			{#if !reloadRequired}{#key `${authority}:${revision}`}<QuotaEditor viewState={quotaViewState} {notes} values={data.ceilings} disabled={busy || loading || quotaBlocked(data)} onSave={save} />{/key}{/if}
		{/if}
	</div>
{/snippet}

{#if embedded}{@render body()}{:else}<PageShell>{@render body()}</PageShell>{/if}
