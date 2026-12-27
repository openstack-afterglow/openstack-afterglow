<script lang="ts">
	import ReorderHandle from '$lib/components/ui/ReorderHandle.svelte';
	import { moveItem, reorderable } from '$lib/utils/reorder';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { auth } from '$lib/stores/auth';
	import { api, ApiError } from '$lib/api/client';
	import { t } from '$lib/i18n/ns/admin-chat';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import Modal from '$lib/components/ui/Modal.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import { allowedDeviceUri, comparePoolOrder, eligibility, eligibilityDraft, localTimestamp, safeEndpoint, sumLedgerCosts, summarizeAccountUsage, type RelayPage, type AccountProvider, type ProviderAccount, type ProviderCredential, type AccountUsage, type DeviceAttempt, type ProbeModel, type ProbeResult, type PoolEntry } from './providerAccounts';

	type UsageSummary = ReturnType<typeof summarizeAccountUsage>;
	type UsageRead = { status: 'loading' | 'failed' } | { status: 'loaded'; summary: UsageSummary };
	type CredentialTarget = { account: ProviderAccount; credential: ProviderCredential };

	let { provider, token, projectId, onupdated }: { provider: AccountProvider; token?: string; projectId?: string; onupdated?: () => void | Promise<void> } = $props();
	let open = $state(false);
	let accounts = $state<ProviderAccount[]>([]);
	let loading = $state(false);
	let busy = $state(false);
	let error = $state('');
	let policy = $state<NonNullable<AccountProvider['selection_policy']>>('priority');
	let savedPolicy = $state<AccountProvider['selection_policy']>();
	let selected = $state('');
	let orderStatus = $state('');
	let usage = $state<Record<number, UsageRead>>({});
	let histories = $state<Record<number, RelayPage>>({});
	let historyErrors = $state<Record<number, string>>({});
	let historyLoading = $state<number | null>(null);
	let listFailed = $state(false);
	let editor = $state<{ kind: 'account' | 'credential'; accountId?: number; credentialId?: number } | null>(null);
	let name = $state('');
	let priority = $state('0');
	let weight = $state('1');
	let modelIds = $state('');
	let operations = $state('');
	let quotaGroup = $state('');
	let secret = $state('');
	let keySource = $state('preserve');
	let environment = $state('');
	let expiry = $state('');
	let cooldown = $state('');
	let authTarget = $state<CredentialTarget | null>(null);
	let attempt = $state<DeviceAttempt | null>(null);
	let tokenSecret = $state('');
	let tokenExpiry = $state('');
	let probeTarget = $state<CredentialTarget | null>(null);
	let probeModels = $state<ProbeModel[]>([]);
	let probeModel = $state('');
	let probeResult = $state<ProbeResult | null>(null);
	let probeResults = $state<Record<string, ProbeResult>>({});
	let probeModelFingerprint = '';
	let epoch = 0;
	let readGeneration = 0;
	let destroyed = false;
	let authIdentity = '';
	let propScopeIdentity = '';
	let pollTimer: ReturnType<typeof setTimeout> | undefined;
	const mode = $derived(provider.auth_mode ?? 'api_key');
	const credentials = $derived(accounts.flatMap((account) => account.credentials.map((credential) => ({ account, credential }))));
	const providerMonthCost = $derived.by(() => {
		const firstAccount = accounts[0];
		if (!firstAccount) return null;
		const first = usage[firstAccount.id];
		if (first?.status !== 'loaded' || !first.summary.period) return null;
		const { start, end } = first.summary.period;
		return sumLedgerCosts(accounts.map(({ id }) => {
			const read = usage[id];
			if (read?.status !== 'loaded' || read.summary.period?.start !== start || read.summary.period.end !== end) return null;
			return read.summary.monthCost;
		}));
	});
	const inputClass = 'w-full rounded-lg border border-[var(--color-line-2)] bg-[var(--color-surface-sunken)] px-3 py-2 text-sm text-[var(--color-ink-0)]';

	function stopPolling() { if (pollTimer !== undefined) clearTimeout(pollTimer); pollTimer = undefined; }
	function clearEditor() { editor = null; secret = ''; environment = ''; name = ''; expiry = ''; cooldown = ''; }
	function clearAuth() { stopPolling(); authTarget = null; attempt = null; tokenSecret = ''; tokenExpiry = ''; }
	function probeKey(credential: ProviderCredential) { return `${credential.id}:${credential.generation}`; }
	function clearProbe(invalidate = false) { probeTarget = null; probeModels = []; probeModel = ''; probeResult = null; if (invalidate) probeResults = {}; }
	function reset() { ++epoch; ++readGeneration; open = false; accounts = []; usage = {}; histories = {}; historyErrors = {}; historyLoading = null; listFailed = false; loading = false; busy = false; error = ''; orderStatus = ''; clearEditor(); clearAuth(); clearProbe(true); probeModelFingerprint = ''; }
	function focusPanel(node: HTMLElement) { node.focus(); }
	const unsubscribe = auth.subscribe((state) => {
		const identity = JSON.stringify([state.token, state.projectId, state.userId, state.sessionId, state.identityDomainId, state.domainId, state.isSystemAdmin, state.roles]);
		if (identity !== authIdentity) { authIdentity = identity; reset(); }
	});
	$effect(() => {
		savedPolicy = provider.selection_policy;
		const identity = JSON.stringify([provider.id, provider.auth_mode, provider.provider_type, provider.api_base, provider.is_active, token, projectId]);
		if (identity === propScopeIdentity) return;
		propScopeIdentity = identity;
		untrack(reset);
	});
	onDestroy(() => { destroyed = true; reset(); unsubscribe(); });

	function context() {
		const generation = epoch, providerId = provider.id, requestToken = token, requestProject = projectId, identity = authIdentity;
		return { base: `/api/v1/chat/admin/providers/${providerId}`, token: requestToken, project: requestProject,
			current: () => !destroyed && open && epoch === generation && provider.id === providerId && token === requestToken && projectId === requestProject && identity === authIdentity };
	}
	// Only status codes are surfaced: upstream error bodies may echo a submitted secret.
	function failure(caught: unknown) { return caught instanceof ApiError ? t('accounts.requestFailed', { status: caught.status }) : t('accounts.networkError'); }
	function timestamp(value: string) { if (!value) return null; const date = new Date(value); if (!Number.isFinite(date.getTime())) throw new Error('timestamp'); return date.toISOString(); }
	function displayTime(value: string | null) { return value ? new Date(value).toLocaleString(intlLocale()) : t('accounts.unset'); }
	function registrationTime(value: string | undefined) {
		return value && Number.isFinite(Date.parse(value)) ? displayTime(value) : t('accounts.unknownValue');
	}
	function monthLabel(period: UsageSummary['period']) {
		if (!period) return t('accounts.thisMonth');
		const format = new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeZone: period.timezone });
		return t('accounts.monthPeriod', { start: format.format(period.start), end: format.format(period.end - 1), timezone: period.timezone });
	}
	function displayLedgerAmount(cost: string | null) {
		return cost === null ? t('accounts.unknownValue') : t('accounts.usdAmount', { cost });
	}
	function displayUsage(figures: { requests: number; input: number; output: number; cost: string } | null | undefined) {
		if (!figures) return t('accounts.unknownValue');
		const number = new Intl.NumberFormat(intlLocale());
		return t('accounts.usageFigures', { requests: number.format(figures.requests), input: number.format(figures.input), output: number.format(figures.output), cost: figures.cost });
	}
	function accountIdentity(account: ProviderAccount) {
		return t('accounts.accountIdentity', { name: account.name, id: account.id });
	}
	function credentialIdentity(credential: ProviderCredential) {
		return t('accounts.credentialIdentity', { name: credential.name, id: credential.id });
	}
	function credentialPathIdentity(account: ProviderAccount, credential: ProviderCredential) {
		return t('accounts.credentialPathIdentity', { account: accountIdentity(account), credential: credentialIdentity(credential) });
	}
	function displayKeyHint(credential: ProviderCredential) {
		const hint = credential.key_hint;
		return credential.auth_mode === 'api_key' && credential.api_key_source === 'database' && hint && /^(?:.{4}|.{10})•{8}$/u.test(hint) ? hint : '—';
	}
	function credentialPath(accountId: number, credentialId: number) { return `/accounts/${accountId}/credentials/${credentialId}`; }
	async function load() {
		const ctx = context(), request = ++readGeneration;
		clearProbe(true); usage = {}; histories = {}; historyErrors = {}; historyLoading = null;
		loading = true; listFailed = false;
		try {
			const result = await api.get<ProviderAccount[]>(`${ctx.base}/accounts`, ctx.token, ctx.project);
			if (ctx.current() && request === readGeneration) {
				const ordered = result
					.map((account) => ({ ...account, credentials: [...account.credentials].sort(comparePoolOrder) }))
					.sort(comparePoolOrder);
				accounts = ordered;
				void loadAllUsage(ordered, ctx, request);
			}
		} catch (caught) { if (ctx.current() && request === readGeneration) { error = caught instanceof ApiError && caught.status === 404 ? t('accounts.poolUnavailable') : failure(caught); listFailed = true; } }
		finally { if (ctx.current() && request === readGeneration) loading = false; }
	}
	export function show() {
		reset(); open = true; savedPolicy = provider.selection_policy; policy = savedPolicy ?? 'priority';
		selected = provider.selected_credential_id?.toString() ?? ''; void load();
	}
	function close() { reset(); }
	async function mutate(action: (ctx: ReturnType<typeof context>) => Promise<unknown>, after?: () => void) {
		if (busy || !open || !token) return;
		const ctx = context(); busy = true; error = ''; clearProbe(true);
		try {
			await action(ctx);
			if (!ctx.current()) return;
			after?.();
			await load();
			if (ctx.current()) await onupdated?.();
		} catch (caught) { if (ctx.current()) error = failure(caught); }
		finally { if (ctx.current()) busy = false; }
	}
	function editAccount(account?: ProviderAccount) {
		if (busy) return; clearAuth(); clearEditor(); clearProbe(true); error = '';
		editor = { kind: 'account', accountId: account?.id };
		name = account?.name ?? ''; priority = String(account?.priority ?? 0); weight = String(account?.weight ?? 1);
		modelIds = eligibilityDraft(account?.allowed_model_ids ?? null); operations = eligibilityDraft(account?.allowed_capabilities ?? null); quotaGroup = account?.quota_group ?? '';
	}
	function editCredential(accountId: number, credential?: ProviderCredential) {
		if (busy) return; clearAuth(); clearEditor(); clearProbe(true); error = '';
		editor = { kind: 'credential', accountId, credentialId: credential?.id };
		name = credential?.name ?? ''; priority = String(credential?.priority ?? 0); weight = String(credential?.weight ?? 1);
		modelIds = eligibilityDraft(credential?.allowed_model_ids ?? null); operations = eligibilityDraft(credential?.allowed_capabilities ?? null);
		expiry = localTimestamp(credential?.expires_at ?? null); cooldown = localTimestamp(credential?.cooldown_until ?? null);
		keySource = credential ? 'preserve' : 'stored'; environment = credential?.api_key_env ?? '';
	}
	async function saveEntry(event: SubmitEvent) {
		event.preventDefault(); if (!editor || busy) return;
		const target = editor;
		let body: Record<string, unknown>;
		try {
			if (!name.trim() || name.trim().length > 100 || !/^\d+$/.test(priority) || !/^\d+$/.test(weight) || Number(priority) > 2147483647 || Number(weight) < 1 || Number(weight) > 2147483647) throw new Error('validation');
			body = { name: name.trim(), priority: Number(priority), weight: Number(weight), allowed_model_ids: eligibility(modelIds, true), allowed_capabilities: eligibility(operations) };
			if (target.kind === 'account') { if (quotaGroup.length > 100) throw new Error('quota'); body.quota_group = quotaGroup.trim() || null; }
			else {
				body.expires_at = timestamp(expiry); body.cooldown_until = timestamp(cooldown);
				if (mode === 'api_key' && keySource !== 'preserve') {
					if (keySource === 'stored' && !secret.trim()) throw new Error('secret');
					if (keySource === 'environment' && !/^[A-Z_][A-Z0-9_]{0,127}$/.test(environment.trim())) throw new Error('environment');
					body.api_key = keySource === 'stored' ? secret.trim() : null;
					body.api_key_env = keySource === 'environment' ? environment.trim() : null;
				}
			}
		} catch { error = t('accounts.validation'); return; }
		secret = '';
		const suffix = target.kind === 'account' ? `/accounts${target.accountId ? `/${target.accountId}` : ''}` : `/accounts/${target.accountId}/credentials${target.credentialId ? `/${target.credentialId}` : ''}`;
		await mutate((ctx) => target.kind === 'account' ? target.accountId ? api.patch(`${ctx.base}${suffix}`, body, ctx.token, ctx.project) : api.post(`${ctx.base}${suffix}`, body, ctx.token, ctx.project) : target.credentialId ? api.patch(`${ctx.base}${suffix}`, body, ctx.token, ctx.project) : api.post(`${ctx.base}${suffix}`, body, ctx.token, ctx.project), clearEditor);
	}
	async function remove(account: ProviderAccount, credential?: ProviderCredential) {
		if (busy) return;
		const ctx = context();
		if (!(await confirmDialog(t(credential ? 'accounts.confirmCredentialDelete' : 'accounts.confirmAccountDelete', { name: credential ? credentialPathIdentity(account, credential) : accountIdentity(account) }))) || !ctx.current()) return;
		const suffix = credential ? credentialPath(account.id, credential.id) : `/accounts/${account.id}`;
		await mutate((request) => api.delete(`${request.base}${suffix}`, request.token, request.project), () => { clearEditor(); clearAuth(); });
	}
	async function savePolicy() {
		if (policy === 'explicit' && !credentials.some(({ credential }) => String(credential.id) === selected)) { error = t('accounts.selectCredential'); return; }
		const nextPolicy = policy;
		await mutate((ctx) => api.patch(ctx.base, { selection_policy: nextPolicy, selected_credential_id: nextPolicy === 'explicit' ? Number(selected) : null }, ctx.token, ctx.project), () => { savedPolicy = nextPolicy; });
	}
	function reorder(from: number, destination: number, account?: ProviderAccount, dropped = false) {
		const siblings: PoolEntry[] = account?.credentials ?? accounts;
		if (busy || loading || listFailed || from === destination || destination < 0 || destination >= siblings.length) return;
		const sorted = moveItem(siblings, from, destination);
		const moved = sorted[destination];
		orderStatus = '';
		// A dropped row stays in its gap while saving; a failed save reloads the stored order.
		if (dropped && account) account.credentials = sorted as ProviderCredential[];
		else if (dropped) accounts = sorted as ProviderAccount[];
		void mutate(async (ctx) => {
			try {
				for (const [priority, entry] of sorted.entries()) {
					if (!ctx.current()) return;
					if (entry.priority !== priority) {
						const path = account ? credentialPath(account.id, entry.id) : `/accounts/${entry.id}`;
						await api.patch(`${ctx.base}${path}`, { priority }, ctx.token, ctx.project);
					}
				}
			} catch (caught) {
				// Individual PATCHes are not atomic; reload any changes that landed.
				if (ctx.current()) await load();
				throw caught;
			}
		}, () => { orderStatus = t('accounts.reordered', { name: moved.name, order: destination + 1 }); });
	}
	function saveWeight(event: SubmitEvent, entry: PoolEntry, account?: ProviderAccount) {
		event.preventDefault();
		if (busy || loading || listFailed || savedPolicy !== 'weighted') return;
		const form = event.currentTarget as HTMLFormElement;
		const next = Number(new FormData(form).get('weight'));
		if (!Number.isInteger(next) || next < 1 || next > 2147483647) { error = t('accounts.validation'); return; }
		if (next === entry.weight) return;
		const path = account ? credentialPath(account.id, entry.id) : `/accounts/${entry.id}`;
		void mutate((ctx) => api.patch(`${ctx.base}${path}`, { weight: next }, ctx.token, ctx.project));
	}
	async function loadAllUsage(entries: ProviderAccount[], ctx: ReturnType<typeof context>, request: number) {
		for (const { id } of entries) usage[id] = { status: 'loading' };
		for (const account of entries) {
			if (!ctx.current() || request !== readGeneration) return;
			await loadUsage(account, ctx, request);
		}
	}
	async function loadUsage(account: ProviderAccount, ctx = context(), request = readGeneration) {
		const { id } = account;
		const current = () => ctx.current() && request === readGeneration;
		usage[id] = { status: 'loading' };
		try {
			const result = await api.get<AccountUsage>(`${ctx.base}/accounts/${id}/usage`, ctx.token, ctx.project);
			if (!current()) return;
			if (result.provider_id !== provider.id || result.account_id !== id) throw new Error('usage ownership');
			usage[id] = { status: 'loaded', summary: summarizeAccountUsage(account, result) };
		} catch {
			if (current()) usage[id] = { status: 'failed' };
		}
	}
	function refreshUsage(account: ProviderAccount) {
		if (!busy && !loading && usage[account.id]?.status !== 'loading') void loadUsage(account);
	}
	async function loadHistory(accountId: number, credential: ProviderCredential, more = false) {
		if (busy || historyLoading !== null) return;
		const ctx = context(), request = readGeneration, generation = credential.generation;
		const before = more ? histories[credential.id]?.next_before_id : null;
		historyLoading = credential.id; historyErrors = { ...historyErrors, [credential.id]: '' };
		try {
			const result = await api.get<RelayPage>(`${ctx.base}${credentialPath(accountId, credential.id)}/relays?limit=10${before ? `&before_id=${before}` : ''}`, ctx.token, ctx.project);
			if (ctx.current() && request === readGeneration && accounts.some((account) => account.id === accountId && account.credentials.some((key) => key.id === credential.id && key.generation === generation))) {
				if (result.provider_id !== provider.id || result.account_id !== accountId || result.credential_id !== credential.id || result.boundary !== 'settled_usage') throw new Error('relay ownership');
				histories = { ...histories, [credential.id]: { ...result, items: more ? [...histories[credential.id].items, ...result.items] : result.items } };
			}
		} catch (caught) { if (ctx.current() && request === readGeneration) historyErrors = { ...historyErrors, [credential.id]: failure(caught) }; }
		finally { if (ctx.current() && request === readGeneration) historyLoading = null; }
	}
	async function prepareProbe(account: ProviderAccount, credential: ProviderCredential) {
		if (busy) return;
		clearEditor(); clearAuth(); clearProbe(); error = '';
		const ctx = context();
		probeTarget = { account, credential };
		const target = probeTarget; busy = true;
		try {
			const models = await api.get<ProbeModel[]>('/api/v1/chat/admin/models', ctx.token, ctx.project);
			if (ctx.current() && probeTarget === target) {
				probeModels = models.filter((model) => model.provider_id === provider.id && model.is_active && (model.model_kind ?? 'text') === 'text');
				const fingerprint = JSON.stringify(models.filter((model) => model.provider_id === provider.id));
				if (probeModelFingerprint && fingerprint !== probeModelFingerprint) probeResults = {};
				probeModelFingerprint = fingerprint;
			}
		} catch (caught) { if (ctx.current() && probeTarget === target) { probeResults = {}; error = failure(caught); } }
		finally { if (ctx.current() && probeTarget === target) busy = false; }
	}
	async function runProbe() {
		if (busy || !probeTarget || !probeModels.some((model) => String(model.id) === probeModel)) return;
		const ctx = context(), target = probeTarget, modelId = Number(probeModel);
		busy = true; error = ''; probeResult = null;
		delete probeResults[probeKey(target.credential)];
		try {
			const result = await api.post<ProbeResult>(`${ctx.base}${credentialPath(target.account.id, target.credential.id)}/probe`, { model_id: modelId, generation: target.credential.generation }, ctx.token, ctx.project);
			if (ctx.current() && probeTarget === target && probeModel === String(modelId) && result.generation === target.credential.generation && result.model_id === modelId) {
				probeResult = result;
				probeResults = { ...probeResults, [probeKey(target.credential)]: result };
			}
		} catch (caught) { if (ctx.current() && probeTarget === target) { probeResults = {}; error = failure(caught); } }
		finally { if (ctx.current() && probeTarget === target) busy = false; }
	}
	function authenticate(account: ProviderAccount, credential: ProviderCredential) { if (busy) return; clearEditor(); clearAuth(); clearProbe(true); error = ''; authTarget = { account, credential }; }
	async function saveToken(event: SubmitEvent) {
		event.preventDefault(); if (!authTarget || !tokenSecret.trim()) return;
		let body: { token: string; expires_at: string | null };
		try { body = { token: tokenSecret.trim(), expires_at: timestamp(tokenExpiry) }; } catch { error = t('accounts.validation'); return; }
		const path = credentialPath(authTarget.account.id, authTarget.credential.id); tokenSecret = '';
		await mutate((ctx) => api.put(`${ctx.base}${path}/auth/token`, body, ctx.token, ctx.project), clearAuth);
	}
	async function disconnect(account: ProviderAccount, credential: ProviderCredential) {
		const ctx = context();
		if (busy || !(await confirmDialog(t('accounts.confirmDisconnect', { name: credentialPathIdentity(account, credential) }))) || !ctx.current()) return;
		await mutate((request) => api.delete(`${request.base}${credentialPath(account.id, credential.id)}/auth`, request.token, request.project), clearAuth);
	}
	function schedulePoll() {
		stopPolling(); if (!attempt || attempt.status !== 'pending') return;
		const remaining = Date.parse(attempt.expires_at) - Date.now();
		if (remaining <= 0) { attempt = { ...attempt, status: 'expired', user_code: undefined, verification_uri: undefined }; return; }
		pollTimer = setTimeout(() => void deviceAction('poll'), Math.min(remaining, Math.max(1, attempt.interval_seconds) * 1000));
	}
	async function deviceAction(action: 'start' | 'poll' | 'cancel') {
		if (!authTarget || busy || (action !== 'start' && attempt?.status !== 'pending')) return;
		const ctx = context(), target = authTarget, previous = attempt;
		const path = `${ctx.base}${credentialPath(target.account.id, target.credential.id)}/auth/device`;
		busy = true; error = ''; stopPolling();
		try {
			if (action === 'cancel') {
				await api.delete(`${path}/${encodeURIComponent(previous!.attempt_id)}`, ctx.token, ctx.project);
				if (ctx.current() && authTarget === target) attempt = { ...previous!, status: 'cancelled', user_code: undefined, verification_uri: undefined };
			} else {
				const result = await api.post<DeviceAttempt>(action === 'start' ? path : `${path}/${encodeURIComponent(previous!.attempt_id)}/poll`, {}, ctx.token, ctx.project);
				if (!ctx.current() || authTarget !== target) return;
				attempt = result.status === 'pending' ? { ...previous, ...result } : { ...result, user_code: undefined, verification_uri: undefined };
				if (result.status === 'connected') { await load(); if (ctx.current()) await onupdated?.(); }
				else schedulePoll();
			}
		} catch (caught) { if (ctx.current() && authTarget === target) error = failure(caught); }
		finally { if (ctx.current() && authTarget === target) busy = false; }
	}
</script>

{#snippet setting(label: string, value: string | number, help: string)}
	<div class="min-w-0">
		<dt class="inline font-medium text-[var(--color-ink-0)]">{label}</dt>
		<dd class="inline">
			<span class="ms-1.5 tabular-nums [overflow-wrap:anywhere] text-[var(--color-ink-1)]">{value}</span>
			<span class="mt-0.5 block text-[var(--color-ink-2)]">{help}</span>
		</dd>
	</div>
{/snippet}

{#snippet routingSettings(entry: PoolEntry)}
	{@render setting(t('accounts.priority'), entry.priority, t('accounts.priorityHelp'))}
	{@render setting(t('accounts.weight'), entry.weight, t('accounts.weightHelp'))}
	{@render setting(t('accounts.modelIds'), eligibilityDraft(entry.allowed_model_ids) || t('accounts.unrestricted'), t('accounts.modelIdsHelp'))}
	{@render setting(t('accounts.operations'), eligibilityDraft(entry.allowed_capabilities) || t('accounts.unrestricted'), t('accounts.operationsHelp'))}
{/snippet}

{#snippet orderControls(entry: PoolEntry, index: number, account?: ProviderAccount)}
	<div class="flex items-center gap-1">
		<span class="tabular-nums text-xs text-[var(--color-ink-2)]">{t('accounts.selectionOrder', { order: index + 1 })}</span>
		<button type="button" class="pool-move" aria-label={`${t('pricing.moveUp')}: ${entry.name}`} aria-disabled={busy || loading || listFailed || index === 0} onclick={() => reorder(index, index - 1, account)}>
			<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m4 10 4-4 4 4" /></svg>
		</button>
		<button type="button" class="pool-move" aria-label={`${t('pricing.moveDown')}: ${entry.name}`} aria-disabled={busy || loading || listFailed || index === (account?.credentials.length ?? accounts.length) - 1} onclick={() => reorder(index, index + 1, account)}>
			<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
		</button>
	</div>
	{#if savedPolicy === 'weighted'}
		<form class="flex flex-wrap items-center gap-1.5" onsubmit={(event) => saveWeight(event, entry, account)}>
			<label class="text-xs text-[var(--color-ink-2)]">
				{t('accounts.weight')}
				<input class="pool-weight" type="number" name="weight" aria-label={`${t('accounts.weight')}: ${entry.name}`} min="1" max="2147483647" step="1" value={entry.weight} required disabled={busy || loading || listFailed} />
			</label>
			<Button size="sm" variant="ghost" type="submit" disabled={busy || loading || listFailed}>{t('accounts.save')}</Button>
		</form>
	{/if}
{/snippet}

<Button variant="outline" size="sm" onclick={show}>{t('accounts.manage')}</Button>
<Modal bind:open onClose={close} ariaLabel={t('accounts.manage')}>
	<div class="max-h-[calc(100dvh-2rem)] w-[min(72rem,calc(100vw-2rem))] max-w-full overflow-y-auto rounded-xl border border-[var(--color-line)] bg-[var(--color-surface-raised)] p-4 sm:p-6">
		<div class="flex items-start justify-between gap-3"><div><h3 class="text-base font-semibold text-[var(--color-ink-0)]">{t('accounts.manage')}</h3><p class="mt-1 break-all text-sm text-[var(--color-ink-2)]">{provider.name}</p></div><Button variant="ghost" onclick={close}>{t('configuration.close')}</Button></div>
		{#if mode !== 'api_key'}<Alert tone="warning" class="mt-3">{t('accounts.subscriptionPolicy')}</Alert>{/if}
		{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}
		<p class="sr-only" role="status">{orderStatus}</p>
		<div class="mt-4 flex flex-wrap items-end gap-3">
			<Field label={t('accounts.selectionPolicy')} for="pool-policy"><SelectInput id="pool-policy" bind:value={policy} disabled={busy}><option value="priority">{t('accounts.priorityPolicy')}</option><option value="weighted">{t('accounts.weightedPolicy')}</option><option value="explicit">{t('accounts.explicitPolicy')}</option></SelectInput></Field>
			{#if policy === 'explicit'}<Field label={t('accounts.selectedCredential')} for="pool-credential"><SelectInput id="pool-credential" bind:value={selected} disabled={busy}><option value="">{t('accounts.selectCredential')}</option>{#each credentials as item (item.credential.id)}<option value={String(item.credential.id)}>{credentialPathIdentity(item.account, item.credential)}</option>{/each}</SelectInput></Field>{/if}
			<Button variant="secondary" size="sm" disabled={busy || loading || listFailed} onclick={savePolicy}>{t('accounts.savePolicy')}</Button>
		</div>
		<p class="mt-2 text-xs text-[var(--color-ink-2)]">{t('accounts.strategyHelp')}</p>
		<div class="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-line)] pt-3">
			<p class="text-sm font-medium tabular-nums text-[var(--color-ink-0)]">{t('accounts.providerMonthTotal', { amount: displayLedgerAmount(providerMonthCost) })}</p>
			<div class="flex flex-wrap gap-2"><Button size="sm" disabled={busy || loading || listFailed} onclick={() => editAccount()}>{t('accounts.addAccount')}</Button><Button variant="ghost" size="sm" disabled={busy || loading} onclick={() => { error = ''; void load(); }}>{t('configuration.refreshAll')}</Button></div>
		</div>
		<details class="pool-details mt-1 text-xs text-[var(--color-ink-2)]">
			<summary>{t('accounts.details')}</summary>
			<p>{t('accounts.scopeNotice')}</p><p>{t('accounts.usageNotice')}</p><p>{t('accounts.identityHelp')}</p><p>{t('accounts.policyHelp')}</p><p>{t('accounts.selectionOrderHelp')}</p>
		</details>
		{#if editor}
			<form class="mt-4 space-y-3 rounded-lg border border-[var(--color-line)] p-4" use:focusPanel tabindex="-1" onsubmit={saveEntry} aria-label={t(editor.kind === 'account' ? 'accounts.accountEditor' : 'accounts.credentialEditor')}>
				<h4 class="font-medium text-[var(--color-ink-0)]">{t(editor.kind === 'account' ? 'accounts.accountEditor' : 'accounts.credentialEditor')}</h4>
				<div class="grid gap-3 sm:grid-cols-2">
					<Field label={t('accounts.name')} for="pool-name"><TextInput id="pool-name" bind:value={name} required disabled={busy} /></Field>
					{#if editor.kind === 'account'}<Field label={t('accounts.quotaGroup')} for="pool-quota"><TextInput id="pool-quota" bind:value={quotaGroup} disabled={busy} /></Field>{/if}
					<Field label={t('accounts.priority')} for="pool-priority"><TextInput id="pool-priority" bind:value={priority} disabled={busy} /></Field>
					<Field label={t('accounts.weight')} for="pool-weight"><TextInput id="pool-weight" bind:value={weight} disabled={busy} /></Field>
					<Field label={t('accounts.modelIds')} for="pool-models"><TextInput id="pool-models" bind:value={modelIds} disabled={busy} /></Field>
					<Field label={t('accounts.operations')} for="pool-operations"><TextInput id="pool-operations" bind:value={operations} disabled={busy} /></Field>
					{#if editor.kind === 'credential'}
						<Field label={t('configuration.expirationTime')} for="pool-expiry"><input class={inputClass} id="pool-expiry" type="datetime-local" bind:value={expiry} disabled={busy} /></Field>
						<Field label={t('accounts.cooldown')} for="pool-cooldown"><input class={inputClass} id="pool-cooldown" type="datetime-local" bind:value={cooldown} disabled={busy} /></Field>
						{#if mode === 'api_key'}
							<Field label={t('accounts.keySource')} for="pool-source"><SelectInput id="pool-source" bind:value={keySource} disabled={busy} onchange={() => { secret = ''; }}>{#if editor.credentialId}<option value="preserve">{t('accounts.preserveKey')}</option>{/if}<option value="stored">{t('accounts.storedKey')}</option><option value="environment">{t('accounts.environmentKey')}</option><option value="none">{t('accounts.noKey')}</option></SelectInput></Field>
							{#if keySource === 'stored'}<Field label={t('configuration.apiKey')} for="pool-secret"><TextInput id="pool-secret" type="password" bind:value={secret} disabled={busy} required autocomplete="new-password" /></Field>{:else if keySource === 'environment'}<Field label={t('accounts.environmentName')} for="pool-env"><TextInput id="pool-env" bind:value={environment} disabled={busy} required /></Field>{/if}
						{/if}
					{/if}
				</div>
				<p class="text-xs text-[var(--color-ink-2)]">{t('accounts.eligibilityHelp')}</p>
				<div class="flex flex-wrap justify-end gap-2"><Button variant="secondary" disabled={busy} onclick={clearEditor}>{t('configuration.cancel')}</Button><Button type="submit" disabled={busy} ariaBusy={busy}>{t('accounts.save')}</Button></div>
			</form>
		{/if}
		{#if authTarget}
			<section class="mt-4 space-y-3 rounded-lg border border-[var(--color-line)] p-4" use:focusPanel tabindex="-1" aria-label={t('configuration.subscriptionAuthentication')}>
				<div class="flex justify-between gap-2"><h4 class="break-words font-medium text-[var(--color-ink-0)]">{credentialPathIdentity(authTarget.account, authTarget.credential)}</h4><Button variant="ghost" size="sm" disabled={busy} onclick={clearAuth}>{t('configuration.close')}</Button></div>
				{#if mode === 'anthropic_subscription'}
					<form class="space-y-3" onsubmit={saveToken}>
						<p class="text-xs text-[var(--color-ink-2)]">{t('accounts.claudeTokenHelp')}</p>
						<Field label={t('configuration.claudeSetupToken')} for="pool-token"><TextInput id="pool-token" type="password" bind:value={tokenSecret} required disabled={busy} autocomplete="new-password" /></Field>
						<Field label={t('configuration.expirationTime')} for="pool-token-expiry"><input class={inputClass} id="pool-token-expiry" type="datetime-local" bind:value={tokenExpiry} disabled={busy} /></Field>
						<Button type="submit" disabled={busy || !tokenSecret.trim()} ariaBusy={busy}>{t('configuration.registerToken')}</Button>
					</form>
				{:else}
					<p class="text-xs text-[var(--color-ink-2)]">{t('accounts.deviceCloseNotice')}</p>
					{#if attempt}
						{#if attempt.status === 'pending'}<LoadingState variant="inline" label={t(`accounts.deviceStatus.${attempt.status}`)} />{:else}<p role="status">{t(`accounts.deviceStatus.${attempt.status}`)}</p>{/if}
						<p class="text-xs text-[var(--color-ink-2)]">{t('configuration.credentialExpiry', { v0: displayTime(attempt.expires_at) })}</p>
						{#if attempt.status === 'pending'}
							{#if attempt.user_code}<code class="block break-all rounded-lg bg-[var(--color-surface-sunken)] p-3 text-lg text-[var(--color-ink-0)]">{attempt.user_code}</code>{/if}
							{@const uri = allowedDeviceUri(attempt.verification_uri)}
							{#if uri}<Button variant="secondary" href={uri} target="_blank">{t('configuration.openOpenaiAuthenticationPage')}</Button>{:else if attempt.verification_uri}<Alert tone="danger">{t('configuration.theAuthenticationUrlWasNotOpenedBecauseItIs')}</Alert>{/if}
							<div class="flex flex-wrap gap-2"><Button variant="secondary" disabled={busy} onclick={() => deviceAction('poll')}>{t('configuration.checkNow')}</Button><Button variant="danger-outline" disabled={busy} onclick={() => deviceAction('cancel')}>{t('configuration.cancelAuthentication')}</Button></div>
						{/if}
					{/if}
					{#if !attempt || (attempt.status !== 'pending' && attempt.status !== 'connected')}<Button disabled={busy} ariaBusy={busy} onclick={() => deviceAction('start')}>{t('configuration.connectChatgpt')}</Button>{/if}
				{/if}
			</section>
		{/if}
		{#if probeTarget}
			<section class="mt-4 space-y-3 rounded-lg border border-[var(--color-line)] p-4" use:focusPanel tabindex="-1" aria-label={t('accounts.probeTitle')}>
				<div class="flex flex-wrap items-center justify-between gap-2"><h4 class="break-words font-medium text-[var(--color-ink-0)]">{credentialPathIdentity(probeTarget.account, probeTarget.credential)}</h4><Button variant="ghost" size="sm" disabled={busy} onclick={() => clearProbe()}>{t('configuration.close')}</Button></div>
				<Alert tone="warning">{t('accounts.probeCost')}</Alert>
				<Field label={t('accounts.probeModel')} for="probe-model"><SelectInput id="probe-model" bind:value={probeModel} disabled={busy} onchange={() => { probeResult = null; }}><option value="">{t('accounts.probeSelectModel')}</option>{#each probeModels as model (model.id)}<option value={String(model.id)}>{model.display_name || model.model_name} (#{model.id})</option>{/each}</SelectInput></Field>
				{#if !busy && !probeModels.length}<p class="text-sm text-[var(--color-ink-2)]">{t('accounts.probeNoModels')}</p>{/if}
				<Button variant="secondary" disabled={busy || !probeModel} ariaBusy={busy} onclick={runProbe}>{t('accounts.probeRun')}</Button>
				{#if probeResult}<Alert tone={probeResult.status === 'connected' ? 'success' : 'danger'}><p>{t(probeResult.status === 'connected' ? 'accounts.probeConnected' : 'accounts.probeFailed')}</p>{#if probeResult.reason}<p>{t(`accounts.probeReason.${probeResult.reason}`)}</p>{/if}<p>{t('accounts.probeDetails', { mode: t(`accounts.probeMode.${probeResult.mode}`), model: probeResult.model_id, generation: probeResult.generation, ms: probeResult.elapsed_ms, time: displayTime(probeResult.checked_at) })}</p></Alert>{/if}
			</section>
		{/if}
		{#if loading}<LoadingState variant={accounts.length ? 'inline' : 'section'} label={t('accounts.loading')} />{/if}
		{#if !loading && !listFailed && accounts.length === 0}<p class="mt-4 text-sm text-[var(--color-ink-2)]">{t('accounts.empty')}</p>{/if}
		<div class="mt-4 space-y-4" use:reorderable={{ disabled: busy || loading || listFailed, onReorder: (from, to) => reorder(from, to, undefined, true) }}>
			{#each accounts as account, accountIndex (account.id)}
				{@const usageRead = usage[account.id]}
				{@const accountUsage = usageRead?.status === 'loaded' ? usageRead.summary : null}
				{@const usageMonth = monthLabel(accountUsage?.period ?? null)}
				<section aria-label={accountIdentity(account)} data-reorder-item data-reorder-name={accountIdentity(account)}>
					<header class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-[var(--color-surface-sunken)] px-3 py-2">
						<div class="min-w-0">
							<div class="flex flex-wrap items-center gap-2">
								{#if accounts.length > 1}<ReorderHandle name={accountIdentity(account)} disabled={busy || loading || listFailed} />{/if}
								<h4 class="font-semibold [overflow-wrap:anywhere] text-[var(--color-ink-0)]">{accountIdentity(account)}</h4>
								<Pill tone={account.is_active ? 'success' : 'neutral'}>{account.is_active ? t('configuration.active') : t('configuration.inactive')}</Pill>
							</div>
							<p class="mt-1 text-xs tabular-nums text-[var(--color-ink-2)]">{t('accounts.accountMonthTotal', { amount: displayLedgerAmount(accountUsage?.monthCost ?? null) })}</p>
						</div>
						<div class="flex flex-wrap items-center gap-2">
							{@render orderControls(account, accountIndex)}
							<Button variant="secondary" size="sm" disabled={busy} onclick={() => editCredential(account.id)}>{t('accounts.addCredential')}</Button>
						</div>
					</header>
					<div class="flex flex-wrap items-center gap-1">
						<Button variant="ghost" size="sm" disabled={busy} onclick={() => editAccount(account)}>{t('accounts.edit')}</Button>
						<Button variant="ghost" size="sm" disabled={busy} onclick={() => mutate((ctx) => api.patch(`${ctx.base}/accounts/${account.id}`, { is_active: !account.is_active }, ctx.token, ctx.project))}>{account.is_active ? t('configuration.deactivate') : t('configuration.activate')}</Button>
						<Button variant="danger-outline" size="sm" disabled={busy} onclick={() => remove(account)}>{t('configuration.delete')}</Button>
						<Button variant="ghost" size="sm" disabled={busy || loading || usageRead?.status === 'loading'} onclick={() => refreshUsage(account)}>{t('accounts.usage')}</Button>
						{#if usageRead?.status === 'loading'}<LoadingState variant="inline" label={t('accounts.usageLoading')} />{/if}
					</div>
					{#if usageRead?.status === 'failed'}
						<Alert tone="danger" class="mt-2">{t('accounts.usageFailed')}</Alert>
					{/if}
					<details class="pool-details mx-1 text-xs text-[var(--color-ink-2)]">
						<summary>{t('accounts.details')}</summary>
						<p>{t('accounts.registered', { date: registrationTime(account.created_at) })}</p>
						<dl class="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
							{@render routingSettings(account)}
							{@render setting(t('accounts.quotaGroup'), account.quota_group ?? t('accounts.unset'), t('accounts.quotaGroupHelp'))}
						</dl>
					{#if accountUsage?.deleted}
						{@const row = accountUsage.deleted}
						<p class="mt-2 text-xs tabular-nums text-[var(--color-ink-2)]">{t('accounts.deletedCredentialUsage', { usage: displayUsage({ requests: row.requests, input: row.prompt_tokens, output: row.completion_tokens, cost: row.raw_cost }) })}</p>
						{/if}
					</details>
					{#if account.credentials.length}
						<div class="pool-grid pool-head border-b border-[var(--color-line)] px-1 py-2 text-xs font-medium text-[var(--color-ink-2)]" aria-hidden="true">
							<span>{t('accounts.name')}</span><span>{t('configuration.apiKey')}</span><span>{t('accounts.status')}</span><span>{t('accounts.thisMonth')}</span><span>{t('accounts.lastUsedLabel')}</span><span>{t('accounts.order')}</span>
						</div>
					{:else}
						<p class="px-1 py-3 text-sm text-[var(--color-ink-2)]">{t('accounts.noCredentials')}</p>
					{/if}
					<ul role="list" use:reorderable={{ disabled: busy || loading || listFailed, onReorder: (from, to) => reorder(from, to, account, true) }}>
					{#each account.credentials as credential, keyIndex (credential.id)}
						{@const observedProbe = probeResults[probeKey(credential)]}
						{@const keyUsage = accountUsage?.keys.get(credential.id)}
						<li class="pool-row border-b border-[var(--color-line)] px-1 py-2" data-credential-id={credential.id} data-reorder-item data-reorder-name={credentialIdentity(credential)}>
							<div class="pool-grid text-sm text-[var(--color-ink-0)]">
								<h5 class="flex min-w-0 items-center gap-1 font-semibold [overflow-wrap:anywhere]">{#if account.credentials.length > 1}<ReorderHandle name={credentialIdentity(credential)} disabled={busy || loading || listFailed} />{/if}{credentialIdentity(credential)}</h5>
								<div class="min-w-0 text-xs [overflow-wrap:anywhere]"><span class="sr-only">{t('configuration.apiKey')}: </span><code>{displayKeyHint(credential)}</code></div>
								<div><Pill size="xs" tone={credential.is_active ? 'success' : 'neutral'}>{credential.is_active ? t('configuration.active') : t('configuration.inactive')}</Pill></div>
								<dl class="pool-usage min-w-0 text-xs [overflow-wrap:anywhere]">
									<dt class="text-[var(--color-ink-2)]">{usageMonth}</dt>
									<dd class="tabular-nums">{displayUsage(keyUsage?.month)}</dd>
								</dl>
								<p class="min-w-0 break-keep text-xs tabular-nums [overflow-wrap:anywhere] text-[var(--color-ink-2)]">{t('accounts.lastUsed', { time: keyUsage?.lastUsed ? displayTime(keyUsage.lastUsed) : '—' })}</p>
								<div class="pool-order">{@render orderControls(credential, keyIndex, account)}</div>
							</div>
							<div class="mt-1 flex flex-wrap items-center gap-1">
								<Button variant="ghost" size="sm" disabled={busy} onclick={() => editCredential(account.id, credential)}>{t('accounts.editCredential')}</Button>
								<Button variant="ghost" size="sm" disabled={busy || !account.is_active || !credential.is_active} onclick={() => prepareProbe(account, credential)}>{t('accounts.probeTitle')}</Button>
								<Button variant="ghost" size="sm" disabled={busy} onclick={() => mutate((ctx) => api.patch(`${ctx.base}${credentialPath(account.id, credential.id)}`, { is_active: !credential.is_active }, ctx.token, ctx.project))}>{credential.is_active ? t('configuration.deactivate') : t('configuration.activate')}</Button>
								{#if credential.auth_mode !== 'api_key'}
									<Button variant="secondary" size="sm" disabled={busy} onclick={() => authenticate(account, credential)}>{t('configuration.connect')}</Button>
									<Button variant="ghost" size="sm" disabled={busy} onclick={() => disconnect(account, credential)}>{t('configuration.disconnect')}</Button>
								{/if}
								<Button variant="danger-outline" size="sm" disabled={busy} onclick={() => remove(account, credential)}>{t('configuration.delete')}</Button>
								{#if observedProbe}<span data-probe-status={observedProbe.status}><Pill size="xs" tone={observedProbe.status === 'connected' ? 'success' : 'danger'}>{t(observedProbe.status === 'connected' ? 'accounts.probeConnected' : 'accounts.probeFailed')}</Pill></span>{/if}
							</div>
							<details class="pool-details text-xs text-[var(--color-ink-2)]">
								<summary>{t('accounts.details')}</summary>
								<p>{t('accounts.registered', { date: registrationTime(credential.created_at) })}</p>
								<dl class="mt-1">
									<dt class="font-medium">{t('accounts.allTimeUsage')}</dt>
									<dd class="tabular-nums">{displayUsage(keyUsage?.allTime)}</dd>
								</dl>
							<h5 class="mt-2 text-xs font-medium text-[var(--color-ink-1)]">{t('accounts.currentConnection')}</h5>
							<p class="mt-1 break-all text-xs text-[var(--color-ink-2)]">{t('accounts.connectionIdentity', { provider: provider.id, account: account.id, credential: credential.id })}</p>
							<p class="mt-1 text-xs text-[var(--color-ink-2)]">{t('accounts.eligibilityNotice')}</p>
							<dl class="mt-2 grid gap-x-4 gap-y-2.5 text-xs sm:grid-cols-2 lg:grid-cols-3">
								{@render setting(t('accounts.currentEndpoint'), safeEndpoint(provider.api_base) ?? t('accounts.providerDefaultEndpoint'), t('accounts.currentEndpointHelp'))}
								{#if credential.auth_mode === 'api_key'}
									{@render setting(t('configuration.apiKey'), credential.api_key_configured ? t('configuration.keyConfigured') : t('configuration.noKey'), t('accounts.keyConfiguredHelp'))}
									{#if credential.api_key_env}
										{@render setting(t('accounts.environmentName'), credential.api_key_env, t('accounts.environmentNameHelp'))}
									{/if}
								{:else}
									{@render setting(t('configuration.subscriptionAuthentication'), t(credential.subscription_status === 'configured' ? 'configuration.connected' : credential.subscription_status === 'reauth_required' ? 'configuration.reconnectRequired' : 'configuration.authenticationNotConnected'), t('accounts.subscriptionStatusHelp'))}
									{#if credential.subscription_expires_at}
										{@render setting(t('accounts.subscriptionExpiryLabel'), displayTime(credential.subscription_expires_at), t('accounts.subscriptionExpiryHelp'))}
									{/if}
								{/if}
								{@render routingSettings(credential)}
								{@render setting(t('configuration.expirationTime'), displayTime(credential.expires_at), t('accounts.expiryHelp'))}
								{@render setting(t('accounts.cooldown'), displayTime(credential.cooldown_until), t('accounts.cooldownHelp'))}
								{@render setting(t('accounts.generation'), credential.generation, t('accounts.generationHelp'))}
							</dl>
							{#if observedProbe}
								<p class="mt-2 break-all text-xs text-[var(--color-ink-2)]">{t('accounts.probeModel')}: #{observedProbe.model_id} · {displayTime(observedProbe.checked_at)}</p>
							{:else}<p class="mt-1 text-xs text-[var(--color-ink-2)]">{t('accounts.probeUntested')}</p>{/if}
							<section class="mt-3 space-y-2 border-t border-[var(--color-line)] pt-3" aria-label={t('accounts.relayHistory')}>
								<h5 class="text-sm font-medium text-[var(--color-ink-0)]">{t('accounts.relayHistory')}</h5>
								<p class="text-xs text-[var(--color-ink-2)]">{t('accounts.relayBoundary')}</p>
								<Button variant="ghost" size="sm" disabled={busy || historyLoading !== null} onclick={() => loadHistory(account.id, credential)}>{t('accounts.loadRelays')}</Button>
								{#if historyLoading === credential.id}<LoadingState variant={histories[credential.id] ? 'inline' : 'section'} label={t('accounts.loading')} />{/if}
								{#if historyErrors[credential.id]}<Alert tone="danger">{historyErrors[credential.id]}</Alert>{/if}
								{#if histories[credential.id]}
									{#each histories[credential.id].items as row (row.ledger_id)}
										<div class="space-y-1 border-t border-[var(--color-line)] pt-2 text-xs text-[var(--color-ink-2)]">
											<p class="break-all">{t('accounts.relaySettlement', { id: row.ledger_id, model: row.settled_model, generation: row.generation, time: displayTime(row.settled_at) })}</p>
											{#if row.dispatches?.length}{#each row.dispatches as dispatch (dispatch.attempt_id)}
												<p class="break-all">{t('accounts.recordedDestination')}: {safeEndpoint(dispatch.endpoint) ?? t('accounts.unknownDispatch')}</p>
												<p class="break-all">{dispatch.model ?? t('accounts.unset')} · {dispatch.operation} · {t(`accounts.relayStatus.${dispatch.status}`)} {dispatch.status_code ?? ''} · {displayTime(dispatch.recorded_at)}</p>
												<p class="break-all font-mono">{t('accounts.attemptId')}: {dispatch.attempt_id}</p>
											{/each}{:else}<p>{t('accounts.unknownDispatch')}</p>{/if}
										</div>
									{:else}<p class="text-xs text-[var(--color-ink-2)]">{t('accounts.noSettledRelays')}</p>{/each}
									{#if histories[credential.id].next_before_id}<Button variant="ghost" size="sm" disabled={busy || historyLoading !== null} onclick={() => loadHistory(account.id, credential, true)}>{t('accounts.olderRelays')}</Button>{/if}
								{/if}
							</section>
							</details>
						</li>
					{/each}
					</ul>
				</section>
			{/each}
		</div>
	</div>
</Modal>

<style>
	.pool-grid {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 0.375rem 0.75rem;
		align-items: start;
	}
	.pool-head { display: none; }
	.pool-grid h5, .pool-usage { grid-column: 1 / -1; }
	.pool-order { justify-self: end; }
	.pool-details summary {
		width: fit-content;
		min-height: var(--control-height);
		align-content: center;
		padding-inline: 0.375rem;
		cursor: pointer;
	}
	.pool-details > p { margin-block: 0.25rem; }
	.pool-move {
		display: grid;
		place-items: center;
		width: var(--control-height);
		flex-shrink: 0;
		height: var(--control-height);
		border-radius: var(--radius-md);
		color: var(--color-ink-1);
	}
	.pool-move[aria-disabled='true'] { color: var(--color-ink-3); }
	.pool-move:not([aria-disabled='true']):hover { background: var(--color-surface-selected); }
	.pool-move:focus-visible, .pool-details summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.pool-weight {
		width: 6rem;
		min-height: var(--control-height);
		padding-inline: 0.375rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: var(--color-surface-input);
		color: var(--color-ink-0);
	}
	@media (width < 48rem), (pointer: coarse) {
		.pool-move { width: var(--control-touch-height); height: var(--control-touch-height); }
		.pool-details summary, .pool-weight { min-height: var(--control-touch-height); }
	}
	@media (width >= 64rem) {
		.pool-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 0.5rem; }
		.pool-row > .pool-grid, .pool-row > details[open] { grid-column: 1 / -1; }
		.pool-row > details { align-self: center; }
		.pool-grid {
			grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr) minmax(0, 0.55fr) minmax(0, 1.65fr) minmax(0, 1fr) minmax(0, 8rem);
			align-items: center;
		}
		.pool-grid h5, .pool-usage { grid-column: auto; }
		.pool-head { display: grid; }
		.pool-order { justify-self: start; }
	}
</style>
