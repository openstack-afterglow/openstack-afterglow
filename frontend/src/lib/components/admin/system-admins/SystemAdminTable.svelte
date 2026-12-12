<script lang="ts">
	import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
	import type { SystemAccountIdentity } from '$lib/types/common';
	import { isSystemAccount } from '$lib/utils/systemAccount';
	import SystemAccountNotice from '$lib/components/identity/SystemAccountNotice.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import { t as tc } from '$lib/i18n/ns/common';
	import { auth } from '$lib/stores/auth';
	import { authDisplayContext } from '$lib/stores/authDisplayContext';
	import { api } from '$lib/api/client';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { t } from '$lib/i18n/ns/admin-identity';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
  import Pill from '$lib/components/ui/Pill.svelte';

	interface SystemAdmin extends SystemAccountIdentity {
		user_id: string;
		name: string;
		email: string;
		enabled: boolean;
	}

	let {
		admins,
		loading = false,
		error = '',
		onRevoked,
	}: {
		admins: SystemAdmin[];
		loading?: boolean;
		error?: string;
		onRevoked: () => void;
	} = $props();

	let revoking = $state<string | null>(null);
	let revokeError = $state('');

	const token = $derived($auth.token ?? undefined);
	const projectId = $derived($auth.projectId ?? undefined);
	const currentUserId = $derived($auth.userId ?? '');

	async function revoke(admin: SystemAdmin) {
		if (isSystemAccount(admin)) return;
		if (revoking) return;
		const requestOwner = $authDisplayContext.key;
		const isSelf = admin.user_id === currentUserId;
		if (isSelf) {
			if (!(await confirmDialog(t('systemTable.revokeSelfConfirm')))) return;
		}
		if (requestOwner !== $authDisplayContext.key) return;
		if (isSystemAccount(admin)) return;
		revoking = admin.user_id;
		revokeError = '';
		try {
			await api.post('/api/v1/admin/identity/system-roles/revoke', { user_id: admin.user_id }, token, projectId);
			if (requestOwner !== $authDisplayContext.key) return;
			onRevoked();
		} catch (e) {
			if (requestOwner === $authDisplayContext.key) revokeError = e instanceof Error ? e.message : t('systemTable.revokeFailed');
		} finally {
			revoking = null;
		}
	}
	const tableSearchId = $props.id();
	let tableSearch = $state('');
	const tableView = createTableView<(typeof admins)[number]>({ rows: () => admins, locale: () => intlLocale(), search: () => tableSearch, columns: () => [{ key: 'name', label: t('systemTable.name'), value: row => row.name }, { key: 'email', label: t('systemTable.email'), value: row => row.email }, { key: 'status', label: t('systemTable.status'), value: row => row.enabled, format: (_, row) => t(row.enabled ? 'systemTable.enabled' : 'systemTable.disabled') }, { key: 'id', label: t('systemTable.userId'), value: row => row.user_id }] });
</script>

{#snippet placeholder()}
	{#if revokeError}<Alert tone="danger" class="mb-3">{revokeError}</Alert>{/if}
	{#if loading && !admins.length}
		<LoadingState variant="surface" />
	{:else if error}
		<Alert tone="danger" class="mb-3" title={t('systemPage.adminsFailed')}>{error}</Alert>
	{:else}
		<p class="py-4 text-sm text-ink-2">{admins.length ? tc('table.noMatches') : t('systemPage.empty')}</p>
	{/if}
{/snippet}

{#if revokeError && tableView.rows.length}
	<Alert tone="danger" class="mb-3">{revokeError}</Alert>
{/if}

<RegexSearch id={tableSearchId} bind:value={tableSearch} /><TableViewControls view={tableView} />
<ResponsiveTable>
  {#snippet cards()}
    {#each tableView.rows as admin (admin.user_id)}
      <CompactResourceCard>
        <div class="flex flex-wrap items-center justify-between gap-2"><strong class="break-words text-sm">{admin.name || '-'}</strong><Pill tone={admin.enabled ? 'success' : 'danger'}>{admin.enabled ? t('systemTable.enabled') : t('systemTable.disabled')}</Pill></div>
        <p class="break-all text-sm text-ink-2">{admin.email || '-'}</p>
        <SystemAccountNotice identity={admin} />
        {#snippet actions()}
          <Button variant="danger" size="sm" disabled={isSystemAccount(admin) || admins.length <= 1 || revoking === admin.user_id} title={admins.length <= 1 ? t('systemTable.lastAdminHelp') : undefined} onclick={() => revoke(admin)}>
            {#if revoking === admin.user_id}<LoadingState variant="control" label="" aria-hidden="true" />{t('systemTable.revoking')}{:else}{t('systemTable.revoke')}{/if}
          </Button>
        {/snippet}
        {#snippet details()}<dl class="text-xs"><dt class="text-ink-2">{t('systemTable.userId')}</dt><dd class="break-all font-mono">{admin.user_id}</dd></dl>{/snippet}
      </CompactResourceCard>
    {:else}
      {@render placeholder()}
    {/each}
  {/snippet}
<div class="overflow-x-auto">
	<table class="w-full text-sm">
		<thead>
			<tr class="border-b border-line text-ink-2 text-xs uppercase tracking-wide">
				<TableColumnHeader view={tableView} columnKey="name" />
				<TableColumnHeader view={tableView} columnKey="email" />
				<TableColumnHeader view={tableView} columnKey="status" />
				<TableColumnHeader view={tableView} columnKey="id" />
				<th class="text-left py-2"></th>
			</tr>
		</thead>
		<tbody>
			{#each tableView.rows as admin (admin.user_id)}
				<tr class="border-b border-line/50 text-xs hover:bg-surface-sunken/30 transition-colors" in:rowEnter out:rowExit use:rowChanged={admin}>
					<td class="py-2 pr-4 text-ink-0"><span class="max-md:block max-md:max-w-[66vw] max-md:truncate" title={admin.name || ''}>{admin.name || '-'}</span><SystemAccountNotice identity={admin} /></td>
					<td class="py-2 pr-4 text-ink-2">{admin.email || '-'}</td>
					<td class="py-2 pr-4">
						<span class="px-1.5 py-0.5 rounded text-xs font-medium {admin.enabled ? 'bg-green-900/30 text-green-400' : 'bg-red-900/30 text-red-400'}">
							{admin.enabled ? t('systemTable.enabled') : t('systemTable.disabled')}
						</span>
					</td>
					<td class="py-2 pr-4 text-ink-2 font-mono text-xs">{admin.user_id.slice(0, 8)}</td>
					<td class="py-2">
						{#if admins.length <= 1}
							<span title={t('systemTable.lastAdminHelp')} class="px-3 py-1 text-xs rounded bg-surface-sunken text-ink-2 cursor-not-allowed">{t('systemTable.revoke')}</span>
						{:else}
							<button aria-busy={revoking === admin.user_id}
								onclick={() => revoke(admin)}
								disabled={isSystemAccount(admin) || revoking === admin.user_id}
								class="px-3 py-1 text-xs rounded bg-[var(--color-state-danger)]/10 hover:bg-[var(--color-state-danger)]/20 text-[var(--color-state-danger-text)] disabled:opacity-30"
							>
								{#if revoking === admin.user_id}<span class="inline-flex items-center gap-2" role="status"><LoadingState variant="control" label="" aria-hidden="true" />{t('systemTable.revoking')}</span>{:else}{t('systemTable.revoke')}{/if}
							</button>
						{/if}
					</td>
				</tr>
			{:else}
				<TablePlaceholderRow colspan={5}>{@render placeholder()}</TablePlaceholderRow>
			{/each}
		</tbody>
	</table>
</div>
</ResponsiveTable>
