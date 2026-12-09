<script lang="ts">
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { Alert, Button, Field, Pill, SelectInput, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-reservation';
	import { t as ti } from '$lib/i18n/ns/instance';
	import { auth, canWrite } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import type { ImageInfo } from '$lib/types/compute';
	import type { FlavorOption } from '$lib/types/flavor';
	import type { NetworkInfo } from '$lib/types/networks';
	import type { ResidentInstance } from '$lib/types/gpuReservation';
	import { consumerFlavorLabel } from '$lib/utils/flavorDisplay';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import { residentStatusLabel } from '$lib/utils/residentStatus';

	interface Props {
		residents: ResidentInstance[];
		gpuFlavors: FlavorOption[];
		images: ImageInfo[];
		networks: NetworkInfo[];
		loading: boolean;
		onchanged: () => void | Promise<void>;
	}

	let { residents, gpuFlavors, images, networks, loading, onchanged }: Props = $props();

	let name = $state('');
	let flavorId = $state('');
	let imageId = $state('');
	let networkId = $state('');
	let saving = $state(false);
	let error = $state('');

	$effect(() => {
		if (!flavorId && gpuFlavors.length) flavorId = gpuFlavors[0].id;
		if (!imageId && images.length) imageId = images[0].id;
	});

	const canAdd = $derived(Boolean($canWrite && !loading && !saving && name.trim() && flavorId && imageId));

	async function add(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!canAdd || !token || !projectId) return;
		saving = true;
		error = '';
		try {
			const residentId = crypto.randomUUID();
			await apiMut(t('resident.add'), () => withLocalizedReservationErrors(() => api.post(
				'/api/v1/gpu-reservations/resident-instances',
				{
					resident_id: residentId,
					name: name.trim(),
					image_id: imageId,
					flavor_id: flavorId,
					network_id: networkId || null,
					security_groups: [],
				},
				token,
				projectId,
				{ idempotencyKey: residentId },
			)), { successMessage: t('resident.added') });
			name = '';
			await onchanged();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.generic'));
		} finally {
			saving = false;
		}
	}

	async function remove(resident: ResidentInstance): Promise<void> {
		const token = $auth.token;
		const projectId = $auth.projectId;
		if (!token || !projectId) return;
		if (!(await confirmDialog(t('resident.removeConfirm', { name: resident.name }), { requiredText: resident.name }))) return;
		error = '';
		try {
			await apiMut(t('resident.remove'), () => withLocalizedReservationErrors(() => api.delete(
				`/api/v1/gpu-reservations/resident-instances/${encodeURIComponent(resident.resident_id)}`,
				token,
				projectId,
			)), { successMessage: t('resident.removed') });
			await onchanged();
		} catch (caught) {
			error = reservationErrorText(caught, t('error.generic'));
		}
	}
</script>

<section aria-labelledby="gpu-resident-title" aria-busy={saving} class="min-w-0 rounded-lg border border-line bg-surface-base p-4 md:p-6">
	<h2 id="gpu-resident-title" class="text-lg font-semibold text-ink-0">{t('resident.title')}</h2>
	<p class="mt-1 max-w-3xl text-sm text-ink-2">{t('resident.description')}</p>
	{#if error}<Alert tone="danger" class="mt-3">{error}</Alert>{/if}

	{#if residents.length === 0}
		<p class="mt-4 text-sm text-ink-2">{t('resident.empty')}</p>
	{:else}
		<ul class="mt-4 space-y-3">
			{#each residents as resident (resident.resident_id)}
				<li class="min-w-0 rounded-md border border-line p-3">
					<div class="flex flex-wrap items-start justify-between gap-3">
						<div class="min-w-0">
							<div class="flex flex-wrap items-center gap-2">
								<span class="font-medium text-ink-0">{resident.name}</span>
								<Pill tone={resident.ready ? 'success' : resident.status === 'error' ? 'danger' : 'neutral'}>{residentStatusLabel(resident.status)}</Pill>
							</div>
							<p class="mt-1 flex flex-wrap gap-x-3 text-sm text-ink-2"><span>{resident.gpu_profile} ×{resident.gpu_count}</span>{#if resident.floating_ip}<span>{t('resident.floatingIp')} <span class="font-mono">{resident.floating_ip}</span></span>{/if}</p>
						</div>
						<Button variant="danger-outline" ariaLabel="{t('resident.remove')} {resident.name}" disabled={resident.status === 'removing'} onclick={() => void remove(resident)}>{t('resident.remove')}</Button>
					</div>
					{#if resident.status === 'error'}<Alert tone="warning" class="mt-3">{t('resident.needsAttention')}</Alert>{/if}
				</li>
			{/each}
		</ul>
	{/if}

	{#if $canWrite}
		<form class="mt-6 space-y-4 border-t border-line pt-5" onsubmit={add}>
			<div>
				<h3 class="font-medium text-ink-0">{t('resident.add')}</h3>
				<p class="mt-1 text-sm text-ink-2">{t('resident.addHelp')}</p>
			</div>
			<div class="grid gap-4 md:grid-cols-2">
				<Field label={t('resident.name')} for="gpu-resident-name" required>
					<TextInput id="gpu-resident-name" name="resident_name" bind:value={name} maxlength={64} autocomplete="off" required />
				</Field>
				<Field label={ti('gpuReservation.profile')} for="gpu-resident-flavor" required>
					<SelectInput id="gpu-resident-flavor" name="resident_flavor_id" bind:value={flavorId} required disabled={loading || gpuFlavors.length === 0}>
						<option value="">{ti('gpuReservation.selectProfile')}</option>
						{#each gpuFlavors as flavor (flavor.id)}
							{@const aliases = flavor.gpu_primary_aliases ?? []}
							<option value={flavor.id}>{aliases[0]?.profile_name} ×{aliases.reduce((count, alias) => count + alias.count, 0)} · {consumerFlavorLabel(flavor)}</option>
						{/each}
					</SelectInput>
				</Field>
				<Field label={ti('gpuReservation.image')} for="gpu-resident-image" required>
					<SelectInput id="gpu-resident-image" name="resident_image_id" bind:value={imageId} required disabled={loading || images.length === 0}>
						<option value="">{ti('gpuReservation.selectImage')}</option>
						{#each images as image (image.id)}<option value={image.id}>{image.name || image.id}</option>{/each}
					</SelectInput>
				</Field>
				<Field label={ti('gpuReservation.network')} for="gpu-resident-network">
					<SelectInput id="gpu-resident-network" name="resident_network_id" bind:value={networkId} disabled={loading}>
						<option value="">{ti('gpuReservation.defaultNetwork')}</option>
						{#each networks as network (network.id)}<option value={network.id}>{network.name || network.id}</option>{/each}
					</SelectInput>
				</Field>
			</div>
			<Button type="submit" disabled={!canAdd} ariaBusy={saving}>{t('resident.add')}</Button>
		</form>
	{/if}
</section>
