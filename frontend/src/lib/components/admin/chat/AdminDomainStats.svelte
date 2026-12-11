<script lang="ts">
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { onMount, onDestroy, tick } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { currentBillingSession, displayDomainCredit, domainBillingErrorMessage, lumenBrowserPath, validDomainCredit, type DomainPool } from '$lib/api/chatDomainBilling';
	import { domainsApi, type AdminDomain } from '$lib/api/domains';
	import { affectsPendingTopups, claimPendingTopup, pendingTopups, releasePendingTopup, type PendingTopup } from '$lib/api/topupRecovery';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { toast } from '$lib/stores/toast';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as statsT } from '$lib/i18n/ns/chat-studio';
	import {
		domainUsagePath, formatCount, formatCredits, formatUsd, usageActorLabel, userUsagePath,
		type DomainUsageItem, type DomainUsageResponse, type UsagePeriod, type UserUsageItem, type UserUsageResponse
	} from '$lib/api/adminUsageStats';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ToggleGroup from '$lib/components/ui/ToggleGroup.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import TextareaInput from '$lib/components/ui/TextareaInput.svelte';
	import DomainPoolMetrics from '$lib/components/chat/DomainPoolMetrics.svelte';

	let { scopeKey }: { scopeKey: string } = $props();
	const id = $props.id();
	const path = `${lumenBrowserPath}/admin/domain-pools`;
	let alive = true;
	onDestroy(() => { alive = false; });
	let pools = $state<DomainPool[] | null>(null);
	let domains = $state<AdminDomain[]>([]);
	let poolError = $state(false);
	let directoryError = $state(false);
	let loading = $state(false);
	let denied = $state(false);
	const USER_PAGE = 25;
	// Pseudo list key for the owners of no-domain personal API key usage (a user list that is not tied to a domain).
	const PERSONAL_OWNERS = '__personal_key_owners__';
	let period = $state<UsagePeriod>('month');
	let usage = $state<DomainUsageItem[] | null>(null);
	let usageError = $state(false);
	let usageLoading = $state(false);
	let usageGeneration = 0;
	type DomainUsers = { items: UserUsageItem[]; hasMore: boolean; loading: boolean; failed: boolean };
	let userLists = $state<Record<string, DomainUsers>>({});
	let openUsers = $state<Record<string, boolean>>({});
	const periodOptions = $derived([
		{ value: 'month', label: statsT('adminUserStats.periodMonth') },
		{ value: '7d', label: statsT('adminUserStats.period7d') },
		{ value: '30d', label: statsT('adminUserStats.period30d') },
		{ value: '90d', label: statsT('adminUserStats.period90d') }
	] satisfies { value: UsagePeriod; label: string }[]);
	const rows = $derived.by(() => {
		const poolById = new Map(pools?.map((pool) => [pool.domain_id, pool]));
		const usageById = new Map((usage ?? []).flatMap((item) => (item.domain_id === null ? [] : [[item.domain_id, item] as const])));
		const domainById = new Map(domains.map((domain) => [domain.id, domain]));
		const ids = new Set([...(poolById.keys()), ...usageById.keys(), ...Object.keys(pending), ...domains.filter((domain) => domain.enabled && domain.kind !== 'account').map((domain) => domain.id)]);
		return [...ids]
			.map((domainId) => ({ domainId, name: domainById.get(domainId)?.name || domainId, pool: poolById.get(domainId), usage: usageById.get(domainId) }))
			.sort((left, right) => (right.usage?.credited_cost ?? 0) - (left.usage?.credited_cost ?? 0) || left.name.localeCompare(right.name));
	});
	const unattributed = $derived((usage ?? []).filter((item) => item.domain_id === null));
	type Row = (typeof rows)[number];
	let target = $state<{ domainId: string; name: string } | null>(null);
	let mode = $state<'topup' | 'edit'>('topup');
	let open = $state(false);
	let busy = $state(false);
	let amount = $state('');
	let note = $state('');
	let ceiling = $state('');
	let active = $state(true);
	let amountInput = $state<HTMLInputElement | null>(null);
	let ceilingInput = $state<HTMLInputElement | null>(null);
	let fieldError = $state('');
	let saveError = $state('');
	// Persisted per admin and domain; a retry reuses the exact recorded key and body.
	let pending = $state<Record<string, PendingTopup>>({});
	// found:false only means "not committed yet": a delayed original POST can still commit.
	let rechecked = $state<Record<string, boolean>>({});
	// A same-key resend got a definite 4xx answer; set before any later lookup, never persisted.
	let retryRejected = $state<Record<string, boolean>>({});
	let pendingError = $state<Record<string, string>>({});

	const session = () => alive ? currentBillingSession(scopeKey, 'admin') : null;
	function requireCurrent() {
		if (!session() || denied) throw new DOMException('Billing authority changed', 'AbortError');
	}
	const mutation = { replayOnUnauthorized: false, beforeDispatch: requireCurrent };

	async function load() {
		const owner = session();
		if (!owner || loading || denied) return;
		loading = true;
		poolError = false;
		directoryError = false;
		const [poolResult, directory] = await Promise.allSettled([
			api.get<{ items: DomainPool[] }>(path, owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true }),
			domainsApi.list(owner, { refresh: true })
		]);
		if (!session()) return;
		loading = false;
		if (poolResult.status === 'fulfilled') pools = poolResult.value.items;
		else if (poolResult.reason instanceof ApiError && poolResult.reason.status === 403) { denied = true; pools = null; return; }
		else { poolError = true; pools = null; }
		if (directory.status === 'fulfilled') domains = directory.value.items;
		else { directoryError = true; domains = []; }
	}

	async function loadUsage() {
		const owner = session();
		if (!owner || denied) return;
		const generation = ++usageGeneration;
		usageLoading = true;
		usageError = false;
		userLists = {};
		try {
			const result = await api.get<DomainUsageResponse>(domainUsagePath(period), owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true });
			if (generation === usageGeneration && session()) {
				usage = result.items;
				if (result.items.some((item) => item.unattributed === 'personal_key')) void loadPersonalOwners(generation);
			}
		} catch {
			if (generation === usageGeneration && session()) { usage = null; usageError = true; }
		} finally {
			if (generation === usageGeneration && session()) usageLoading = false;
		}
	}

	/** Who owns the personal API keys behind the no-domain usage: users whose requests used a personal key. */
	async function loadPersonalOwners(generation: number) {
		const owner = session();
		if (!owner || denied) return;
		userLists = { ...userLists, [PERSONAL_OWNERS]: { items: [], hasMore: false, loading: true, failed: false } };
		try {
			const result = await api.get<UserUsageResponse>(userUsagePath({ period, sort: 'requests', limit: 100 }), owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true });
			if (generation !== usageGeneration || !session()) return;
			const items = result.items.filter((user) => user.kind === 'user' && (user.api_keys ?? []).some((key) => key.key_kind !== 'service'));
			userLists = { ...userLists, [PERSONAL_OWNERS]: { items, hasMore: false, loading: false, failed: false } };
		} catch {
			if (generation !== usageGeneration || !session()) return;
			userLists = { ...userLists, [PERSONAL_OWNERS]: { items: [], hasMore: false, loading: false, failed: true } };
		}
	}

	function changePeriod(value: string) {
		period = value as UsagePeriod;
		void loadUsage();
	}

	async function loadUsers(domainId: string, more = false) {
		const owner = session();
		const current = userLists[domainId];
		if (!owner || denied || current?.loading) return;
		const generation = usageGeneration;
		userLists = { ...userLists, [domainId]: { items: more ? (current?.items ?? []) : [], hasMore: false, loading: true, failed: false } };
		try {
			const offset = more ? (current?.items.length ?? 0) : 0;
			const result = await api.get<UserUsageResponse>(userUsagePath({ period, domainId, limit: USER_PAGE, offset }), owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true });
			if (generation !== usageGeneration || !session()) return;
			userLists = { ...userLists, [domainId]: { items: [...(more ? (current?.items ?? []) : []), ...result.items], hasMore: result.has_more, loading: false, failed: false } };
		} catch {
			if (generation !== usageGeneration || !session()) return;
			userLists = { ...userLists, [domainId]: { items: more ? (current?.items ?? []) : [], hasMore: false, loading: false, failed: true } };
		}
	}

	function toggleUsers(domainId: string) {
		openUsers = { ...openUsers, [domainId]: !openUsers[domainId] };
		if (openUsers[domainId] && !userLists[domainId]) void loadUsers(domainId);
	}

	// Storage is the cross-tab source of truth: another tab may claim or resolve any slot.
	function syncPending() {
		const owner = session();
		if (!owner) return;
		const next = Object.fromEntries(pendingTopups(owner.userId).map((record) => [record.domainId, record]));
		for (const domainId of new Set([...Object.keys(pending), ...Object.keys(next)])) {
			if (pending[domainId]?.key === next[domainId]?.key) continue;
			// Evidence gathered for one key never carries over to another operation.
			rechecked = { ...rechecked, [domainId]: false };
			retryRejected = { ...retryRejected, [domainId]: false };
			pendingError = { ...pendingError, [domainId]: '' };
		}
		pending = next;
	}

	onMount(() => {
		syncPending();
		void load();
		void loadUsage();
		const onStorage = (event: StorageEvent) => { if (affectsPendingTopups(event.key)) syncPending(); };
		const onVisible = () => { if (document.visibilityState === 'visible') syncPending(); };
		window.addEventListener('storage', onStorage);
		window.addEventListener('focus', syncPending);
		document.addEventListener('visibilitychange', onVisible);
		return () => {
			window.removeEventListener('storage', onStorage);
			window.removeEventListener('focus', syncPending);
			document.removeEventListener('visibilitychange', onVisible);
		};
	});

	function start(row: Row, nextMode: typeof mode) {
		if (!session() || busy || denied || !pools || (nextMode === 'topup' && pending[row.domainId])) return;
		target = { domainId: row.domainId, name: row.name };
		mode = nextMode;
		amount = '';
		note = '';
		ceiling = row.pool?.admin_ceiling_credits ?? '';
		active = row.pool?.is_active ?? true;
		fieldError = '';
		saveError = '';
		open = true;
	}

	function apply(next: DomainPool, domainId: string) {
		if (next.domain_id !== domainId) throw new Error('Domain pool owner mismatch');
		pools = [...(pools ?? []).filter((pool) => pool.domain_id !== domainId), next];
	}

	async function forget(record: PendingTopup) {
		if (pending[record.domainId]?.key === record.key) {
			const { [record.domainId]: _removed, ...rest } = pending;
			pending = rest;
			rechecked = { ...rechecked, [record.domainId]: false };
			retryRejected = { ...retryRejected, [record.domainId]: false };
			pendingError = { ...pendingError, [record.domainId]: '' };
		}
		// Compare-and-delete: a slot another tab re-claimed with its own key survives.
		await releasePendingTopup(record);
		syncPending();
	}

	// Lumen applies one Idempotency-Key at most once, so resending this record cannot double-credit.
	async function sendTopup(record: PendingTopup, resend = false): Promise<'applied' | 'rejected' | 'unsaved' | 'blocked' | 'unknown' | 'stale'> {
		const owner = session();
		if (!owner || denied || owner.userId !== record.userId) return 'stale';
		// Claim the slot under the cross-tab lock; without a durable record a lost reply could be
		// resent under a new key after reload.
		const claim = await claimPendingTopup(record);
		if (!session() || denied) {
			if (claim.status === 'claimed' && !resend) void releasePendingTopup(record);
			return 'stale';
		}
		if (claim.status === 'held') {
			// Another tab's uncertain top-up owns this slot; recover it before any new key is sent.
			syncPending();
			pending = { ...pending, [record.domainId]: claim.existing };
			pendingError = { ...pendingError, [record.domainId]: t('domainBilling.pendingElsewhere') };
			open = false;
			return 'blocked';
		}
		if (claim.status === 'unavailable') {
			saveError = t('domainBilling.recoveryUnavailable');
			if (!open) toast.error(saveError);
			return 'unsaved';
		}
		pending = { ...pending, [record.domainId]: record };
		// A new dispatch may commit; earlier lookup or rejection evidence no longer applies.
		rechecked = { ...rechecked, [record.domainId]: false };
		retryRejected = { ...retryRejected, [record.domainId]: false };
		let dispatched = false;
		try {
			const next = await api.post<DomainPool>(`${path}/${encodeURIComponent(record.domainId)}/topups`,
				{ amount_credits: record.amount_credits, note: record.note }, owner.token, owner.projectId,
				{ ...mutation, beforeDispatch: () => { requireCurrent(); dispatched = true; }, idempotencyKey: record.key });
			if (!session() || denied) { void releasePendingTopup(record); return 'stale'; }
			apply(next, record.domainId);
			void forget(record);
			toast.success(t('domainBilling.saved'));
			return 'applied';
		} catch (cause) {
			// Aborted before dispatch: nothing reached the network. A first send keeps no phantom
			// record; a resend leaves the original uncertain record exactly as it was.
			if (!dispatched) {
				if (resend) return 'stale';
				void forget(record);
				if (!session() || denied) return 'stale';
				saveError = t('domainBilling.saveFailed');
				return 'rejected';
			}
			if (!session()) return 'stale';
			const status = cause instanceof ApiError ? cause.status : 0;
			if (status === 403) { denied = true; pools = null; open = false; }
			// The reply to the only request is final. A resend's reply says nothing about the original
			// POST, which may still commit later, so the record stays; a definite rejection only unlocks
			// discard after a subsequent lookup and the admin's typed acceptance of the duplicate risk.
			const definite = status >= 400 && status < 500 && ![401, 403, 408, 429].includes(status);
			if (resend && definite) {
				retryRejected = { ...retryRejected, [record.domainId]: true };
				pendingError = { ...pendingError, [record.domainId]: domainBillingErrorMessage(cause) ?? t('domainBilling.saveFailed') };
				return 'rejected';
			}
			if (!resend && (definite || status === 401 || status === 403)) {
				void forget(record);
				saveError = domainBillingErrorMessage(cause) ?? t('domainBilling.saveFailed');
				return 'rejected';
			}
			pendingError = { ...pendingError, [record.domainId]: domainBillingErrorMessage(cause) ?? t('domainBilling.topupUnconfirmed') };
			return 'unknown';
		}
	}

	function confirmTopup(record: Pick<PendingTopup, 'domainId' | 'amount_credits' | 'note'>) {
		return confirmDialog(
			t('domainBilling.confirmTopup', { domain: record.domainId, amount: displayDomainCredit(record.amount_credits), note: record.note ?? t('domainBilling.noNote') }),
			{ confirmLabel: t('domainBilling.topup'), confirmVariant: 'accent' },
		);
	}

	async function retryPending(record: PendingTopup) {
		if (!session() || busy || denied) return;
		busy = true;
		try {
			if (await confirmTopup(record)) await sendTopup(record, true);
		} finally {
			if (session()) busy = false;
		}
	}

	// Lumen reports whether this exact key committed; only "not found" makes retry or discard safe to choose.
	async function recheck(record: PendingTopup) {
		const owner = session();
		if (!owner || busy || loading || denied || owner.userId !== record.userId) return;
		busy = true;
		rechecked = { ...rechecked, [record.domainId]: false };
		pendingError = { ...pendingError, [record.domainId]: '' };
		try {
			const result = await api.get<{ found?: unknown; entry?: { amount_credits?: unknown; balance_after?: unknown; note?: unknown; created_at?: unknown } | null }>(
				`${path}/${encodeURIComponent(record.domainId)}/topups/${encodeURIComponent(record.key)}`,
				owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true },
			);
			if (!session() || pending[record.domainId]?.key !== record.key) return;
			if (result?.found === false) {
				rechecked = { ...rechecked, [record.domainId]: true };
			} else if (result?.found === true && result.entry) {
				const entry = result.entry;
				// Keys are per-operation UUIDs; a different committed intent is never treated as this top-up.
				if (Number(entry.amount_credits) !== Number(record.amount_credits) || (entry.note ?? null) !== record.note) {
					pendingError = { ...pendingError, [record.domainId]: t('domainBilling.topupConflict') };
				} else {
					void forget(record);
					toast.success(t('domainBilling.recheckFound', {
						amount: displayDomainCredit(record.amount_credits),
						balance: typeof entry.balance_after === 'string' ? displayDomainCredit(entry.balance_after) : '—',
						time: typeof entry.created_at === 'string' ? new Date(entry.created_at).toLocaleString(intlLocale()) : '—',
					}));
				}
			} else {
				throw new Error('Invalid top-up lookup');
			}
		} catch (cause) {
			if (!session()) return;
			if (cause instanceof ApiError && cause.status === 403) { denied = true; pools = null; return; }
			pendingError = { ...pendingError, [record.domainId]: t('domainBilling.recheckFailed') };
		} finally {
			if (session()) busy = false;
		}
		await load();
	}

	async function discardPending(record: PendingTopup) {
		if (!session() || busy || !retryRejected[record.domainId] || !rechecked[record.domainId]) return;
		const accepted = await confirmDialog(t('domainBilling.discardConfirm'), {
			confirmLabel: t('domainBilling.discardPending'),
			requiredText: t('domainBilling.discardPhrase'),
		});
		if (accepted && session() && retryRejected[record.domainId] && rechecked[record.domainId]) void forget(record);
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const selection = target;
		if (!selection || !session() || busy || denied) return;
		const domainId = selection.domainId;
		const resource = `${path}/${encodeURIComponent(domainId)}`;
		const isTopup = mode === 'topup';
		const limit = ceiling.trim();
		const body = { amount_credits: amount.trim(), note: note.trim() || null };
		fieldError = '';
		saveError = '';
		if (isTopup ? !validDomainCredit(body.amount_credits, true) : !!limit && !validDomainCredit(limit)) {
			fieldError = t(isTopup ? 'domainBilling.invalidAmount' : 'domainBilling.invalidLimit');
			await tick();
			(isTopup ? amountInput : ceilingInput)?.focus();
			return;
		}
		busy = true;
		try {
			if (isTopup) {
				if (!(await confirmTopup({ domainId, ...body }))) return;
			}
			const owner = session();
			if (!owner || denied) return;
			if (isTopup) {
				const outcome = await sendTopup({ v: 1, userId: owner.userId, domainId, key: crypto.randomUUID(), ...body, created_at: new Date().toISOString() });
				// An unknown outcome is recovered from the domain row, never from a new draft.
				if (outcome !== 'rejected' && outcome !== 'unsaved') open = false;
				return;
			}
			const next = await api.patch<DomainPool>(resource, { admin_ceiling_credits: limit || null, is_active: active }, owner.token, owner.projectId, mutation);
			if (!session() || denied) return;
			apply(next, domainId);
			open = false;
			toast.success(t('domainBilling.saved'));
		} catch (cause) {
			if (!session()) return;
			if (cause instanceof ApiError && cause.status === 403) { denied = true; pools = null; open = false; return; }
			saveError = domainBillingErrorMessage(cause) ?? t('domainBilling.saveFailed');
		} finally {
			if (session()) busy = false;
		}
	}
</script>

{#snippet usageSummary(item: DomainUsageItem)}
	<dl class="mb-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6" data-testid="domain-usage-summary">
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminUserStats.inputTokens')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCount(item.prompt_tokens)}</dd></div>
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminUserStats.outputTokens')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCount(item.completion_tokens)}</dd></div>
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminUserStats.requests')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCount(item.request_count)}</dd></div>
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminUserStats.credits')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCredits(item.credited_cost)}<span class="block text-xs font-normal text-ink-2">{formatUsd(item.raw_cost)} · {statsT('adminUserStats.poolShare', { amount: formatCredits(item.domain_credited_cost) })}</span></dd></div>
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminDomainStats.activeUsers')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCount(item.active_users)}</dd></div>
		<div class="min-w-0"><dt class="text-xs text-ink-2">{statsT('adminDomainStats.activeServiceKeys')}</dt><dd class="mt-1 text-sm font-medium tabular-nums text-ink-1">{formatCount(item.active_service_keys)}</dd></div>
	</dl>
{/snippet}
{#snippet userList(domainId: string)}
	{@const list = userLists[domainId]}
	<div class="mt-3" data-testid="domain-user-usage">
		{#if list}
			<div class="overflow-x-auto">
				<table class="w-full text-sm">
					<thead>
						<tr class="text-left text-xs text-ink-2">
							<th class="py-1 pr-3 font-medium">{statsT('adminQuotas.user')}</th>
							<th class="py-1 pr-3 text-right font-medium">{statsT('adminUserStats.inputTokens')}</th>
							<th class="py-1 pr-3 text-right font-medium">{statsT('adminUserStats.outputTokens')}</th>
							<th class="py-1 pr-3 text-right font-medium">{statsT('adminUserStats.requests')}</th>
							<th class="py-1 text-right font-medium">{statsT('adminUserStats.credits')}</th>
						</tr>
					</thead>
					<tbody>
						{#if list.failed || list.items.length === 0}
							<TablePlaceholderRow colspan={5}>
								{#if list.failed}
									<Alert flat tone="danger">{statsT('adminDomainStats.usersLoadFailed')}</Alert>
								{:else if list.loading}
									<LoadingState variant="surface" label={statsT('adminStats.loading')} />
								{:else}
									<p class="text-sm text-ink-2">{statsT('adminUserStats.empty')}</p>
								{/if}
							</TablePlaceholderRow>
						{/if}
						{#each list.items as user (user.user_id)}
							<tr class="border-t border-line" data-user-id={user.user_id}>
								<td class="py-1.5 pr-3">
									<span class="font-medium text-ink-1">{usageActorLabel(user)}</span>
									{#if user.kind === 'service_key'}<Pill tone="info" size="xs" class="ml-2">{statsT('adminUserStats.serviceKey')}</Pill>{/if}
									{#if user.kind === 'user' && user.identity_status === 'not_found'}<Pill tone="warm" size="xs" class="ml-2">{statsT('adminUserStats.identityMissing')}</Pill>{/if}
									{#if user.kind === 'user' && user.user_email}<span class="block break-all text-xs text-ink-2">{user.user_email}</span>{/if}
									{#each (user.kind === 'user' ? (user.api_keys ?? []).filter((key) => key.key_kind !== 'service') : []) as key (key.api_key_id)}
										<span class="block text-xs text-ink-2">{statsT('adminUserStats.personalKey', { name: key.name || `#${key.api_key_id}`, count: formatCount(key.request_count) })}</span>
									{/each}
								</td>
								<td class="py-1.5 pr-3 text-right tabular-nums">{formatCount(user.prompt_tokens)}</td>
								<td class="py-1.5 pr-3 text-right tabular-nums">{formatCount(user.completion_tokens)}</td>
								<td class="py-1.5 pr-3 text-right tabular-nums">{formatCount(user.request_count)}</td>
								<td class="py-1.5 text-right tabular-nums">{formatCredits(user.credited_cost)}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
		{#if list?.loading && list.items.length}<LoadingState variant="inline" label={statsT('adminStats.loading')} class="mt-2 text-xs text-ink-2" />{/if}
		{#if list?.hasMore && !list.loading}
			<Button class="mt-2" size="sm" variant="secondary" onclick={() => loadUsers(domainId, true)}>{t('domainBilling.loadMore')}</Button>
		{/if}
	</div>
{/snippet}

{#if denied}
	<Alert flat tone="danger">{t('domainBilling.adminDenied')}</Alert>
{:else}
	{#if poolError || directoryError}
		<Alert class="mb-3" flat tone="danger">{t(poolError ? 'domainBilling.loadFailed' : 'domainBilling.directoryFailed')}</Alert>
	{/if}
	{#if Object.keys(pending).length}
		<Alert class="mb-3" flat tone="warning">{t('domainBilling.topupUnconfirmed')}</Alert>
	{/if}
	{#if usageError}
		<Alert class="mb-3" flat tone="danger">{statsT('adminDomainStats.usageLoadFailed')}</Alert>
	{/if}
	<div class="mb-3 flex flex-wrap items-center gap-3">
		<ToggleGroup value={period} options={periodOptions} onchange={changePeriod} ariaLabel={statsT('adminUserStats.periodLabel')} />
		<Button variant="secondary" size="sm" disabled={loading || busy || usageLoading} onclick={() => { void load(); void loadUsage(); }}>{t('apiKeys.guide.reload')}</Button>
		{#if usageLoading && usage}<LoadingState variant="inline" label={statsT('adminStats.loading')} class="text-xs text-ink-2" />{/if}
	</div>
	{#if !pools && !poolError}
		<LoadingState label={t('domainBilling.loading')} />
	{:else if pools}
		{#if rows.length === 0}<p class="text-sm text-ink-2">{t('domainBilling.noPools')}</p>{/if}
		<div class="space-y-3">
			{#each rows as row (row.domainId)}
				<Card>
					<div class="mb-3 flex flex-wrap items-start justify-between gap-3">
						<div class="min-w-0">
							<h2 class="break-words text-base font-semibold text-ink-1">{row.name}</h2>
							{#if row.name !== row.domainId}<code class="break-all text-xs text-ink-2">{row.domainId}</code>{/if}
						</div>
						<div class="flex flex-wrap items-center gap-2">
							{#if row.pool}<Pill>{t(row.pool.is_active ? 'domainBilling.active' : 'domainBilling.inactiveLabel')}</Pill>{/if}
							<Button size="sm" variant="secondary" disabled={busy || !!pending[row.domainId]} onclick={() => start(row, 'topup')}>{t('domainBilling.topup')}</Button>
							<Button size="sm" variant="ghost" disabled={busy} onclick={() => start(row, 'edit')}>{t('domainBilling.editPool')}</Button>
						</div>
					</div>
					{#if pending[row.domainId]}
						{@const record = pending[row.domainId]}
						<Alert class="mb-3" flat tone="warning" title={t('domainBilling.pendingTopupTitle')}>
							<p>{t('domainBilling.pendingTopup', { amount: displayDomainCredit(record.amount_credits), note: record.note ?? t('domainBilling.noNote'), time: new Date(record.created_at).toLocaleString(intlLocale()) })}</p>
							{#if pendingError[row.domainId]}<p>{pendingError[row.domainId]}</p>{/if}
							{#if rechecked[row.domainId]}<p>{t('domainBilling.recheckNotFound')}</p>{/if}
						</Alert>
						<div class="mb-3 flex flex-wrap gap-2">
							<Button size="sm" variant="secondary" disabled={busy || loading} onclick={() => recheck(record)}>{t('domainBilling.recheck')}</Button>
							<Button size="sm" disabled={busy} onclick={() => retryPending(record)}>{t('domainBilling.resumeTopup')}</Button>
							<Button size="sm" variant="ghost" disabled={busy || !retryRejected[row.domainId] || !rechecked[row.domainId]} onclick={() => discardPending(record)}>{t('domainBilling.discardPending')}</Button>
						</div>
					{/if}
					{#if row.usage}
						{@render usageSummary(row.usage)}
					{:else if usage}
						<p class="mb-3 text-sm text-ink-2">{statsT('adminDomainStats.noUsage')}</p>
					{/if}
					{#if row.pool}<DomainPoolMetrics pool={row.pool} />
					{:else}<p class="text-sm text-ink-2">{t('domainBilling.notConfigured')}</p>{/if}
					{#if row.usage}
						<div class="mt-3 flex flex-wrap items-center gap-2">
							<Button size="sm" variant="secondary" ariaExpanded={!!openUsers[row.domainId]} onclick={() => toggleUsers(row.domainId)}>{statsT(openUsers[row.domainId] ? 'adminDomainStats.hideUsers' : 'adminDomainStats.showUsers')}</Button>
							<a class="text-sm text-[var(--color-accent)] hover:underline" href={`/admin/chat/users?${new URLSearchParams({ domain_id: row.domainId })}`}>{statsT('adminDomainStats.openUserStats')}</a>
						</div>
						{#if openUsers[row.domainId]}{@render userList(row.domainId)}{/if}
					{/if}
				</Card>
			{/each}
			{#each unattributed as item (item.unattributed ?? 'legacy')}
				<Card>
					<h2 class="break-words text-base font-semibold text-ink-1">{statsT(item.unattributed === 'personal_key' ? 'adminDomainStats.personalKeysTitle' : 'adminDomainStats.unattributedTitle')}</h2>
					<p class="mb-3 text-sm text-ink-2">{statsT(item.unattributed === 'personal_key' ? 'adminDomainStats.personalKeysHelp' : 'adminDomainStats.unattributedHelp')}</p>
					{@render usageSummary(item)}
					{#if item.unattributed === 'personal_key'}
						<h3 class="mt-4 text-sm font-medium text-ink-1">{statsT('adminDomainStats.personalKeyOwners')}</h3>
						{@render userList(PERSONAL_OWNERS)}
					{/if}
				</Card>
			{/each}
		</div>
	{/if}

	{#if target}
		<FormModal bind:open title={t(mode === 'topup' ? 'domainBilling.topup' : 'domainBilling.editPool')} submitting={busy}>
			<p class="mb-3 break-all text-sm text-ink-2">{target.name} <code>{target.domainId}</code></p>
			<form id={`${id}-submit`} class="space-y-3" method="post" aria-label={t(mode === 'topup' ? 'domainBilling.topup' : 'domainBilling.editPool')} onsubmit={submit}>
				{#if mode === 'topup'}
					<Field for={`${id}-amount`} label={t('domainBilling.amount')} error={fieldError || undefined}>
						<TextInput id={`${id}-amount`} bind:element={amountInput} bind:value={amount} inputmode="decimal" ariaInvalid={!!fieldError} disabled={busy} oninput={() => { fieldError = ''; }} />
					</Field>
					<Field for={`${id}-note`} label={t('domainBilling.note')}>
						<TextareaInput id={`${id}-note`} bind:value={note} maxlength={1000} disabled={busy} rows={3} />
					</Field>
				{:else}
					<Field for={`${id}-ceiling`} label={t('domainBilling.adminCeiling')} help={t('domainBilling.limitHelp')} error={fieldError || undefined}>
						<TextInput id={`${id}-ceiling`} bind:element={ceilingInput} bind:value={ceiling} inputmode="decimal" ariaInvalid={!!fieldError} disabled={busy} oninput={() => { fieldError = ''; }} />
					</Field>
					<label class="flex min-h-11 items-center gap-2 text-sm text-ink-1">
						<input type="checkbox" bind:checked={active} disabled={busy} /> {t('domainBilling.active')}
					</label>
				{/if}
				{#if saveError}<Alert flat tone="danger">{saveError}</Alert>{/if}
			</form>
			{#snippet actions()}
				<Button variant="secondary" onclick={() => { open = false; }} disabled={busy}>{t('apiKeys.cancel')}</Button>
				<Button type="submit" form={`${id}-submit`} disabled={busy} ariaBusy={busy}>{t(mode === 'edit' ? 'apiKeys.save' : 'domainBilling.reviewTopup')}</Button>
			{/snippet}
		</FormModal>
	{/if}
{/if}
