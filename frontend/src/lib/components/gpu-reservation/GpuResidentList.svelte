<script lang="ts">
	import { interceptResidentDetail, residentDetailHref } from './residentDetailLink';
	import { Button, CompactResourceCard, Pill, ResponsiveTable, TableShell } from '$lib/components/ui';
	import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import type { Project } from '$lib/stores/auth';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import type { NetworkInfo } from '$lib/types/networks';
	import { residentAddress, residentErrorText, residentManagementLabel, residentRemovalLabel, residentRemovalStuck, residentResizeUnfinished, residentShownStatus, residentStatusLabel } from '$lib/utils/residentStatus';

	interface Catalog {
		flavors: FlavorOption[];
		images: ImageInfo[];
		networks: NetworkInfo[];
	}
	let { residents, projects, catalogs, loading, removing, onremove, onopendetail }: {
		residents: ResidentInstance[];
		projects: Project[];
		catalogs: ReadonlyMap<string, Catalog>;
		loading: boolean;
		removing: string | null;
		onopendetail?: (id: string) => void;
		onremove: (resident: ResidentInstance) => void;
	} = $props();

	const number = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 3 }));
	const rows = $derived(residents.map(resident => {
		const catalog = resident.project_id ? catalogs.get(resident.project_id) : undefined;
		const flavor = catalog?.flavors.find(entry => entry.id === resident.flavor_id);
		const disk = resident.boot_volume_size_gb ?? flavor?.disk;
		const spec = [
			...(flavor ? [t('row.cpu', { value: number.format(flavor.vcpus) }), t('row.ram', { value: number.format(flavor.ram / 1024) })] : []),
			...(disk ? [t('row.disk', { value: number.format(disk) })] : []),
		];
		return {
			resident,
			project: projects.find(entry => entry.id === resident.project_id)?.name ?? resident.project_id,
			gpu: t('row.gpu', { profile: resident.gpu_profile, count: number.format(resident.gpu_count) }),
			spec: spec.join(' · '),
			image: catalog?.images.find(entry => entry.id === resident.image_id)?.name || resident.image_id,
			network: catalog?.networks.find(entry => entry.id === resident.network_id)?.name || resident.network_id,
		};
	}));

</script>

{#snippet tableState()}
	{#if loading && residents.length === 0}
		<LoadingState variant="surface" />
	{:else}
		<p class="text-sm text-ink-2">{tr('resident.empty')}</p>
	{/if}
{/snippet}

{#snippet instanceName(resident: ResidentInstance)}
	<a class="break-words font-medium text-accent underline underline-offset-2" href={residentDetailHref(resident.resident_id)} onclick={(event) => interceptResidentDetail(event, resident.resident_id, onopendetail)}>{resident.name}</a>
{/snippet}

{#snippet status(resident: ResidentInstance)}
	<Pill tone="neutral">{residentManagementLabel(resident.management)}</Pill>
	{@const shown = residentShownStatus(resident)}
	<Pill tone={resident.ready ? 'success' : shown === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(shown)}</Pill>
	{#if resident.last_error_code}
		<p class="mt-1 max-w-52 break-words text-xs text-ink-2">{residentErrorText(resident.last_error_code)}</p>
	{/if}
	{#if resident.status === 'error' && resident.management !== 'linked' && !resident.removal && !residentResizeUnfinished(resident)}
		<p class="mt-1 max-w-52 text-xs text-ink-2">{tr('resident.needsAttention')}</p>
	{/if}
{/snippet}

{#snippet residentActions(resident: ResidentInstance)}
	{@const label = residentRemovalLabel(resident.management)}
	<div class="flex flex-wrap items-center gap-2">
		<Button variant="secondary" size="sm" href={residentDetailHref(resident.resident_id)} onclick={(event) => interceptResidentDetail(event, resident.resident_id, onopendetail)} ariaLabel={`${t('detail.action')}: ${resident.name}`}>{t('detail.action')}</Button>
		<Button variant="danger-outline" size="sm" ariaLabel={`${label} ${resident.name}`} disabled={removing !== null || (resident.status === 'removing' && !residentRemovalStuck(resident)) || residentResizeUnfinished(resident)} ariaBusy={removing === resident.resident_id} onclick={() => onremove(resident)}>{label}</Button>
	</div>
{/snippet}

	<ResponsiveTable embedded>
		{#snippet cards()}
			{#if residents.length === 0}<div class="col-span-full">{@render tableState()}</div>{/if}
			{#each rows as row (row.resident.resident_id)}
				<CompactResourceCard>
					<div class="flex flex-wrap items-start justify-between gap-2">
						<h3>{@render instanceName(row.resident)}</h3>
						<div>{@render status(row.resident)}</div>
					</div>
					<dl>
						<div><dt>{t('column.project')}</dt><dd>{row.project ?? '—'}</dd></div>
						<div><dt>{t('column.spec')}</dt><dd>{row.gpu}</dd>{#if row.spec}<dd>{row.spec}</dd>{/if}</div>
						<div><dt>{tr('resident.floatingIp')}</dt><dd class="font-mono">{residentAddress(row.resident) ?? '—'}</dd></div>
					</dl>
					{#snippet details()}
						<dl>
							<div><dt>{t('column.image')}</dt><dd>{row.image ?? '—'}</dd></div>
							<div><dt>{t('column.network')}</dt><dd>{row.network ?? '—'}</dd></div>
						</dl>
					{/snippet}
					{#snippet actions()}{@render residentActions(row.resident)}{/snippet}
				</CompactResourceCard>
			{/each}
		{/snippet}
		<TableShell density="compact">
			<table aria-label={tr('resident.title')}>
				<thead>
					<tr>
						<th scope="col">{tr('resident.name')}</th>
						<th scope="col">{t('column.project')}</th>
						<th scope="col">{t('column.spec')}</th>
						<th scope="col">{t('column.image')}</th>
						<th scope="col">{t('column.network')}</th>
						<th scope="col">{t('column.status')}</th>
						<th scope="col">{tr('resident.floatingIp')}</th>
						<th scope="col"><span class="sr-only">{t('detail.action')} / {tr('resident.remove')}</span></th>
					</tr>
				</thead>
				<tbody>
					{#if residents.length === 0}
						<TablePlaceholderRow colspan={8}>{@render tableState()}</TablePlaceholderRow>
					{/if}
					{#each rows as row (row.resident.resident_id)}
						<tr>
							<th scope="row">{@render instanceName(row.resident)}</th>
							<td class="max-w-44 break-all">{row.project ?? '—'}</td>
							<td><div>{row.gpu}</div>{#if row.spec}<div class="text-xs text-ink-2">{row.spec}</div>{/if}</td>
							<td class="max-w-44 break-all">{row.image ?? '—'}</td>
							<td class="max-w-44 break-all">{row.network ?? '—'}</td>
							<td>{@render status(row.resident)}</td>
							<td class="font-mono">{residentAddress(row.resident) ?? '—'}</td>
							<td>{@render residentActions(row.resident)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</TableShell>
	</ResponsiveTable>
