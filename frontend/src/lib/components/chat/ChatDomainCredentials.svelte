<script lang="ts">
	import { onDestroy, tick } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { currentBillingSession, domainBillingErrorMessage, exceedsDomainCeiling, lumenBrowserPath, validDomainCredit, type DomainPool } from '$lib/api/chatDomainBilling';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { toast } from '$lib/stores/toast';
	import DomainPoolMetrics from './DomainPoolMetrics.svelte';

	let { scopeKey }: { scopeKey: string } = $props();
	const id = $props.id();
	const poolPath = `${lumenBrowserPath}/domain-pool`;
	let alive = true;
	onDestroy(() => { alive = false; });
	let denied = $state(false);
	let pool = $state<DomainPool | null>(null);
	let poolError = $state('');
	let managerLimit = $state('');
	let savingLimit = $state(false);
	let limitError = $state('');
	let limitInput = $state<HTMLInputElement | null>(null);

	const session = () => alive ? currentBillingSession(scopeKey, 'manager') : null;
	function requireCurrent() {
		if (!session()) throw new DOMException('Billing authority changed', 'AbortError');
	}
	const mutation = { replayOnUnauthorized: false, beforeDispatch: requireCurrent };
	const read = { cache: 'no-store' as const, suppressAuthRedirect: true };

	function lostAccess(cause: unknown): boolean {
		if (!(cause instanceof ApiError) || cause.status !== 403) return false;
		denied = true;
		pool = null;
		return true;
	}

	function showPool(next: DomainPool, domain: string) {
		if (next.domain_id !== domain) throw new Error('Domain pool owner mismatch');
		pool = next;
		managerLimit = next.manager_monthly_limit_credits ?? '';
	}

	async function loadPool() {
		const owner = session();
		if (!owner) return;
		poolError = '';
		try {
			const result = await api.get<DomainPool>(poolPath, owner.token, owner.projectId, read);
			if (session() && !denied) showPool(result, owner.domainId);
		} catch (cause) {
			if (session() && !lostAccess(cause)) poolError = domainBillingErrorMessage(cause) ?? t('domainBilling.loadFailed');
		}
	}

	$effect(() => { void loadPool(); });
	async function saveLimit(event: SubmitEvent) {
		event.preventDefault();
		const owner = session();
		if (!owner || !pool || savingLimit || denied) return;
		const value = managerLimit.trim();
		limitError = value && !validDomainCredit(value) ? t('domainBilling.invalidLimit')
			: value && exceedsDomainCeiling(value, pool.admin_ceiling_credits) ? t('domainBilling.overCeiling') : '';
		if (limitError) { await tick(); limitInput?.focus(); return; }
		savingLimit = true;
		try {
			const next = await api.patch<DomainPool>(poolPath, { manager_monthly_limit_credits: value || null }, owner.token, owner.projectId, mutation);
			if (!session() || denied) return;
			showPool(next, owner.domainId);
			toast.success(t('domainBilling.saved'));
		} catch (cause) {
			if (session() && !lostAccess(cause)) limitError = domainBillingErrorMessage(cause) ?? t('domainBilling.saveFailed');
		} finally {
			if (session()) savingLimit = false;
		}
	}
</script>

{#if !denied}
	<section class="mt-5" aria-labelledby={`${id}-pool`}>
		<Card>
			<h3 id={`${id}-pool`} class="mb-1 text-sm font-semibold text-ink-1">{t('domainBilling.title')}</h3>
			<p class="mb-3 text-xs text-ink-2">{t('domainBilling.managerDescription')}</p>
			{#if poolError}
				<Alert flat tone="danger">{poolError}</Alert>
				<Button variant="secondary" size="sm" onclick={loadPool}>{t('apiKeys.guide.reload')}</Button>
			{:else if !pool}<LoadingState variant="inline" label={t('domainBilling.loading')} />
			{:else}
				{#if !pool.is_active}<Alert class="mb-3" flat tone="warning">{t('domainBilling.inactive')}</Alert>{/if}
				<DomainPoolMetrics {pool} />
				<form class="mt-4 grid items-start gap-2 border-t border-line pt-3" method="post" onsubmit={saveLimit} aria-labelledby={`${id}-pool`}>
					<Field for={`${id}-limit`} label={t('domainBilling.managerLimit')} help={t('domainBilling.limitHelp')} error={limitError || undefined}>
						<TextInput id={`${id}-limit`} bind:element={limitInput} bind:value={managerLimit} inputmode="decimal" ariaInvalid={!!limitError} disabled={savingLimit} oninput={() => { limitError = ''; }} />
					</Field>
					<Button class="justify-self-end" variant="secondary" type="submit" disabled={savingLimit} ariaBusy={savingLimit}>{t('apiKeys.save')}</Button>
				</form>
			{/if}
		</Card>
	</section>
{/if}
