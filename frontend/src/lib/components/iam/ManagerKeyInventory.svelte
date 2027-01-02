<script lang="ts">
	import { onDestroy } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { currentBillingSession, domainBillingErrorMessage, lumenBrowserPath, modelKeyScopeLabel, readMemberKeys, readServiceKeyIssuancePolicy, type ServiceKey } from '$lib/api/chatDomainBilling';
	import IssuedLumenKey from '$lib/components/chat/IssuedLumenKey.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Card from '$lib/components/ui/Card.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import FormModal from '$lib/components/ui/FormModal.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import ManagerKeyList from './ManagerKeyList.svelte';

	let { scopeKey }: { scopeKey: string } = $props();
	const id = $props.id();
	const keysPath = `${lumenBrowserPath}/service-keys`;
	let alive = true;
	onDestroy(() => { alive = false; });
	let denied = $state(false);
	let formOpen = $state(false);
	let scopes = $state.raw<string[] | null>(null);
	let scopesError = $state('');
	let policyRequest = 0;
	let name = $state('');
	let selected = $state<string[]>([]);
	let issued = $state<string | null>(null);
	let createError = $state('');
	let revokeError = $state('');
	let busy = $state<'create' | 'revoke' | null>(null);

	const session = () => alive && !denied ? currentBillingSession(scopeKey, 'manager') : null;
	const mutation = {
		replayOnUnauthorized: false,
		beforeDispatch() {
			if (!session()) throw new DOMException('Billing authority changed', 'AbortError');
		}
	};

	function lostAccess(cause: unknown) {
		if (!(cause instanceof ApiError) || cause.status !== 403) return false;
		denied = true;
		services.clear();
		members.clear();
		issued = null;
		formOpen = false;
		return true;
	}

	function list<T>(fetchRows: (owner: NonNullable<ReturnType<typeof session>>) => Promise<T[]>) {
		let rows = $state.raw<T[] | null>(null);
		let failed = $state(false);
		async function load() {
			const owner = session();
			if (!owner) return;
			failed = false;
			try {
				const result = await fetchRows(owner);
				if (session()) rows = result;
			} catch (cause) {
				if (!session() || lostAccess(cause)) return;
				rows = null;
				failed = true;
			}
		}
		return { get rows() { return rows; }, get failed() { return failed; }, load, clear() { rows = null; } };
	}

	const services = list(async (owner) => {
		const rows = await api.get<ServiceKey[]>(keysPath, owner.token, owner.projectId, { cache: 'no-store', suppressAuthRedirect: true });
		return rows.filter((row) => row.key_kind === 'service' && row.owner_domain_id === owner.domainId);
	});
	const members = list(({ token, projectId }) => readMemberKeys(token, projectId));

	$effect(() => { void services.load(); void members.load(); });

	async function loadPolicy() {
		const owner = session();
		if (!owner) return;
		const request = ++policyRequest;
		scopes = null;
		scopesError = '';
		try {
			const policy = await readServiceKeyIssuancePolicy(owner.token, owner.projectId);
			if (!session() || request !== policyRequest || !formOpen) return;
			scopes = policy.allowed;
			selected = policy.defaults;
		} catch (cause) {
			if (session() && request === policyRequest && !lostAccess(cause) && formOpen) scopesError = t('apiKeys.policyFailed');
		}
	}

	function openCreate() {
		name = '';
		selected = [];
		createError = '';
		formOpen = true;
		void loadPolicy();
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		const owner = session();
		const allowed = scopes;
		if (!owner || busy || !formOpen || !allowed) return;
		const trimmedName = name.trim();
		const selections = selected.filter((scope) => allowed.includes(scope));
		if (!trimmedName || !selections.length) {
			createError = !trimmedName ? t('apiKeys.validation.nameRequired') : t('apiKeys.target.noScopes');
			return;
		}
		busy = 'create';
		createError = '';
		try {
			const result = await api.post<{ key: string }>(keysPath, { name: trimmedName, scopes: selections }, owner.token, owner.projectId, mutation);
			if (!session()) return;
			formOpen = false;
			issued = result.key;
			await services.load();
		} catch (cause) {
			if (session() && !lostAccess(cause)) createError = domainBillingErrorMessage(cause) ?? t('apiKeys.toast.createFailed');
		} finally {
			busy = null;
		}
	}

	async function revoke(row: ServiceKey) {
		if (!session() || busy || !row.is_active) return;
		busy = 'revoke';
		revokeError = '';
		try {
			if (!(await confirmDialog(t('apiKeys.serviceRevokeConfirm', { name: row.name || row.key_prefix })))) return;
			const owner = session();
			if (!owner) return;
			await api.delete(`${keysPath}/${row.id}`, owner.token, owner.projectId, mutation);
			if (!session()) return;
			await services.load();
		} catch (cause) {
			if (session() && !lostAccess(cause)) revokeError = t('apiKeys.toast.revokeFailed');
		} finally {
			busy = null;
		}
	}
</script>

{#if denied}
	<Alert tone="warning">{t('keyInventory.denied')}</Alert>
{:else}
	<div class="space-y-4">
		<section aria-labelledby={`${id}-services`}>
			<Card>
				<div class="mb-4 flex flex-wrap items-start justify-between gap-3">
					<div class="max-w-prose">
						<h2 id={`${id}-services`} class="mb-1 text-base font-semibold text-ink-1">{t('apiKeys.serviceTitle')}</h2>
						<p class="text-sm text-ink-2">{t('apiKeys.serviceDescription')}</p>
					</div>
					<Button variant="secondary" onclick={openCreate} disabled={busy !== null || !services.rows}>{t('apiKeys.newServiceKey')}</Button>
				</div>
				{#if revokeError}<Alert class="mb-3" flat tone="danger">{revokeError}</Alert>{/if}
				{#if services.failed}
					<Alert class="mb-2" flat tone="danger">{t('keyInventory.serviceLoadFailed')}</Alert>
					<Button variant="secondary" size="sm" onclick={services.load} disabled={busy !== null}>{t('apiKeys.guide.reload')}</Button>
				{:else if !services.rows}
					<LoadingState variant="inline" label={t('apiKeys.loading')} />
				{:else if !services.rows.length}
					<p class="text-sm text-ink-2">{t('apiKeys.serviceEmpty')}</p>
				{:else}
					<ManagerKeyList rows={services.rows} labelledBy={`${id}-services`} {revoke} busy={busy !== null} />
				{/if}
			</Card>
		</section>

		<section aria-labelledby={`${id}-members`}>
			<Card>
				<h2 id={`${id}-members`} class="mb-1 text-base font-semibold text-ink-1">{t('keyInventory.memberTitle')}</h2>
				<p class="mb-4 max-w-prose text-sm text-ink-2">{t('keyInventory.memberDescription')}</p>
				{#if members.failed}
					<Alert class="mb-2" flat tone="danger">{t('keyInventory.memberLoadFailed')}</Alert>
					<Button variant="secondary" size="sm" onclick={members.load}>{t('apiKeys.guide.reload')}</Button>
				{:else if !members.rows}
					<LoadingState variant="inline" label={t('apiKeys.loading')} />
				{:else if !members.rows.length}
					<p class="text-sm text-ink-2">{t('keyInventory.memberEmpty')}</p>
				{:else}
					<ManagerKeyList rows={members.rows} labelledBy={`${id}-members`} />
				{/if}
			</Card>
		</section>
	</div>

	<FormModal bind:open={formOpen} title={t('apiKeys.newServiceKey')} submitting={busy === 'create'}>
		<form id={`${id}-create`} class="space-y-3" method="post" onsubmit={create} aria-label={t('apiKeys.newServiceKey')}>
			<Field for={`${id}-name`} label={t('apiKeys.nameLabel')}>
				<TextInput id={`${id}-name`} maxlength={100} required bind:value={name} disabled={busy === 'create'} />
			</Field>
			{#if scopesError}
				<Alert flat tone="danger">{scopesError}</Alert>
				<Button variant="secondary" size="sm" onclick={loadPolicy}>{t('apiKeys.guide.reload')}</Button>
			{:else if !scopes}
				<LoadingState variant="inline" label={t('apiKeys.policyLoading')} />
			{:else}
				<fieldset class="space-y-1" disabled={busy === 'create'}>
					<legend class="mb-1 text-sm font-medium text-ink-1">{t('apiKeys.serviceScopes')}</legend>
					{#each scopes as scope (scope)}
						<label class="flex min-h-11 items-center gap-2 text-xs text-ink-2">
							<input type="checkbox" value={scope} bind:group={selected} />
							<span>{modelKeyScopeLabel(scope)}<code class="block break-all">{scope}</code></span>
						</label>
					{/each}
				</fieldset>
				{#if !scopes.length}<Alert flat tone="warning">{t('apiKeys.target.noScopes')}</Alert>{/if}
			{/if}
			<p class="text-xs text-ink-2">{t('apiKeys.toolsNotice')}</p>
			{#if createError}<Alert flat tone="danger">{createError}</Alert>{/if}
		</form>
		{#snippet actions()}
			<Button variant="secondary" onclick={() => { formOpen = false; }} disabled={busy === 'create'}>{t('apiKeys.cancel')}</Button>
			<Button type="submit" form={`${id}-create`} disabled={busy === 'create' || !scopes?.length} ariaBusy={busy === 'create'}>{t('apiKeys.serviceCreate')}</Button>
		{/snippet}
	</FormModal>

	{#if issued}<IssuedLumenKey secret={issued} canCopy={() => !!session()} close={() => { issued = null; }} />{/if}
{/if}
