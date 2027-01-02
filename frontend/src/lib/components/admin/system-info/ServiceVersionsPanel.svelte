<script lang="ts">
	import TableControls from '$lib/components/ui/TableControls.svelte';
	import { t } from '$lib/i18n/ns/admin-ops';
	import { Alert, CompactResourceCard, LoadingState, ResponsiveTable, TableShell } from '$lib/components/ui';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import type { ServiceVersion, ServiceVersions } from '$lib/types/adminOverview';
	import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
	import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t as tc } from '$lib/i18n/ns/common';

	let { data, loading, failure }: {
		data: ServiceVersions | null;
		loading: boolean;
		failure: 'unavailable' | 'failed' | null;
	} = $props();
	const names: Record<ServiceVersion['service'], string> = {
		nova: 'Nova', neutron: 'Neutron', palimpsest: 'Palimpsest', drover: 'Drover', lumen: 'Lumen', waygate: 'Waygate',
	};
	const version = (row: ServiceVersion) => row.status === 'available' && row.version && row.version_kind
		? row.version : t('systemInfo.services.unknown');
	const kind = (row: ServiceVersion) => row.status === 'available' && row.version && row.version_kind
		? t(`systemInfo.services.kind.${row.version_kind}`) : t('systemInfo.services.notReported');
	const columns = $derived<TableColumn<ServiceVersion>[]>([
		{ key: 'service', label: t('systemInfo.services.service'), value: (row) => names[row.service] },
		{ key: 'status', label: t('systemInfo.services.status'), value: (row) => t(`systemInfo.services.status.${row.status}`) },
		{ key: 'version', label: t('systemInfo.services.version'), value: (row) => row.status === 'available' && row.version_kind ? row.version : null },
		{ key: 'kind', label: t('systemInfo.services.kind'), value: (row) => row.status === 'available' && row.version && row.version_kind ? kind(row) : null },
	]);
	const view = createTableView<ServiceVersion>({ rows: () => data?.services ?? [], columns: () => columns, locale: intlLocale });
</script>

{#snippet failureAlert()}
	{#if failure}
		<Alert tone={failure === 'unavailable' ? 'info' : 'danger'}>{t(`systemInfo.services.${failure === 'unavailable' ? 'endpointUnavailable' : 'loadFailed'}`)}</Alert>
	{/if}
{/snippet}

{#snippet placeholder()}
	{@render failureAlert()}
	{#if loading && !data?.services.length}
		<LoadingState variant="surface" label={t('systemInfo.services.loading')} />
	{:else if !failure}
		<p class="px-4 py-3 text-sm text-ink-2">{data?.services.length ? tc('table.noMatches') : t('systemInfo.services.empty')}</p>
	{/if}
{/snippet}

<section aria-labelledby="service-versions-heading" class="min-w-0 space-y-3">
	<div>
		<h2 id="service-versions-heading" class="text-base font-semibold text-ink-0">{t('systemInfo.services.title')}</h2>
		<p class="mt-1 max-w-prose text-sm text-ink-2">{t('systemInfo.services.description')}</p>
	</div>
	{#if view.rows.length}{@render failureAlert()}{/if}
	{#if loading && data?.services.length}<LoadingState variant="inline" label={t('systemInfo.services.loading')} />{/if}
	<TableControls {view} class="lg:hidden" />
		<ResponsiveTable>
			{#snippet cards()}
				{#each view.rows as row (row.service)}
					<CompactResourceCard>
						<h3 class="text-sm font-semibold text-ink-0">{names[row.service]}</h3>
						<p class="text-ink-2">{t(`systemInfo.services.status.${row.status}`)}</p>
						<dl>
							<div><dt>{t('systemInfo.services.version')}</dt><dd class="break-all">{version(row)}</dd></div>
							<div><dt>{t('systemInfo.services.kind')}</dt><dd>{kind(row)}</dd></div>
						</dl>
					</CompactResourceCard>
				{:else}
					{@render placeholder()}
				{/each}
			{/snippet}
			<TableShell>
				<table aria-labelledby="service-versions-heading">
					<thead><tr>
						{#each columns as column (column.key)}<TableColumnHeader {view} columnKey={column.key} />{/each}
					</tr></thead>
					<tbody>{#each view.rows as row (row.service)}<tr>
						<th scope="row" class="text-ink-0">{names[row.service]}</th>
						<td class="text-ink-2">{t(`systemInfo.services.status.${row.status}`)}</td>
						<td class="break-all text-ink-1">{version(row)}</td>
						<td class="text-ink-2">{kind(row)}</td>
					</tr>{:else}
						<TablePlaceholderRow colspan={columns.length}>{@render placeholder()}</TablePlaceholderRow>
					{/each}</tbody>
				</table>
			</TableShell>
		</ResponsiveTable>
</section>
