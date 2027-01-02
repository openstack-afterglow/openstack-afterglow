<script lang="ts">
	import type { MemberApiKey, ServiceKey } from '$lib/api/chatDomainBilling';
	import { formatCredit } from '$lib/api/chatQuotas';
	import KeyCreationDomain from '$lib/components/chat/KeyCreationDomain.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
	import TableShell from '$lib/components/ui/TableShell.svelte';
	import { t } from '$lib/i18n/ns/chat-settings';
	import { t as commonT } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';

	type Row = ServiceKey | MemberApiKey;
	let { rows, labelledBy, revoke, busy = false }: {
		rows: readonly Row[];
		labelledBy: string;
		revoke?: (row: ServiceKey) => void;
		busy?: boolean;
	} = $props();

	function keyStatus(row: Row) {
		if (row.revoked_at) return 'revoked';
		if (row.expires_at && Date.parse(row.expires_at) <= Date.now()) return 'expired';
		return row.is_active ? 'active' : 'revoked';
	}

	function userName(row: Row) {
		return (row.key_kind === 'service' ? row.created_by_user_name : row.owner_user_name) || commonT('quota.unknown');
	}

	let personLabel = $derived(revoke ? t('keyInventory.creator') : t('keyInventory.owner'));
</script>

{#snippet identity(row: Row)}
	<span class="block break-words text-sm font-medium text-ink-1">{row.name || t('apiKeys.unnamed')}</span>
	<code class="break-all text-xs text-ink-2">{row.key_prefix}…</code>
	{#if row.key_kind === 'service'}
		<KeyCreationDomain domainId={row.created_domain_id ?? row.owner_domain_id} domainName={row.created_domain_name} />
	{/if}
{/snippet}

{#snippet status(row: Row)}
	{@const state = keyStatus(row)}
	<Pill tone={state === 'active' ? 'success' : state === 'expired' ? 'warning' : 'neutral'}>
		{state === 'active' ? t('keyInventory.active') : state === 'expired' ? t('apiKeys.expired') : t('apiKeys.revoked')}
	</Pill>
{/snippet}

{#snippet lastUsed(row: Row)}
	{#if row.last_used_at}
		<time datetime={row.last_used_at}>{new Date(row.last_used_at).toLocaleString(intlLocale())}</time>
	{:else}
		{t('apiKeys.unused')}
	{/if}
{/snippet}

{#snippet usage(row: Row)}
	{formatCredit(row.month_credited_cost, '0')} / {formatCredit(row.effective_monthly_credit_limit)}
{/snippet}

{#snippet action(row: Row)}
	{#if revoke && row.key_kind === 'service' && keyStatus(row) === 'active'}
		<Button variant="danger-outline" size="sm" onclick={() => revoke?.(row)} disabled={busy}>{t('apiKeys.revoke')}</Button>
	{/if}
{/snippet}

<ResponsiveTable embedded>
	<TableShell stickyHeader>
		<table aria-labelledby={labelledBy}>
			<thead>
				<tr>
					<th scope="col">{commonT('table.name')}</th>
					<th scope="col">{personLabel}</th>
					<th scope="col">{commonT('table.status')}</th>
					<th scope="col">{commonT('table.lastUsed')}</th>
					<th scope="col">{t('keyInventory.monthlyUsage')}</th>
					{#if revoke}<th scope="col">{t('keyInventory.actions')}</th>{/if}
				</tr>
			</thead>
			<tbody>
				{#each rows as row (row.id)}
					<tr>
						<th scope="row"><div class="max-w-60 py-2">{@render identity(row)}</div></th>
						<td><div class="max-w-48 break-words">{userName(row)}</div></td>
						<td>{@render status(row)}</td>
						<td>{@render lastUsed(row)}</td>
						<td>{@render usage(row)}</td>
						{#if revoke}<td>{@render action(row)}</td>{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	</TableShell>
	{#snippet cards()}
		<ul class="col-span-full divide-y divide-line border-y border-line">
			{#each rows as row (row.id)}
				<li class="space-y-2 py-3">
					<div class="flex flex-wrap items-start justify-between gap-2">
						<div class="min-w-0">{@render identity(row)}</div>
						{@render status(row)}
					</div>
					<dl class="grid gap-2 text-sm sm:grid-cols-3">
						<div class="min-w-0"><dt class="text-xs text-ink-2">{personLabel}</dt><dd class="break-words">{userName(row)}</dd></div>
						<div><dt class="text-xs text-ink-2">{commonT('table.lastUsed')}</dt><dd>{@render lastUsed(row)}</dd></div>
						<div><dt class="text-xs text-ink-2">{t('keyInventory.monthlyUsage')}</dt><dd class="tabular-nums">{@render usage(row)}</dd></div>
					</dl>
					{@render action(row)}
				</li>
			{/each}
		</ul>
	{/snippet}
</ResponsiveTable>
