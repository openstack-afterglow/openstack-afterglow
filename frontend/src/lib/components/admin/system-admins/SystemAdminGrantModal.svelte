<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import type { SystemAccountIdentity } from '$lib/types/common';
	import { isSystemAccount } from '$lib/utils/systemAccount';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { untrack } from 'svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { api } from '$lib/api/client';
	import { domainsApi, domainPath, type AdminDomain } from '$lib/api/domains';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/admin-identity';
	import { t as domainT } from '$lib/i18n/ns/domain-admin';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';

	let {
		onClose,
		onGranted,
	}: {
		onClose: () => void;
		onGranted: () => void;
	} = $props();

	interface User extends SystemAccountIdentity {
		id: string;
		name: string;
		email: string;
		enabled: boolean;
	}

	const id = $props.id();
	let domains = $state<AdminDomain[]>([]);
	let domainId = $state('');
	let loadingDomains = $state(true);
	let domainsError = $state('');
	let loadedAuthority = $state('');
	let allUsers = $state<User[]>([]);
	let query = $state('');
	let loadingUsers = $state(false);
	let usersError = $state('');
	let nextMarker = $state<string | null>(null);
	let granting = $state(false);
	let grantError = $state('');
	let domainsGeneration = 0;
	let usersGeneration = 0;
	let grantGeneration = 0;

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const authority = $derived($authDisplayContext.key);
	const logicalOwner = $derived(JSON.stringify([$auth.sessionId, $auth.userId, $auth.identityDomainId, $auth.domainId, projectId, $auth.isSystemAdmin, !!token]));
	let previousOwner = '';
	const domainsReady = $derived(loadedAuthority === authority && !loadingDomains && !domainsError);
	const selectedDomain = $derived(domainsReady ? domains.find(domain => domain.id === domainId) : undefined);
	const tableView = createTableView<User>({ rows: () => allUsers.filter(user => !isSystemAccount(user)), locale: () => intlLocale(), search: () => query, columns: () => [
		{ key: 'name', label: t('systemTable.name'), value: row => row.name },
		{ key: 'email', label: t('systemTable.email'), value: row => row.email },
		{ key: 'id', label: t('systemTable.userId'), value: row => row.id }
	] });
	const filtered = $derived(tableView.rows);

	function resetUsers(clearView = true) {
		usersGeneration++;
		grantGeneration++;
		allUsers = [];
		if (clearView) { query = ''; tableView.reset(); }
		nextMarker = null;
		usersError = '';
		grantError = '';
		loadingUsers = false;
		granting = false;
	}

	async function loadDomains() {
		const generation = ++domainsGeneration;
		const requestAuthority = authority;
		const requestToken = token;
		const requestProjectId = projectId;
		loadedAuthority = '';
		domains = [];
		domainId = '';
		resetUsers(previousOwner !== logicalOwner);
		previousOwner = logicalOwner;
		loadingDomains = true;
		domainsError = '';
		try {
			const result = await domainsApi.list({ token: requestToken, projectId: requestProjectId });
			if (generation !== domainsGeneration || requestAuthority !== authority) return;
			domains = result.items;
			loadedAuthority = requestAuthority;
		} catch (error) {
			if (generation === domainsGeneration && requestAuthority === authority) {
				domainsError = error instanceof Error ? error.message : domainT('scope.loadFailed');
			}
		} finally {
			if (generation === domainsGeneration && requestAuthority === authority) loadingDomains = false;
		}
	}

	async function loadUsers(append = false) {
		if (!selectedDomain || loadingUsers) return;
		const requestDomainId = domainId;
		const requestAuthority = authority;
		const requestToken = token;
		const requestProjectId = projectId;
		const marker = append ? nextMarker : null;
		const generation = ++usersGeneration;
		const current = () => generation === usersGeneration && requestAuthority === authority && requestDomainId === domainId;
		loadingUsers = true;
		usersError = '';
		try {
			const params = new URLSearchParams({ limit: '100' });
			if (marker) params.set('marker', marker);
			const result = await api.get<{ items: User[]; next_marker: string | null }>(
				domainPath(`/api/v1/admin/users?${params}`, requestDomainId), requestToken, requestProjectId,
			);
			if (!current()) return;
			allUsers = append ? [...allUsers, ...result.items] : result.items;
			nextMarker = result.next_marker;
		} catch (error) {
			if (current()) usersError = error instanceof Error ? error.message : domainT('users.loadFailed');
		} finally {
			if (current()) loadingUsers = false;
		}
	}

	function selectDomain(value: string) {
		if (granting) return;
		domainId = value;
		resetUsers();
		void loadUsers();
	}

	async function grant(user: User) {
		if (!selectedDomain || loadingUsers || usersError || granting || isSystemAccount(user) || !allUsers.some(item => item.id === user.id && !isSystemAccount(item))) return;
		const requestAuthority = authority;
		const requestDomainId = domainId;
		const generation = ++grantGeneration;
		const current = () => generation === grantGeneration && requestAuthority === authority && requestDomainId === domainId;
		granting = true;
		grantError = '';
		try {
			await api.post('/api/v1/admin/identity/system-roles/grant', { user_id: user.id }, token, projectId);
			if (!current()) return;
			onGranted();
			onClose();
		} catch (error) {
			if (current()) grantError = error instanceof Error ? error.message : t('systemGrant.failed');
		} finally {
			if (current()) granting = false;
		}
	}

	$effect(() => {
		authority;
		untrack(() => { void loadDomains(); });
		return () => { domainsGeneration++; usersGeneration++; grantGeneration++; };
	});
</script>

{#snippet usersFailure()}
	<Alert tone="danger" class="my-3">{usersError}</Alert>
	<Button variant="secondary" size="sm" onclick={() => loadUsers(!!nextMarker)}>{domainT('actions.refresh')}</Button>
{/snippet}

{#snippet usersPlaceholder()}
	{#if usersError}
		{@render usersFailure()}
	{:else if loadingUsers && allUsers.length === 0}
		<LoadingState variant="surface" label={t('systemGrant.loading')} />
	{:else}
		<p class="px-4 py-6 text-center text-sm text-ink-2">{allUsers.length ? tc('table.noMatches') : t('systemGrant.empty')}</p>
	{/if}
{/snippet}

<!-- svelte-ignore a11y_click_events_have_key_events -->
<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	use:dialogFocus={{ enabled: true, onEscape: () => { if (!granting) onClose(); } }}
	class="fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50"
	onclick={(event) => { if (!granting && event.target === event.currentTarget) onClose(); }}
	role="dialog" aria-modal="true" aria-labelledby={`${id}-title`}
	tabindex="-1"
>
	<div
		class="bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-lg mx-4 max-h-[88dvh] overflow-y-auto shadow-[var(--shadow-restraint)]"
	>
		<h2 id={`${id}-title`} class="text-lg font-semibold text-ink-0 mb-4">{t('systemGrant.title')}</h2>

		<Field for={`${id}-domain`} label={domainT('scope.domain')}>
			<SearchSelect id={`${id}-domain`} value={domainsReady ? domainId : ''} options={domainsReady ? domains.map(domain => ({ value: domain.id, label: domain.name, description: domain.id })) : []} loading={loadingDomains} disabled={!domainsReady || granting} placeholder={domainT('scope.choose')} ariaLabel={domainT('scope.domain')} onchange={selectDomain} />
		</Field>
		{#if domainsError}
			<Alert tone="danger" class="my-3">{domainsError}</Alert>
			<Button variant="secondary" size="sm" onclick={loadDomains}>{domainT('actions.refresh')}</Button>
		{:else if !selectedDomain}
			{#if loadingDomains}<LoadingState variant="inline" label={domainT('state.loading')} />{:else}<p class="my-3 text-sm text-ink-2" role="status">{domainT('scope.required')}</p>{/if}
		{/if}

		{#if selectedDomain}
		{#if grantError}<Alert tone="danger" class="my-3">{grantError}</Alert>{/if}
		{#if usersError && filtered.length}{@render usersFailure()}{/if}

		<RegexSearch id={`${id}-search`} bind:value={query} /><TableViewControls view={tableView} />
		<p class="text-xs text-ink-2">{tc('table.loadedScope')}</p>

		{#if granting}<div class="mb-3"><LoadingState variant="inline" label={t('systemGrant.granting')} /></div>{/if}
		<div aria-busy={granting || loadingUsers} class="overflow-y-auto max-h-72 rounded-lg border border-line-2">
        <ResponsiveTable>
          {#snippet cards()}
            {#each filtered as u (u.id)}
              <CompactResourceCard>
                <strong class="break-words text-sm">{u.name}</strong>
                <p class="break-all text-xs text-ink-2">{u.email || '-'}</p>
                {#snippet actions()}<Button variant="secondary" size="sm" disabled={granting || loadingUsers || !!usersError} onclick={() => grant(u)}>{domainT('systemGrant.grant')}</Button>{/snippet}
                {#snippet details()}<dl class="text-xs"><dt class="text-ink-2">{t('systemTable.userId')}</dt><dd class="break-all font-mono">{u.id}</dd></dl>{/snippet}
              </CompactResourceCard>
            {:else}
              {@render usersPlaceholder()}
            {/each}
          {/snippet}
				<table class="w-full text-sm"><thead><tr><TableColumnHeader view={tableView} columnKey="name" /><TableColumnHeader view={tableView} columnKey="email" /><TableColumnHeader view={tableView} columnKey="id" /><th></th></tr></thead>
					<tbody>
						{#each filtered as u (u.id)}
							<tr class="border-b border-line/50 hover:bg-surface-sunken/50 transition-colors" in:rowEnter out:rowExit use:rowChanged={u}>
								<td class="px-4 py-2 text-ink-0 text-xs">{u.name}</td>
								<td class="px-4 py-2 text-ink-2 text-xs">{u.email || '-'}</td>
								<td class="px-4 py-2 text-ink-2 font-mono text-xs">{u.id.slice(0, 8)}</td>
								<td class="px-4 py-2"><Button variant="secondary" size="sm" disabled={granting || loadingUsers || !!usersError} onclick={() => grant(u)}>{domainT('systemGrant.grant')}</Button></td>
							</tr>
						{:else}
							<TablePlaceholderRow colspan={4}>{@render usersPlaceholder()}</TablePlaceholderRow>
						{/each}
					</tbody>
				</table>
        </ResponsiveTable>
		</div>
		{#if nextMarker}
			<Alert tone="info" class="my-3">{domainT('systemGrant.partial')}</Alert>
			<Button variant="secondary" size="sm" disabled={loadingUsers || granting} onclick={() => loadUsers(true)}>
				{#if loadingUsers}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{domainT('systemGrant.loadMore')}
			</Button>
		{/if}
		{/if}

		<div class="flex justify-end mt-4">
			<button
				onclick={onClose}
				disabled={granting}
				class="px-4 py-2 bg-surface-selected hover:bg-surface-selected text-ink-0 text-sm font-medium rounded-lg"
			>
				{t('systemGrant.cancel')}
			</button>
		</div>
	</div>
</div>
