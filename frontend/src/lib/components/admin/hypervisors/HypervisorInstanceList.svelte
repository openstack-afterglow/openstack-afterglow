<script lang="ts" module>
	import type { TableViewState } from '$lib/utils/tableView.svelte';

	/** Owned by the caller, so search, sort and filters survive a reload of the host detail. */
	export type InstanceListState = TableViewState & { search: string };
</script>

<script lang="ts">
	import Button from '$lib/components/ui/Button.svelte';
	import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
	import ResourceIdentifier from '$lib/components/ui/ResourceIdentifier.svelte';
	import StatusChip from '$lib/components/ui/StatusChip.svelte';
	import TableFilterSheet from '$lib/components/ui/TableFilterSheet.svelte';
	import { getStatusLabel } from '$lib/config/statusColors';
	import { t } from '$lib/i18n/ns/admin-compute';
	import { t as tc } from '$lib/i18n/ns/common';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { abbreviatedIdentifier } from '$lib/utils/adminIdentityLabel';
	import { createTableView } from '$lib/utils/tableView.svelte';
	import type { HypervisorServer } from './HypervisorDetailPanel.svelte';

	const ownState = $state<InstanceListState>({ search: '', sort: null, filters: {} });
	let {
		servers,
		view: viewState = ownState,
		pending = false,
		onMigrate,
		onOpenDetail,
	}: {
		servers: HypervisorServer[];
		view?: InstanceListState;
		pending?: boolean;
		onMigrate: (serverId: string, serverName: string, type: 'live' | 'cold') => void;
		onOpenDetail: (serverId: string, projectId: string) => void;
	} = $props();
	const uid = $props.id();

	const domainName = (s: HypervisorServer) => s.domain_name || s.domain_id || null;
	const projectName = (s: HypervisorServer) => s.project_name || s.project_id || null;
	const flavorName = (s: HypervisorServer) => s.flavor_display_name ?? (s.flavor_name || s.flavor_id || s.flavor || null);

	/** Same-named domains or projects stay separate filter values, told apart by their short ID. */
	function ownerOption(idKey: 'domain_id' | 'project_id', nameOf: (s: HypervisorServer) => string | null) {
		return {
			value: nameOf,
			filterValues: (s: HypervisorServer) => (s[idKey] ? [s[idKey]] : []),
			format: (_: unknown, s: HypervisorServer) => {
				const name = nameOf(s) ?? '';
				const id = s[idKey];
				if (!id) return name;
				if (name === id) return abbreviatedIdentifier(id);
				return servers.some((other) => other[idKey] !== id && nameOf(other) === name) ? `${name} (${abbreviatedIdentifier(id)})` : name;
			},
		};
	}

	const view = createTableView<HypervisorServer>({
		rows: () => servers,
		locale: intlLocale,
		state: viewState,
		search: () => viewState.search,
		searchable: (s) => [s.name, s.id, domainName(s), projectName(s), s.status, getStatusLabel(s.status), flavorName(s)].map((value) => value ?? ''),
		columns: () => [
			{ key: 'name', label: t('hypervisors.removal.name'), value: (s) => s.name || s.id, filterable: false },
			{ key: 'id', label: t('hypervisors.removal.serverId'), value: (s) => s.id, filterable: false },
			{ key: 'status', label: t('hypervisors.removal.status'), value: (s) => s.status, format: (_, s) => getStatusLabel(s.status) },
			{ key: 'domain', label: t('hypervisors.detail.domain'), ...ownerOption('domain_id', domainName) },
			{ key: 'project', label: t('hypervisors.detail.project'), ...ownerOption('project_id', projectName) },
			{ key: 'flavor', label: t('hypervisors.detail.flavor'), value: flavorName },
		],
	});

	let copied = $state<{ id: string; ok: boolean } | null>(null);
	async function copy(id: string) {
		copied = null;
		try {
			await navigator.clipboard.writeText(id);
			copied = { id, ok: true };
		} catch {
			copied = { id, ok: false };
		}
	}
</script>

{#snippet owner(label: string, name: string | null | undefined, id: string | null | undefined, unknown: string)}
	<span class="owner">
		<span class="sr-only">{label}: </span>
		{#if id}
			<button type="button" class="owner-name" title={`ID: ${id}`} aria-label={`${label} ${name || abbreviatedIdentifier(id)} · ${tc('resource.copyId')}: ${id}`} onclick={() => copy(id)}>
				{name || abbreviatedIdentifier(id)}{#if copied?.id === id && copied.ok}<span aria-hidden="true"> ✓</span>{/if}
			</button>
			{#if copied?.id === id && !copied.ok}<code class="copy-fallback">{id}</code>{/if}
		{:else}
			<span>{name || unknown}</span>
		{/if}
	</span>
{/snippet}

<div class="instance-list">
	{#if servers.length || viewState.search}
		<div class="toolbar">
			<RegexSearch id={`${uid}-search`} bind:value={viewState.search} label={t('hypervisors.detail.instanceSearch')} placeholder={t('hypervisors.detail.instanceSearchPlaceholder')} class="toolbar-search" />
			<TableFilterSheet {view} iconTrigger selectAll />
		</div>
	{/if}
	<span class="sr-only" aria-live="polite">{copied ? tc(copied.ok ? 'resource.idCopied' : 'resource.idCopyFailed') : ''}</span>

	{#if view.rows.length === 0}
		<p class="py-3 text-xs text-ink-2">{servers.length ? tc('table.noMatches') : t('hypervisors.removal.serversEmpty')}</p>
	{:else}
		<div role="table" aria-label={t('hypervisors.detail.vmList', { count: servers.length })}>
			<div role="row" class="row head">
				<span role="columnheader">{t('hypervisors.removal.name')}</span>
				<span role="columnheader">{t('hypervisors.detail.domain')} / {t('hypervisors.detail.project')}</span>
				<span role="columnheader">{t('hypervisors.detail.flavor')}</span>
				<span role="columnheader">{t('hypervisors.removal.status')}</span>
				<span role="columnheader"><span class="sr-only">{t('hypervisors.detail.move')}</span></span>
			</div>
			{#each view.rows as s (s.id)}
				{@const flavor = flavorName(s) ?? t('hypervisors.detail.unavailable')}
				<div role="row" class="row" aria-label={`${s.name || s.id} (${s.id})`}>
					<div role="cell" class="name-cell">
						<button type="button" class="instance-name" disabled={!s.project_id} onclick={() => { if (s.project_id) onOpenDetail(s.id, s.project_id); }}>{s.name || abbreviatedIdentifier(s.id)}</button>
						<ResourceIdentifier id={s.id} />
					</div>
					<div role="cell" class="owner-cell">
						{@render owner(t('hypervisors.detail.domain'), s.domain_name, s.domain_id, t('hypervisors.detail.unknownDomain'))}
						<span class="separator" aria-hidden="true">/</span>
						{@render owner(t('hypervisors.detail.project'), s.project_name, s.project_id, t('hypervisors.detail.unknownOwner'))}
						{#if s.owner_status && s.owner_status !== 'known'}
							<span class="owner-note">{t(s.owner_status === 'deleted_project' ? 'hypervisors.detail.deletedProject' : s.owner_status === 'deleted_domain' ? 'hypervisors.detail.deletedDomain' : 'hypervisors.detail.unknownOwner')}</span>
						{/if}
					</div>
					<div role="cell" class="flavor-cell" title={s.flavor_id ? `${flavor} · ID: ${s.flavor_id}` : flavor}>
						<span class="sr-only">{t('hypervisors.detail.flavor')}: </span>{flavor}
					</div>
					<div role="cell" class="status-cell"><StatusChip status={s.status} /></div>
					<div role="cell" class="action-cell">
						{#if s.status === 'ACTIVE' || s.status === 'SHUTOFF'}
							<Button variant="outline" size="sm" disabled={pending} onclick={() => onMigrate(s.id, s.name, s.status === 'ACTIVE' ? 'live' : 'cold')}>{t('hypervisors.detail.move')}</Button>
						{/if}
					</div>
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	.instance-list { container-type: inline-size; min-width: 0; }
	.toolbar { display: flex; align-items: flex-start; gap: 0.5rem; margin-bottom: 0.5rem; }
	.toolbar :global(.toolbar-search) { flex: 1; min-width: 0; }
	/* The field label takes the first line; the settings button sits beside the input. */
	.toolbar :global(.table-filter-trigger) { margin-top: 1.5rem; }

	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto auto;
		grid-template-areas: 'name status action' 'owner owner owner' 'flavor flavor flavor';
		align-items: center;
		gap: 0 0.5rem;
		padding-block: 0.375rem;
		border-bottom: 1px solid var(--color-line);
		font-size: 0.75rem;
		color: var(--color-ink-2);
	}
	.row:last-child { border-bottom: 0; }
	.head { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
	.name-cell { grid-area: name; display: flex; flex-wrap: wrap; align-items: center; gap: 0 0.5rem; min-width: 0; }
	.owner-cell { grid-area: owner; display: flex; flex-wrap: wrap; align-items: center; column-gap: 0.375rem; min-width: 0; }
	.flavor-cell { grid-area: flavor; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
	.status-cell { grid-area: status; min-width: 0; }
	.action-cell { grid-area: action; justify-self: end; }
	.instance-name, .owner-name { min-height: 1.75rem; max-width: 100%; text-align: left; overflow-wrap: anywhere; }
	.instance-name { font-size: 0.8125rem; font-weight: 500; color: var(--color-ink-0); }
	.instance-name:disabled { color: var(--color-ink-2); }
	.instance-name:not(:disabled):hover, .owner-name:hover { color: var(--color-warm-text-hover); }
	.owner { min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
	.copy-fallback, .owner-note { display: block; }
	.owner-note { flex-basis: 100%; }

	@container (min-width: 40rem) {
		.row {
			grid-template-columns: minmax(0, 1.3fr) minmax(0, 1.1fr) minmax(0, 1fr) 6.5rem 4rem;
			grid-template-areas: 'name owner flavor status action';
		}
		.head { position: static; width: auto; height: auto; overflow: visible; clip-path: none; white-space: normal; font-weight: 500; }
		.head > :nth-child(1) { grid-area: name; }
		.head > :nth-child(2) { grid-area: owner; }
		.head > :nth-child(3) { grid-area: flavor; }
		.head > :nth-child(4) { grid-area: status; }
		.head > :nth-child(5) { grid-area: action; }
	}

	@media (max-width: 1023px), (pointer: coarse) {
		.instance-name, .owner-name { min-height: 2.75rem; }
		.action-cell :global(button) { min-height: 2.75rem; }
	}
</style>
