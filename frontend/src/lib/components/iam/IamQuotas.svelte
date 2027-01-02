<script lang="ts">
	import type { TableViewState } from '$lib/utils/tableView.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import type { IamSession } from '$lib/api/domainIam';
	import { workspaceIam, quotaBlocked, projectQuotaFields, clearedFields, domainRoom, nativeQuotaKey, type DomainBudgets, type ProjectQuotas, type QuotaField, type QuotaMap, type QuotaResult, type QuotaSection } from '$lib/api/workspaceIam';
	import { quotaAmount, quotaFailure, quotaFieldLabel, serviceFailures } from './quotaMessages';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { t as a } from '$lib/i18n/ns/admin-identity';
	import { t as iam } from '$lib/i18n/ns/domain-iam';
	import { t } from '$lib/i18n/ns/workspace-iam';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import QuotaEditor from './QuotaEditor.svelte';
	import BudgetSummary from './BudgetSummary.svelte';
	import ComputePoolPanel from './ComputePoolPanel.svelte';
	import GpuQuotaRequests from './GpuQuotaRequests.svelte';
	import { t as gpuT } from '$lib/i18n/ns/gpu-quota-requests';
	let { session, blocked = false, onDenied, projectPage = false, initialProject = '' }: { session: IamSession; blocked?: boolean; onDenied: () => void; /** Project editing comes first. */ projectPage?: boolean; initialProject?: string } = $props();
	const client = untrack(() => workspaceIam(session));
	let live = true;
	let generation = 0;
	let started = false;
	let data = $state<DomainBudgets | null>(null);
	let native = $state<ProjectQuotas | null>(null);
	let loading = $state(true);
	let busy = $state(false);
	let error = $state('');
	let outcome = $state('');
	let unfinished = $state<string[]>([]);
	let reloadRequired = $state(false);
	let editor = $state<'defaults' | 'project'>(untrack(() => projectPage ? 'project' : 'defaults'));
	let project = $state(untrack(() => initialProject));
	// A linked project that is not in this domain is reported, never replaced by another.
	let missing = $state(false);
	let editorRevision = $state(0);
	let requestsOpen = $state(false);
	function fail(cause: unknown) {
		if (!live || !session.isCurrent()) return;
		error = quotaFailure(cause);
		if (cause instanceof ApiError && cause.status === 403) onDenied();
	}
	function accept(snapshot: DomainBudgets) {
		if (snapshot.domain_id !== session.domainId || snapshot.enforcement_scope !== 'afterglow_project_allocations') throw new Error(t('scopeMismatch'));
		data = snapshot;
		if (!snapshot.projects.some(row => row.id === project)) {
			missing = !!project && project === initialProject;
			project = missing ? '' : snapshot.projects[0]?.id ?? '';
		}
	}
	async function load() {
		if (busy || blocked || !session.isCurrent()) return;
		const pending = ++generation;
		loading = true; error = ''; unfinished = []; native = null;
		try {
			const snapshot = await client.budgets();
			if (!live || pending !== generation) return;
			accept(snapshot); reloadRequired = false; editorRevision++;
			if (editor === 'project') await loadProject();
		} catch (cause) { if (pending === generation) { reloadRequired = true; fail(cause); } }
		finally { if (live && pending === generation) loading = false; }
	}
	async function loadProject() {
		if (blocked || busy || !session.isCurrent()) return;
		const target = project; const pending = ++generation;
		native = null; loading = true; error = '';
		try {
			if (target) {
				const result = await client.project(target);
				if (!live || pending !== generation) return;
				if (result.project_id !== target) throw new Error(t('scopeMismatch'));
				native = result;
			}
			editorRevision++;
		} catch (cause) { if (pending === generation) { reloadRequired = true; fail(cause); } }
		finally { if (live && pending === generation) loading = false; }
	}
	function projectValues(): QuotaMap {
		const values: QuotaMap = {};
		for (const [section, fields] of Object.entries(projectQuotaFields)) for (const field of fields) {
			const entry = native?.[section as QuotaSection]?.[nativeQuotaKey(field)];
			if (entry) values[field] = entry.limit;
		}
		return values;
	}
	/** The room left for this project, so a manager sees the bound before the server refuses. */
	const notes = $derived.by(() => {
		const result: Partial<Record<QuotaField, string>> = {};
		if (!data) return result;
		for (const field of Object.values(projectQuotaFields).flat()) {
			if (editor === 'defaults') {
				const ceiling = data.ceilings[field];
				if (ceiling != null && ceiling !== -1) result[field] = t('domainLimitNote', { value: quotaAmount(ceiling) });
				continue;
			}
			const room = domainRoom(data, project, field);
			if (room !== undefined) result[field] = room === null ? t('roomUnknown') : t('roomWithin', { value: quotaAmount(room) });
		}
		return result;
	});
	function report(result: QuotaResult, saved: string) {
		outcome = result.status === 'updated' ? saved : result.status === 'partial' ? t('partialOutcome') : t('unknownOutcome');
		unfinished = serviceFailures(result.errors);
	}
	async function retry(operationId: string) {
		if (!live || blocked || busy || loading || !data || reloadRequired || !session.isCurrent() || !session.canSubmit()) return;
		busy = true; error = ''; outcome = ''; unfinished = [];
		try {
			const result = await client.retry(operationId);
			if (!live) return;
			if (result.domain_id !== session.domainId) throw new Error(t('scopeMismatch'));
			report(result, t('retryDone'));
		} catch (cause) { fail(cause); }
		finally { if (live) { busy = false; reloadRequired = true; native = null; editorRevision++; } }
	}
	async function save(values: QuotaMap) {
		if (!live || blocked || busy || loading || !data || quotaBlocked(data) || reloadRequired || !session.isCurrent() || !session.canSubmit()) return;
		const target = project; const mode = editor;
		const shown: QuotaMap = {}, below: QuotaField[] = [];
		if (mode === 'project') {
			const current = projectValues();
			for (const [section, fields] of Object.entries(projectQuotaFields)) for (const field of fields) {
				const value = values[field];
				if (value == null) continue;
				if (current[field] != null) shown[field] = current[field];
				const used = native?.[section as QuotaSection]?.[nativeQuotaKey(field)]?.in_use;
				if (value !== -1 && used != null && value < used) below.push(field);
			}
		}
		if (below.length && !await confirmDialog(a('quotaPage.belowUse', { fields: below.map(quotaFieldLabel).join(', ') }), { confirmLabel: a('quotaPage.belowUseConfirm') })) return;
		if (!live || busy || loading || reloadRequired || target !== project || mode !== editor || !session.canSubmit()) return;
		busy = true; error = ''; outcome = ''; unfinished = [];
		try {
			if (mode === 'defaults') { accept(await client.defaults(data.revision, values, clearedFields(data.defaults, values))); outcome = t('defaultsSaved'); }
			else {
				const result = await client.saveProject(target, values, shown);
				if (!live) return;
				if (result.domain_id !== session.domainId || result.project_id !== target) throw new Error(t('scopeMismatch'));
				report(result, t('projectSaved'));
			}
		} catch (cause) { fail(cause); outcome = cause instanceof ApiError && cause.status < 500 ? '' : t('unknownOutcome'); }
		finally { if (live) { busy = false; reloadRequired = true; native = null; editorRevision++; } }
	}
	$effect(() => { if (!blocked) untrack(() => { if (!started && session.isCurrent()) { started = true; void load(); } }); });
	onDestroy(() => { live = false; generation++; data = null; native = null; });
	let quotaViewState = $state<{ searches: Record<string, string>; sections: Record<string, TableViewState> }>({ searches: {}, sections: {} });
</script>

{#snippet gpuLimits()}
	<ComputePoolPanel domainId={session.domainId} {session} {blocked} />
	<details bind:open={requestsOpen} class="min-w-0">
		<summary class="min-h-11 cursor-pointer py-2 text-sm font-semibold text-ink-0">{gpuT('title')} · {gpuT('history')}</summary>
		{#if requestsOpen}<GpuQuotaRequests {session} {blocked} {onDenied} />{/if}
	</details>
{/snippet}

<div class="space-y-4">
	{#if !projectPage}{@render gpuLimits()}{/if}
	<div class="flex flex-wrap items-center gap-2"><h2 class="mr-auto text-lg font-semibold text-ink-0">{t('monitoringAllocation')}</h2><Button variant="secondary" disabled={blocked || loading || busy} onclick={load}>{t('reload')}</Button></div>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	{#if outcome}<Alert tone={reloadRequired ? 'warning' : 'info'}>{outcome}{#if unfinished.length}<ul class="mt-2 list-disc pl-5">{#each unfinished as line}<li>{line}</li>{/each}</ul>{/if}</Alert>{/if}
	{#if reloadRequired}<Alert tone="warning">{t('reloadRequired')}</Alert>{/if}
	{#if loading}<LoadingState variant={data ? 'inline' : 'surface'} label={t('loading')}  />{/if}
	{#if missing}<Alert tone="warning">{iam('quotaProjectMissing')}</Alert>{/if}
	{#if data}
		{#if !projectPage}<BudgetSummary {data} busy={blocked || busy || loading || reloadRequired} onRetry={retry} />{/if}
		<div class="flex flex-wrap gap-2"><Button variant={editor === 'defaults' ? 'secondary' : 'ghost'} disabled={busy || loading || blocked || reloadRequired} onclick={() => { quotaViewState = { searches: {}, sections: {} }; editor = 'defaults'; native = null; editorRevision++; }}>{t('editDefaults')}</Button><Button variant={editor === 'project' ? 'secondary' : 'ghost'} disabled={busy || loading || blocked || reloadRequired} onclick={() => { quotaViewState = { searches: {}, sections: {} }; editor = 'project'; void loadProject(); }}>{t('editProject')}</Button></div>
		{#if editor === 'defaults'}<p class="text-sm text-ink-2">{t('defaultsHelp')}</p>
		{:else}<SelectInput bind:value={project} ariaLabel={t('project')} disabled={busy || loading || blocked || reloadRequired} onchange={() => { missing = false; quotaViewState = { searches: {}, sections: {} }; void loadProject(); }}><option value="">{t('chooseProject')}</option>{#each data.projects as row (row.id)}<option value={row.id}>{row.name || row.id} · {row.id}{row.enabled ? '' : ` · ${t('disabled')}`}</option>{/each}</SelectInput>{/if}
		{#if !reloadRequired && (editor === 'defaults' || native)}
			{#key `${editor}:${project}:${editorRevision}`}<QuotaEditor viewState={quotaViewState} {notes} values={editor === 'defaults' ? data.defaults : projectValues()} {native} projectMode={editor === 'project'} disabled={blocked || busy || loading || quotaBlocked(data)} onSave={save} />{/key}
		{/if}
		{#if projectPage}<BudgetSummary {data} busy={blocked || busy || loading || reloadRequired} onRetry={retry} />{/if}
	{/if}
	{#if projectPage}{@render gpuLimits()}{/if}
</div>
