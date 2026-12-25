<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import { apiMut } from '$lib/api/mutations';
	import { flavorComposerApi } from '$lib/api/flavorComposer';
	import { Alert, Button, Field, SelectInput, TextInput } from '$lib/components/ui';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import FlavorComposer from '$lib/components/wizard/FlavorComposer.svelte';
	import SelectImage from '$lib/components/wizard/SelectImage.svelte';
	import { t } from '$lib/i18n/ns/gpu-resident';
	import { t as tr } from '$lib/i18n/ns/gpu-reservation';
	import { t as tv } from '$lib/i18n/ns/gpu-vpn';
	import { t as tw } from '$lib/i18n/ns/vm-wizard';
	import { auth } from '$lib/stores/auth';
	import { createFlavorComposer } from '$lib/stores/flavorComposer';
	import type { ImageInfo, Instance } from '$lib/types/compute';
	import { flavorCreateBlock, type FlavorOption } from '$lib/types/flavor';
	import type { ResidentInstance, ResidentManagement } from '$lib/types/gpuReservation';
	import type { NetworkInfo } from '$lib/types/networks';
	import type { ProtectionCreation } from '$lib/types/residentProtection';
	import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
	import ResidentProtectionCreate from './ResidentProtectionCreate.svelte';

	interface Catalog { flavors: FlavorOption[]; images: ImageInfo[]; networks: NetworkInfo[]; }
	interface QuotaPair { limit: number; in_use: number; }
	interface Quotas {
		native_compute?: { instances?: QuotaPair; cores?: QuotaPair | null; ram?: QuotaPair | null } | null;
		storage?: { gigabytes?: QuotaPair };
	}
	const FLAVORS = '/api/v1/flavors?capacity=create';
	const QUOTAS = '/api/v1/dashboard/quotas';
	const MAX_DISK = 16384;
	const SSH_USER = /^[a-z_][a-z0-9_\-]{0,31}$/;
	const ownId = $props.id();

	let { projectId, management, managementAccount, residents, loading, labelledBy, vpnAvailable = false, vpnOnlyAvailable = false, onchanged, oncatalog, saving = $bindable(false) }: {
		projectId: string;
		management: ResidentManagement;
		managementAccount?: string | null;
		residents: ResidentInstance[];
		loading: boolean;
		labelledBy: string;
		/** Offers private-only instances: the reservation VPN can enforce who reaches them. */
		vpnAvailable?: boolean;
		/** Whether the management network that private-only instances need is set up. */
		vpnOnlyAvailable?: boolean;
		onchanged: () => void | Promise<void>;
		oncatalog: (catalog: Catalog) => void;
		saving?: boolean;
	} = $props();
	let catalog = $state.raw<Catalog | null>(null);
	let instances = $state.raw<Instance[]>([]);
	let externalNetworks = $state.raw<ReadonlySet<string>>(new Set());
	let instanceId = $state('');
	let sshUserOverride = $state<string | null>(null);
	const sshUser = $derived(sshUserOverride ?? managementAccount ?? '');
	const instanceOptions = $derived.by(() => {
		const registered = new Set(residents.map(resident => resident.instance_id));
		return instances.flatMap(instance => {
			if (instance.status !== 'ACTIVE' || instance.task_state || registered.has(instance.id)) return [];
			const address = instance.ip_addresses.find(ip => ip.type === 'floating')?.addr
				|| instance.ip_addresses.find(ip => ip.type === 'fixed' && externalNetworks.has(ip.network_name))?.addr;
			if (address) return [{ instance, address }];
			const inside = vpnAvailable && instance.ip_addresses.find(ip => ip.type === 'fixed' && !ip.addr.includes(':'))?.addr;
			return inside ? [{ instance, address: tv('create.privateAddress', { address: inside }) }] : [];
		});
	});
	let composed = $state.raw<FlavorOption | null>(null);
	let quotas = $state.raw<Quotas | null>(null);
	let canWrite = $state(false);
	let optionsLoading = $state(true);
	let optionsError = $state(false);
	let refreshing = $state(false);
	let refreshError = $state<string | null>(null);
	let name = $state('');
	let flavorId = $state<string | null>(null);
	let imageId = $state<string | null>(null);
	let networkId = $state('');
	let vpnOnly = $state(false);
	let disk = $state(20);
	let protection = $state.raw<ProtectionCreation>({ ready: false });
	let error = $state('');
	let pendingRequest: { fingerprint: string; id: string } | null = null;
	let reload = $state(0);
	let composerReset = $state(0);
	const lifetime = new AbortController();
	let flavorRequest: AbortController | null = null;

	const composer = createFlavorComposer({
		invalidate: () => { flavorId = null; composed = null; },
		select: flavor => {
			composed = flavor;
			flavorId = flavor.id;
			publishCatalog();
		},
		restore: id => { flavorId = id; },
	}, { projectScoped: true });

	onDestroy(() => {
		lifetime.abort();
		composer.destroy();
	});

	function publishCatalog(): void {
		if (!catalog) return;
		oncatalog(composed && !catalog.flavors.some(flavor => flavor.id === composed?.id)
			? { ...catalog, flavors: [composed, ...catalog.flavors] } : catalog);
	}

	$effect(() => {
		// Retry explicitly. Token rotation keeps the in-flight scoped API request and form draft.
		void reload;
		const target = projectId;
		const token = untrack(() => $auth.token);
		if (token) void loadOptions(token, target);
	});

	async function loadOptions(token: string, target: string): Promise<void> {
		optionsLoading = true;
		optionsError = false;
		const opts = { signal: lifetime.signal };
		try {
			const permissionsRequest = api.get<{ can_write: boolean }>(
				'/api/v1/projects/current/permissions', token, target, { ...opts, refresh: true },
			);
			if (management === 'linked') {
				const [permissions, servers, networks] = await Promise.all([
					permissionsRequest,
					api.get<Instance[]>('/api/v1/instances', token, target, { ...opts, refresh: true }),
					api.get<NetworkInfo[]>('/api/v1/networks', token, target, opts),
				]);
				if (lifetime.signal.aborted) return;
				canWrite = permissions.can_write;
				externalNetworks = new Set(networks.filter(network => network.is_external).map(network => network.name));
				instances = servers;
				return;
			}
			const [flavors, images, networks, permissions, projectQuotas] = await Promise.all([
				api.get<FlavorOption[]>(FLAVORS, token, target, opts),
				api.get<ImageInfo[]>('/api/v1/images', token, target, opts),
				api.get<NetworkInfo[]>('/api/v1/networks', token, target, opts),
				permissionsRequest,
				api.get<Quotas>(QUOTAS, token, target, opts).catch(() => null),
			]);
			if (lifetime.signal.aborted) return;
			catalog = { flavors, images, networks };
			quotas = projectQuotas;
			canWrite = permissions.can_write;
			composer.configure(false, target, canWrite);
			publishCatalog();
		} catch {
			if (!lifetime.signal.aborted) optionsError = true;
		} finally {
			if (!lifetime.signal.aborted) optionsLoading = false;
		}
	}

	const gpuFlavors = $derived(catalog?.flavors.filter(isGpuFlavor) ?? []);
	const mode = $derived($composer.mode);
	const selected = $derived(composed ?? gpuFlavors.find(flavor => flavor.id === flavorId));
	const draftFlavor = $derived(mode === 'compose' ? $composer.options?.selection : selected);
	const selectedImage = $derived(catalog?.images.find(image => image.id === imageId));
	const minDisk = $derived(Math.max(1, Math.ceil(selectedImage?.min_disk ?? 0)));
	const validDisk = $derived(Number.isInteger(disk) && disk >= minDisk && disk <= MAX_DISK);
	const quota = $derived({ ...quotas?.native_compute, gigabytes: quotas?.storage?.gigabytes });
	const volumeQuotaShort = $derived(quota.gigabytes != null && quota.gigabytes.limit >= 0
		&& disk > quota.gigabytes.limit - quota.gigabytes.in_use);
	const needsGpu = $derived(mode === 'compose' && !$composer.composition.gpu_profile_id);
	const flavorReady = $derived.by(() => {
		if (needsGpu || !$composer.ready || $composer.saving || $composer.unknown) return false;
		if (selected) return isGpuFlavor(selected) && flavorCreateBlock(selected) === null;
		return $composer.mode === 'compose' && composer.canSave();
	});
	const canSubmit = $derived(canWrite && !loading && !optionsLoading && !optionsError && !saving && (
		management === 'linked'
			? instanceOptions.some(({ instance }) => instance.id === instanceId) && SSH_USER.test(sshUser)
			: !refreshing && !refreshError && Boolean(name.trim() && selectedImage) && validDisk && !volumeQuotaShort && flavorReady && protection.ready
	));

	function isGpuFlavor(flavor: FlavorOption): boolean {
		const aliases = flavor.gpu_primary_aliases;
		return Boolean(aliases?.length && aliases[0].profile_name
			&& aliases.every(alias => alias.profile_name === aliases[0].profile_name
				&& alias.resource_class === aliases[0].resource_class && alias.count > 0));
	}

	function selectImage(id: string): void {
		imageId = id;
		const minimum = catalog?.images.find(image => image.id === id)?.min_disk ?? 0;
		if (disk < minimum) disk = Math.ceil(minimum);
	}

	async function refreshFlavors(refreshMode: 'manual' | 'periodic', allowWhileSaving = false): Promise<FlavorOption[] | null> {
		const token = $auth.token;
		if (!catalog || !token || lifetime.signal.aborted || (saving && !allowWhileSaving)) return null;
		if (refreshMode === 'periodic' && refreshing) return null;
		const target = projectId;
		flavorRequest?.abort();
		const controller = new AbortController();
		flavorRequest = controller;
		const signal = AbortSignal.any([controller.signal, lifetime.signal]);
		refreshing = true;
		const savedId = composed?.id;
		try {
			const [flavors, saved] = await Promise.all([
				api.get<FlavorOption[]>(FLAVORS, token, target, { signal, refresh: true }),
				savedId ? flavorComposerApi.history({ token, projectId: target, targetProjectId: target, admin: false }, signal) : null,
			]);
			if (signal.aborted) return null;
			catalog = { ...catalog, flavors };
			if (saved && composed?.id === savedId) composed = saved.items.find(flavor => flavor.id === savedId) ?? null;
			publishCatalog();
			refreshError = null;
			return flavors;
		} catch {
			if (!signal.aborted) refreshError = tw('flavor.block.unchecked');
			return null;
		} finally {
			if (!signal.aborted) refreshing = false;
		}
	}

	async function managedBody() {
		if (!selectedImage) return null;
		const body = {
			management: 'managed',
			name: name.trim(),
			image_id: selectedImage.id,
			network_id: networkId || null,
			availability_zone: null,
			security_groups: [],
			boot_volume_size_gb: disk,
			...(vpnAvailable && vpnOnlyAvailable && vpnOnly ? { vpn_only: true } : {}),
			...(protection.body ? { protection: protection.body } : {}),
		};
		const previousFlavorId = selected?.id;
		let admitted: FlavorOption | null | undefined;
		if (previousFlavorId) {
			const refreshed = await refreshFlavors('manual', true);
			if (!refreshed) return null;
			admitted = composed?.id === previousFlavorId ? composed : refreshed.find(flavor => flavor.id === previousFlavorId);
		} else if (await composer.refresh('manual') && await composer.save()) {
			admitted = composed;
		}
		if (lifetime.signal.aborted) return null;
		if (!admitted || !isGpuFlavor(admitted) || flavorCreateBlock(admitted) !== null) {
			error = tw('flavor.block.unchecked');
			return null;
		}
		return { ...body, flavor_id: admitted.id };
	}

	async function add(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!canSubmit) return;
		const target = projectId;
		saving = true;
		error = '';
		try {
			const body = management === 'linked'
				? { management, instance_id: instanceId, ssh_user: sshUser }
				: await managedBody();
			const token = $auth.token;
			if (!body || !token || lifetime.signal.aborted) return;
			const fingerprint = JSON.stringify(body);
			if (pendingRequest?.fingerprint !== fingerprint) pendingRequest = { fingerprint, id: crypto.randomUUID() };
			const residentId = pendingRequest.id;
			await apiMut(tr('resident.add'), () => withLocalizedReservationErrors(() => api.post(
				'/api/v1/gpu-reservations/resident-instances',
				{ ...body, resident_id: residentId },
				token,
				target,
				{ idempotencyKey: residentId, signal: lifetime.signal },
			)), { successMessage: tr('resident.added') });
			if (lifetime.signal.aborted) return;
			pendingRequest = null;
			if (management === 'linked') {
				instances = instances.filter(instance => instance.id !== instanceId);
				instanceId = '';
				sshUserOverride = null;
				await onchanged();
				return;
			}
			name = '';
			vpnOnly = false;
			composer.setMode('compose');
			composer.edit({ vcpus: 2, ram_mb: 1024, gpu_profile_id: null, gpu_count: 0 });
			flavorId = null;
			composed = null;
			composerReset += 1;
			if (!validDisk) disk = minDisk;
			quotas = null;
			const quotaToken = $auth.token;
			await Promise.all([
				refreshFlavors('manual', true),
				composer.refresh('manual'),
				quotaToken && api.get<Quotas>(QUOTAS, quotaToken, target, { signal: lifetime.signal, refresh: true })
					.then(fresh => { if (!lifetime.signal.aborted) quotas = fresh; })
					.catch(() => undefined),
			]);
			if (lifetime.signal.aborted) return;
			await onchanged();
		} catch (caught) {
			if (!lifetime.signal.aborted) error = reservationErrorText(caught, tr('error.generic'));
		} finally {
			saving = false;
		}
	}
</script>

{#if optionsLoading}
	<LoadingState variant="section" />
{:else if optionsError}
	<Alert flat tone="danger">
		{management === 'linked' ? t('management.instancesFailed') : t('create.optionsFailed')}
		{#snippet actions()}<Button variant="secondary" onclick={() => { reload += 1; }}>{tw('flavor.refresh.retry')}</Button>{/snippet}
	</Alert>
{:else if !canWrite}
	<Alert flat tone="warning">{management === 'linked' ? t('management.readOnly') : t('create.readOnly')}</Alert>
{:else}
	<form aria-labelledby={labelledBy} aria-busy={saving} class="space-y-5" onsubmit={add}>
		{#if error}<Alert flat tone="danger">{error}</Alert>{/if}
		{#if management === 'linked'}
			<Field label={t('management.instance')} for={`${ownId}-instance`} required>
				<SelectInput id={`${ownId}-instance`} name="instance_id" bind:value={instanceId} required disabled={saving || instanceOptions.length === 0}>
					<option value="" disabled>{instanceOptions.length ? t('management.selectInstance') : t('management.noInstances')}</option>
					{#each instanceOptions as { instance, address } (instance.id)}
						<option value={instance.id}>{instance.name} · {instance.flavor_display_name || instance.flavor_name || instance.flavor_id || '—'} · {address} · {instance.status}</option>
					{/each}
				</SelectInput>
			</Field>
			<Field label={t('management.sshUser')} for={`${ownId}-ssh-user`} help={t('management.sshUserHelp')} required>
				<TextInput id={`${ownId}-ssh-user`} name="ssh_user" value={sshUser} maxlength={32} pattern={SSH_USER.source} autocomplete="off" required disabled={saving} oninput={(event) => {
					if (event.currentTarget instanceof HTMLInputElement) sshUserOverride = event.currentTarget.value;
				}} />
			</Field>
		{:else if catalog}
			<div class="grid gap-4 md:grid-cols-2">
				<Field label={tr('resident.name')} for={`${ownId}-name`} required>
					<TextInput id={`${ownId}-name`} name="name" bind:value={name} maxlength={64} autocomplete="off" required disabled={saving} />
				</Field>
				<Field label={tw('config.network.label')} for={`${ownId}-network`}>
					<SelectInput id={`${ownId}-network`} name="network_id" bind:value={networkId} disabled={saving}>
						<option value="">{tw('config.network.default')}</option>
						{#each catalog.networks as network (network.id)}
							<option value={network.id}>{tw('config.network.option', { name: network.name || network.id, isDefault: false, isExternal: Boolean(network.is_external), isShared: Boolean(network.is_shared) })}</option>
						{/each}
					</SelectInput>
				</Field>
			</div>
			{#if vpnAvailable}
				<div>
					<label class="inline-flex min-h-11 items-center gap-2 text-sm text-ink-0">
						<input type="checkbox" name="vpn_only" class="accent-accent" bind:checked={vpnOnly} disabled={saving || !vpnOnlyAvailable} aria-describedby={`${ownId}-vpn-only-help`} />{tv('create.vpnOnly')}
					</label>
					<p id={`${ownId}-vpn-only-help`} class="max-w-3xl text-sm text-ink-2">{vpnOnlyAvailable ? tv('create.vpnOnlyHelp') : tv('create.vpnOnlyNeedsSetup')}</p>
				</div>
			{/if}
			<fieldset class="min-w-0 space-y-3" disabled={saving} inert={saving}>
				<legend class="mb-2 font-medium text-ink-0">{t('column.spec')}</legend>
				{#key composerReset}
					<FlavorComposer controller={composer} gpuOnly flavors={gpuFlavors} selectedId={flavorId} selectedName={selected?.name} onSelect={(id) => {
						if (!gpuFlavors.some(flavor => flavor.id === id && flavorCreateBlock(flavor) === null)) return;
						composed = null;
						flavorId = id;
						composer.rememberSelection(id);
					}} {quota} bootVolumeSizeGb={validDisk ? disk : 0} {refreshing} {refreshError} onRefresh={refreshFlavors} />
				{/key}
				{#if needsGpu}<p class="text-sm text-ink-2">{t('create.gpuRequired')}</p>{/if}
			</fieldset>
			<fieldset class="min-w-0 space-y-3" disabled={saving} inert={saving}>
				<legend class="mb-2 font-medium text-ink-0">{t('column.image')}</legend>
				<SelectImage images={catalog.images} selectedId={imageId} selectedFlavor={draftFlavor ?? null} onSelect={selectImage} />
				<Field label={t('create.disk')} for={`${ownId}-disk`} required help={selectedImage && minDisk > 1 ? tw('config.rootDisk.minimumHelp', { min: minDisk }) : undefined}>
					<TextInput id={`${ownId}-disk`} name="boot_volume_size_gb" type="number" inputmode="numeric" value={Number.isNaN(disk) ? '' : String(disk)} min={minDisk} max={MAX_DISK} step={1} required oninput={(event) => {
						if (event.currentTarget instanceof HTMLInputElement) disk = event.currentTarget.valueAsNumber;
					}} />
				</Field>
				{#if volumeQuotaShort}<Alert flat tone="warning">{tw('flavor.block.quota')}</Alert>{/if}
			</fieldset>
			{#key composerReset}
				{#if $auth.token}<ResidentProtectionCreate bind:value={protection} diskGb={validDisk ? disk : undefined} token={$auth.token} {projectId} disabled={saving} />{/if}
			{/key}
		{/if}
		<Button type="submit" disabled={!canSubmit} ariaBusy={saving}>{management === 'linked' ? t('management.link') : tr('resident.add')}</Button>
	</form>
{/if}
