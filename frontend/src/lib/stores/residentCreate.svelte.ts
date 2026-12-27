import { get } from 'svelte/store';
import { api } from '$lib/api/client';
import { flavorComposerApi } from '$lib/api/flavorComposer';
import { apiMut } from '$lib/api/mutations';
import { t as tr } from '$lib/i18n/ns/gpu-reservation';
import { t as tw } from '$lib/i18n/ns/vm-wizard';
import { auth } from '$lib/stores/auth';
import { createFlavorComposer, type FlavorComposerController } from '$lib/stores/flavorComposer';
import { createExternalServerDraft, EXTERNAL_SERVERS } from '$lib/stores/externalServer.svelte';
import { createServerSetup } from '$lib/stores/serverSetup.svelte';
import { gpuOperations } from '$lib/stores/gpuOperations.svelte';
import type { ImageInfo, Instance } from '$lib/types/compute';
import { flavorCreateBlock, type FlavorOption } from '$lib/types/flavor';
import type { ResidentInstance, ResidentManagement, ResidentPreflight, SshReach } from '$lib/types/gpuReservation';
import type { NetworkInfo } from '$lib/types/networks';
import type { ProtectionChoice, ProtectionCreation } from '$lib/types/residentProtection';
import { noteExternalServer } from '$lib/utils/gpuOperationView';
import { reservationErrorText, withLocalizedReservationErrors } from '$lib/utils/gpuReservationErrors';
import { HIGH_PERFORMANCE_RULE_PATH, isSystem, type HighPerformanceRule } from '$lib/utils/highPerformance';
import { isWindowsImageMetadata } from '$lib/utils/instanceCreate';

export type ResidentStep = 'method' | 'image' | 'flavor' | 'network' | 'disk' | 'instance' | 'server' | 'review';

const MANAGED_STEPS: readonly ResidentStep[] = ['method', 'image', 'flavor', 'network', 'disk', 'review'];
const LINKED_STEPS: readonly ResidentStep[] = ['method', 'instance', 'review'];
const EXTERNAL_STEPS: readonly ResidentStep[] = ['method', 'server', 'review'];

/** Conditions the server can already tell. They stop the wizard instead of leaving an instance that never becomes ready. */
export type ResidentBlock = 'readOnly' | 'limit' | 'noGpu' | 'gpuInUse' | 'noFlavor' | 'instanceQuota' | 'sshClosed' | 'instanceSshClosed' | 'privateOnly';
/** Conditions that cannot be proven either way. They are shown and do not stop anyone. */
export type ResidentWarning = 'gpuUnknown' | 'noGpu' | 'gpuInUse' | 'quotaUnknown' | 'sshLimited' | 'sshUnknown' | 'privateUnknown';
/** What is still missing in the current step. */
export type ResidentMissing = 'project' | 'image' | 'windowsImage' | 'gpu' | 'flavor' | 'name' | 'nameTaken' | 'disk' | 'diskQuota' | 'protection' | 'instance' | 'sshUser' | 'server' | 'rebootName' | 'checking';

interface QuotaPair { limit: number; in_use: number }
interface Quotas {
	native_compute?: { instances?: QuotaPair; cores?: QuotaPair | null; ram?: QuotaPair | null } | null;
	storage?: { gigabytes?: QuotaPair };
}
interface Capacity {
	policy_ready: boolean;
	profiles: { domain_limit: number; project_limit: number; domain_available: number | null; project_available: number | null }[];
}
export interface LinkChoice { instance: Instance; address: string; private: boolean }

const FLAVORS = '/api/v1/flavors?capacity=create';
const QUOTAS = '/api/v1/dashboard/quotas';
const CAPACITY = '/api/v1/gpu-reservations/capacity';
const PERMISSIONS = '/api/v1/projects/current/permissions';
const RESIDENTS = '/api/v1/gpu-reservations/resident-instances';
export const MAX_DISK_GB = 16384;
const DEFAULT_DISK_GB = 20;
export const SSH_USER_PATTERN = /^[a-z_][a-z0-9_\-]{0,31}$/;
const DEFAULT_GROUP = 'default';
const REACH_RANK: Record<Exclude<SshReach, 'unknown'>, number> = { closed: 0, limited: 1, open: 2 };

export function isGpuFlavor(flavor: FlavorOption): boolean {
	const aliases = flavor.gpu_primary_aliases;
	return Boolean(aliases?.length && aliases[0].profile_name
		&& aliases.every((alias) => alias.profile_name === aliases[0].profile_name
			&& alias.resource_class === aliases[0].resource_class && alias.count > 0));
}

/** Whether it can serve bookings: one kind of approved GPU, or without a GPU a size that the server calls high-performance. */
export const isBookableFlavor = (flavor: FlavorOption): boolean => isGpuFlavor(flavor) || isSystem(flavor);

/** Whether the chosen groups let the management SSH in. Groups only add access, so the widest one decides. */
export function managementSshReach(preflight: ResidentPreflight | null, chosen: readonly string[]): SshReach {
	const groups = preflight?.security_groups;
	if (!groups) return 'unknown';
	const names = new Set(chosen.length ? chosen : [DEFAULT_GROUP]);
	if (preflight.default_always_attached) names.add(DEFAULT_GROUP);
	let best: Exclude<SshReach, 'unknown'> = 'closed';
	let unknown = false;
	for (const name of names) {
		const reach = groups.find((entry) => entry.name === name)?.ssh ?? 'unknown';
		if (reach === 'unknown') unknown = true;
		else if (REACH_RANK[reach] > REACH_RANK[best]) best = reach;
	}
	return best !== 'open' && unknown ? 'unknown' : best;
}

export interface ResidentCreateOptions {
	projectId: string;
	managementAccount: () => string | null | undefined;
	residents: () => readonly ResidentInstance[];
	vpnAvailable: () => boolean;
	/** Whether the management network that private-only instances need is set up. */
	vpnOnlyAvailable: () => boolean;
	/** Null while a system administrator has not allowed any network. */
	externalSetupCommand?: () => string | null | undefined;
	/** Whether this Afterglow has a public address that a server can fetch its setup script from. */
	setupAvailable?: () => boolean;
	onaccepted?: () => void;
}

/** The draft behind the resident instance wizard. Create it while a component initializes; call `destroy` afterwards. */
export function createResidentDraft(options: ResidentCreateOptions) {
	const lifetime = new AbortController();
	let scoped: AbortController | null = null;
	let flavorRequest: AbortController | null = null;
	let pendingRequest: { fingerprint: string; id: string } | null = null;

	let step = $state<ResidentStep>('method');
	let management = $state<ResidentManagement>('managed');
	let powerMode = $state<'resident' | 'on_demand'>('resident');
	let projectId = $state(options.projectId);
	let imageId = $state<string | null>(null);
	let flavorId = $state<string | null>(null);
	let composed = $state.raw<FlavorOption | null>(null);
	let networkId = $state('');
	let vpnOnly = $state(false);
	let securityGroups = $state.raw<readonly string[]>([]);
	let name = $state('');
	let disk = $state(DEFAULT_DISK_GB);
	/** Snapshots and backups of the boot disk: what was set, and what of it may be sent. */
	let protectionOn = $state(true);
	let protectionChoice = $state.raw<ProtectionChoice | null>(null);
	let protection = $state.raw<ProtectionCreation>({ ready: false });
	let instanceId = $state('');
	let sshUserOverride = $state<string | null>(null);

	let flavors = $state.raw<FlavorOption[]>([]);
	let images = $state.raw<ImageInfo[]>([]);
	let networks = $state.raw<NetworkInfo[]>([]);
	let instances = $state.raw<Instance[]>([]);
	let quotas = $state.raw<Quotas | null>(null);
	let capacity = $state.raw<Capacity | null>(null);
	let preflight = $state.raw<ResidentPreflight | null>(null);
	let privateCheck = $state.raw<{ key: string; checked: boolean; refusal: string | null } | null>(null);
	let instanceReach = $state.raw<{ id: string; reach: SshReach } | null>(null);
	let canWrite = $state(false);
	let loading = $state(true);
	let failed = $state(false);
	let rechecking = $state(false);
	let refreshing = $state(false);
	let refreshError = $state<string | null>(null);
	let saving = $state(false);
	let error = $state('');
	let submitted = $state<string | null>(null);

	const composer = createFlavorComposer({
		invalidate: () => { flavorId = null; composed = null; },
		select: (flavor) => {
			if (!isBookableFlavor(flavor)) return;
			composed = flavor;
			flavorId = flavor.id;
			if (step === 'flavor') step = 'network';
		},
		restore: (id) => { flavorId = id; },
	}, { projectScoped: true });
	let size = $state.raw(get(composer));
	const unsubscribe = composer.subscribe((value) => { size = value; });

	const external = createExternalServerDraft({
		projectId: () => projectId, managementAccount: options.managementAccount,
		setupCommand: () => options.externalSetupCommand?.(), signal: lifetime.signal,
	});
	const externalSetup = createServerSetup({
		projectId: () => projectId,
		signal: lifetime.signal,
		body: () => (missingName() === null && external.registration && (external.noReboot || external.rebootName === name.trim())
			? { kind: 'external', name: name.trim(), ...external.registration } : null),
		onregistered(residentId) {
			noteExternalServer(residentId);
			gpuOperations.track({ id: residentId, kind: 'link', name: name.trim(), residentId });
			options.onaccepted?.();
		},
	});
	const linkedSetup = createServerSetup({
		projectId: () => projectId,
		signal: lifetime.signal,
		body: () => (instanceId && SSH_USER_PATTERN.test(sshUser) ? { kind: 'linked', instance_id: instanceId, ssh_user: sshUser } : null),
	});
	const steps = $derived(management === 'linked' ? LINKED_STEPS : management === 'external' ? EXTERNAL_STEPS : MANAGED_STEPS);
	const index = $derived(Math.max(0, steps.indexOf(step)));
	const gpuFlavors = $derived(flavors.filter(isBookableFlavor));
	const flavor = $derived(composed ?? gpuFlavors.find((entry) => entry.id === flavorId) ?? null);
	const image = $derived(images.find((entry) => entry.id === imageId) ?? null);
	const minDisk = $derived(Math.max(1, Math.ceil(image?.min_disk ?? 0)));
	const quota = $derived({ ...quotas?.native_compute, gigabytes: quotas?.storage?.gigabytes });
	/** The server's answer for a size without a GPU, asked for while it is chosen. */
	let sizeAnswer = $state.raw<{ key: string; qualifies: boolean } | null>(null);
	const sizeKey = $derived(size.mode === 'compose' && !size.composition.gpu_profile_id && size.ready
		? `vcpus=${size.composition.vcpus}&ram_mb=${size.composition.ram_mb}` : null);
	const needsGpu = $derived(size.mode === 'compose' && !size.composition.gpu_profile_id
		&& !(sizeAnswer !== null && sizeAnswer.key === sizeKey && sizeAnswer.qualifies));
	$effect(() => {
		const key = sizeKey;
		if (!key || sizeAnswer?.key === key) return;
		const timer = setTimeout(() => {
			void readOptional<HighPerformanceRule>(`${HIGH_PERFORMANCE_RULE_PATH}?${key}`, lifetime.signal)
				.then((rule) => { if (rule && key === sizeKey) sizeAnswer = { key, qualifies: rule.qualifies === true }; });
		}, 200);
		return () => clearTimeout(timer);
	});
	const sshUser = $derived(sshUserOverride ?? options.managementAccount() ?? '');
	const linkChoices = $derived.by((): LinkChoice[] => {
		const registered = new Set(options.residents().map((resident) => resident.instance_id));
		const external = new Set(networks.filter((entry) => entry.is_external).map((entry) => entry.name));
		return instances.flatMap((instance): LinkChoice[] => {
			if (instance.status !== 'ACTIVE' || instance.task_state || registered.has(instance.id)) return [];
			const address = instance.ip_addresses.find((ip) => ip.type === 'floating')?.addr
				|| instance.ip_addresses.find((ip) => ip.type === 'fixed' && external.has(ip.network_name))?.addr;
			if (address) return [{ instance, address, private: false }];
			const inside = options.vpnAvailable() && instance.ip_addresses.find((ip) => ip.type === 'fixed' && !ip.addr.includes(':'))?.addr;
			return inside ? [{ instance, address: inside, private: true }] : [];
		});
	});
	const linkChoice = $derived(linkChoices.find((choice) => choice.instance.id === instanceId) ?? null);
	const sshReach = $derived(management === 'managed' ? managementSshReach(preflight, securityGroups)
		: instanceReach?.id === instanceId ? instanceReach.reach : 'unknown');

	/** Afterglow gives such an instance its own group for management SSH, so other rules apply to the chosen groups. */
	const privateOnly = $derived(management === 'managed' && vpnOnly && options.vpnAvailable() && options.vpnOnlyAvailable());
	const privateKey = $derived(privateOnly ? JSON.stringify([projectId, networkId, securityGroups]) : null);
	const privateAnswer = $derived(privateCheck?.key === privateKey ? privateCheck : null);

	/** Why no GPU can be had. A system without one can still be created, so this alone stops nobody. */
	const gpuShortage = $derived.by((): 'noGpu' | 'gpuInUse' | null => {
		if (!capacity?.policy_ready) return null;
		const granted = capacity.profiles.filter((profile) => profile.domain_limit !== 0 && profile.project_limit !== 0);
		if (granted.some((profile) => profile.domain_available !== 0 && profile.project_available !== 0)) return null;
		return granted.length ? 'gpuInUse' : 'noGpu';
	});
	const domainBlocks = $derived.by((): ResidentBlock[] => {
		if (loading || failed) return [];
		const found: ResidentBlock[] = [];
		if (!canWrite) found.push('readOnly');
		if (preflight?.limit_reached) found.push('limit');
		if (management !== 'managed') return found;
		const servers = quota.instances;
		if (servers && servers.limit >= 0 && servers.in_use >= servers.limit) found.push('instanceQuota');
		const composable = size.options?.status === 'available' || Boolean(size.options?.gpu_profiles.length);
		if (size.ready && !size.loading && !size.error && size.options && !composable
			&& !gpuFlavors.some((entry) => flavorCreateBlock(entry) === null)) found.push(gpuShortage ?? 'noFlavor');
		return found;
	});
	const sshBlocks = $derived.by((): ResidentBlock[] => {
		if (loading || failed || management === 'external') return [];
		if (privateOnly) return privateAnswer?.refusal ? ['privateOnly'] : [];
		if (sshReach !== 'closed') return [];
		return management === 'linked' ? ['instanceSshClosed'] : ['sshClosed'];
	});
	const blocks = $derived(step === 'review' ? [...domainBlocks, ...sshBlocks]
		: step === 'network' || step === 'instance' ? sshBlocks : domainBlocks);
	const warnings = $derived.by((): ResidentWarning[] => {
		if (loading || failed || management === 'external') return [];
		const found: ResidentWarning[] = [];
		if (management === 'managed' && (step === 'method' || step === 'review')) {
			if (!capacity?.policy_ready) found.push('gpuUnknown');
			else if (step === 'method' && gpuShortage && !domainBlocks.includes(gpuShortage)) found.push(gpuShortage);
			if (!quotas?.native_compute) found.push('quotaUnknown');
		}
		if (step === 'network' || step === 'review' || step === 'instance' && linkChoice) {
			if (privateOnly) {
				if (privateAnswer && !privateAnswer.checked) found.push('privateUnknown');
			} else if (sshReach === 'limited') found.push('sshLimited');
			else if (sshReach === 'unknown') found.push('sshUnknown');
		}
		return found;
	});

	const missingName = (): ResidentMissing | null => !name.trim() ? 'name'
		: options.residents().some((resident) => resident.name === name.trim()) ? 'nameTaken' : null;

	function missingIn(target: ResidentStep): ResidentMissing | null {
		switch (target) {
			case 'method': return !projectId ? 'project' : loading || failed ? 'checking' : null;
			case 'image': return !image ? 'image' : isWindowsImageMetadata(image) ? 'windowsImage' : null;
			case 'flavor':
				if (refreshing || refreshError || !size.ready || size.saving || size.unknown) return 'checking';
				if (needsGpu && !flavor) return 'gpu';
				return flavor && isBookableFlavor(flavor) && flavorCreateBlock(flavor) === null ? null : 'flavor';
			case 'network': return privateOnly && !privateAnswer ? 'checking' : null;
			case 'server': return missingName() ?? (!external.ready ? 'server' : external.noReboot || external.rebootName === name.trim() ? null : 'rebootName');
			case 'disk':
				if (missingName()) return missingName();
				if (!Number.isInteger(disk) || disk < minDisk || disk > MAX_DISK_GB) return 'disk';
				if (quota.gigabytes != null && quota.gigabytes.limit >= 0 && disk > quota.gigabytes.limit - quota.gigabytes.in_use) return 'diskQuota';
				return protection.ready ? null : 'protection';
			case 'instance': return !linkChoice ? 'instance' : !SSH_USER_PATTERN.test(sshUser) ? 'sshUser' : null;
			case 'review':
				for (const earlier of steps) {
					const found = earlier === 'review' ? null : missingIn(earlier);
					if (found) return found;
				}
				return null;
		}
	}
	const missing = $derived(missingIn(step));
	const canNext = $derived(!saving && !rechecking && !loading && missing === null && blocks.length === 0);
	/** True once the person has entered something that closing the wizard would lose. */
	const dirty = $derived(submitted === null && !externalSetup.done && Boolean(step !== 'method' || powerMode === 'on_demand' || imageId || flavorId || name || instanceId
		|| networkId || vpnOnly || securityGroups.length || sshUserOverride !== null || external.dirty));

	function go(target: ResidentStep): void {
		if (saving || submitted) return;
		error = '';
		step = target;
		if ((target === 'network' || target === 'review') && !privateAnswer) void checkPrivate();
	}

	/** Optional checks: a failed read is reported as unknown and never taken as good news. */
	function readOptional<T>(path: string, signal: AbortSignal): Promise<T | null> {
		return api.get<T>(path, get(auth).token ?? undefined, projectId, { signal, refresh: true }).catch(() => null);
	}

	/** Reads everything that belongs to one project and one method. */
	async function load(): Promise<void> {
		scoped?.abort();
		const controller = new AbortController();
		scoped = controller;
		const signal = AbortSignal.any([controller.signal, lifetime.signal]);
		const { token } = get(auth);
		const target = projectId;
		loading = true;
		failed = false;
		error = '';
		if (!token || !target) {
			loading = false;
			return;
		}
		const fresh = { signal, refresh: true };
		if (management === 'external') {
			// Nothing of the project is used: the server is outside of OpenStack.
			preflight = await readOptional<ResidentPreflight>(`${RESIDENTS}/preflight`, signal);
			if (signal.aborted) return;
			canWrite = true;
			loading = false;
			return;
		}
		const linked = management === 'linked';
		try {
			const permissions = api.get<{ can_write: boolean }>(PERMISSIONS, token, target, fresh);
			const nets = api.get<NetworkInfo[]>('/api/v1/networks', token, target, { signal });
			const check = readOptional<ResidentPreflight>(`${RESIDENTS}/preflight`, signal);
			const own = linked
				? api.get<Instance[]>('/api/v1/instances', token, target, fresh).then((rows) => () => { instances = rows; })
				: Promise.all([
					api.get<FlavorOption[]>(FLAVORS, token, target, { signal }), api.get<ImageInfo[]>('/api/v1/images', token, target, { signal }),
					readOptional<Quotas>(QUOTAS, signal), readOptional<Capacity>(CAPACITY, signal),
				]).then((rows) => () => { [flavors, images, quotas, capacity] = rows; });
			const [rights, networkRows, checked, apply] = await Promise.all([permissions, nets, check, own]);
			if (signal.aborted) return;
			canWrite = rights.can_write;
			networks = networkRows;
			preflight = checked;
			apply();
			if (!linked) composer.configure(false, target, canWrite);
		} catch {
			if (!signal.aborted) failed = true;
		} finally {
			if (!signal.aborted) loading = false;
		}
	}

	/** Repeats only the checks, after someone changed a rule or a quota elsewhere. Input stays. */
	async function recheck(): Promise<void> {
		const target = projectId;
		if (!target || loading || rechecking || saving) return;
		rechecking = true;
		const linked = management === 'linked' && instanceId;
		try {
			const [check, limits, gpus, rights] = await Promise.all([
				readOptional<ResidentPreflight>(`${RESIDENTS}/preflight${linked ? `?instance_id=${encodeURIComponent(instanceId)}` : ''}`, lifetime.signal),
				readOptional<Quotas>(QUOTAS, lifetime.signal), readOptional<Capacity>(CAPACITY, lifetime.signal),
				readOptional<{ can_write: boolean }>(PERMISSIONS, lifetime.signal),
			]);
			if (lifetime.signal.aborted || target !== projectId) return;
			preflight = check;
			quotas = limits;
			capacity = gpus;
			if (rights) canWrite = rights.can_write;
			if (linked) instanceReach = { id: linked, reach: check?.instance_ssh ?? 'unknown' };
			await checkPrivate();
		} finally {
			rechecking = false;
		}
	}

	async function checkInstance(id: string): Promise<void> {
		if (!id) return;
		const check = await readOptional<ResidentPreflight>(`${RESIDENTS}/preflight?instance_id=${encodeURIComponent(id)}`, lifetime.signal);
		if (instanceId === id && !lifetime.signal.aborted) instanceReach = { id, reach: check?.instance_ssh ?? 'unknown' };
	}

	/** Asks the server whether it would refuse a private-only instance with the present network and groups. */
	async function checkPrivate(): Promise<void> {
		const key = privateKey;
		if (!key || !projectId) return;
		const params = new URLSearchParams(networkId ? { network_id: networkId } : {});
		for (const group of securityGroups) params.append('security_group', group);
		const answer = await readOptional<{ checked: boolean; refusal: string | null }>(`${RESIDENTS}/preflight/private-only?${params}`, lifetime.signal);
		if (key === privateKey && !lifetime.signal.aborted) privateCheck = { key, checked: answer?.checked ?? false, refusal: answer?.refusal ?? null };
	}

	function clearProjectInput(): void {
		imageId = null;
		flavorId = null;
		composed = null;
		networkId = '';
		securityGroups = [];
		instanceId = '';
		instances = [];
		instanceReach = null;
		privateCheck = null;
		refreshError = null;
		// The consent was given for the quota of one project.
		protectionChoice = null;
		protection = { ready: false };
		// The next project must never be judged by the limits of the previous one.
		capacity = null;
		quotas = null;
		preflight = null;
	}

	async function refreshFlavors(mode: 'manual' | 'periodic', whileSaving = false): Promise<FlavorOption[] | null> {
		const { token } = get(auth);
		if (loading || failed || !token || lifetime.signal.aborted || (saving && !whileSaving)) return null;
		if (mode === 'periodic' && refreshing) return null;
		const target = projectId;
		flavorRequest?.abort();
		const controller = new AbortController();
		flavorRequest = controller;
		const signal = AbortSignal.any([controller.signal, lifetime.signal]);
		refreshing = true;
		const savedId = composed?.id;
		try {
			const [next, saved] = await Promise.all([
				api.get<FlavorOption[]>(FLAVORS, token, target, { signal, refresh: true }),
				savedId ? flavorComposerApi.history({ token, projectId: target, targetProjectId: target, admin: false }, signal) : null,
			]);
			if (signal.aborted || target !== projectId) return null;
			flavors = next;
			if (saved && composed?.id === savedId) composed = saved.items.find((entry) => entry.id === savedId) ?? null;
			refreshError = null;
			return next;
		} catch {
			if (!signal.aborted) refreshError = tw('flavor.block.unchecked');
			return null;
		} finally {
			if (flavorRequest === controller) refreshing = false;
		}
	}

	/** The request body and the name shown while it runs, or null when the size is no longer available. */
	async function requestBody(): Promise<{ label: string; body: Record<string, unknown> } | null> {
		if (management === 'external') return { label: name.trim(), body: { name: name.trim(), ...external.body() } };
		if (management === 'linked') {
			return { label: linkChoice?.instance.name ?? '', body: { management, instance_id: instanceId, ssh_user: sshUser } };
		}
		const chosen = flavorId;
		const latest = await refreshFlavors('manual', true);
		const admitted = latest && (composed?.id === chosen ? composed : latest.find((entry) => entry.id === chosen));
		if (!admitted || !isBookableFlavor(admitted) || flavorCreateBlock(admitted) !== null) return null;
		const label = name.trim();
		return { label, body: {
			management, ...(powerMode === 'on_demand' ? { power_mode: powerMode } : {}), name: label, image_id: imageId, flavor_id: admitted.id, network_id: networkId || null,
			availability_zone: null, security_groups: [...securityGroups], boot_volume_size_gb: disk,
			...(privateOnly ? { vpn_only: true } : {}),
			...(protection.body ? { protection: protection.body } : {}),
		} };
	}

	async function submit(): Promise<void> {
		if (step !== 'review' || !canNext || submitted) return;
		const target = projectId;
		saving = true;
		error = '';
		try {
			const request = await requestBody();
			if (lifetime.signal.aborted) return;
			if (!request) {
				error = tw('flavor.block.unchecked');
				return;
			}
			const { token } = get(auth);
			if (!token) return;
			const fingerprint = JSON.stringify(request.body);
			// The same request keeps its id, so a retry after a lost answer cannot create a second instance.
			if (pendingRequest?.fingerprint !== fingerprint) pendingRequest = { fingerprint, id: crypto.randomUUID() };
			const residentId = pendingRequest.id;
			// Not tied to the wizard: once sent, closing it neither cancels nor hides the creation.
			await apiMut(tr('resident.add'), () => withLocalizedReservationErrors(() => api.post(
				management === 'external' ? EXTERNAL_SERVERS : RESIDENTS, { ...request.body, resident_id: residentId }, token, target, { idempotencyKey: residentId },
			)));
			if (management === 'external') noteExternalServer(residentId);
			gpuOperations.track({ id: residentId, kind: management === 'managed' ? 'create' : 'link', name: request.label, residentId });
			submitted = residentId;
			options.onaccepted?.();
		} catch (caught) {
			error = reservationErrorText(caught, tr('error.generic'));
		} finally {
			saving = false;
		}
	}

	// The wizard footer saves a composition itself. An ordinary size without a GPU never becomes a resident instance.
	const gpuComposer: FlavorComposerController = {
		...composer,
		canSave: () => !needsGpu && domainBlocks.length === 0 && composer.canSave(),
	};

	return {
		composer: gpuComposer,
		get step() { return step; },
		get steps() { return steps; },
		get index() { return index; },
		get management() { return management; },
		get powerMode() { return powerMode; },
		selectPowerMode(mode: typeof powerMode) {
			if (management === 'managed' && !saving) powerMode = mode;
		},
		external,
		get setupAvailable() { return options.setupAvailable?.() ?? false; },
		/** The command that prepares and adds an external server. */
		externalSetup,
		/** The command that prepares an instance before it is linked. */
		linkedSetup,
		get projectId() { return projectId; },
		get images() { return images; },
		get image() { return image; },
		get flavor() { return flavor; },
		get gpuFlavors() { return gpuFlavors; },
		get draftFlavor() { return size.mode === 'compose' ? size.options?.selection ?? null : flavor; },
		get needsGpu() { return needsGpu; },
		get networks() { return networks; },
		get network() { return networks.find((entry) => entry.id === networkId) ?? null; },
		get networkId() { return networkId; },
		set networkId(value: string) {
			networkId = value;
			void checkPrivate();
		},
		get vpnOnly() { return vpnOnly; },
		set vpnOnly(value: boolean) {
			vpnOnly = value;
			void checkPrivate();
		},
		get privateOnly() { return privateOnly; },
		/** The server's reason against a private-only instance with these choices. */
		get privateRefusal() { return privateAnswer?.refusal ?? null; },
		/** Null when the groups could not be read. */
		get groups() { return preflight?.security_groups ?? null; },
		get defaultAttached() { return preflight?.default_always_attached ?? false; },
		get limit() { return preflight?.limit ?? 0; },
		get securityGroups() { return securityGroups; },
		toggleGroup(group: string) {
			securityGroups = securityGroups.includes(group) ? securityGroups.filter((entry) => entry !== group) : [...securityGroups, group];
			void checkPrivate();
		},
		get sshReach() { return sshReach; },
		get name() { return name; },
		set name(value: string) { name = value; },
		get disk() { return disk; },
		set disk(value: number) { disk = value; },
		get minDisk() { return minDisk; },
		get diskValid() { return Number.isInteger(disk) && disk >= minDisk && disk <= MAX_DISK_GB; },
		get protectionOn() { return protectionOn; },
		set protectionOn(value: boolean) { protectionOn = value; },
		get protectionChoice() { return protectionChoice; },
		set protectionChoice(value: ProtectionChoice | null) { protectionChoice = value; },
		get protection() { return protection; },
		set protection(value: ProtectionCreation) { protection = value; },
		get quota() { return quota; },
		get linkChoices() { return linkChoices; },
		get linkChoice() { return linkChoice; },
		get instanceId() { return instanceId; },
		set instanceId(value: string) {
			instanceId = value;
			void checkInstance(value);
		},
		get sshUser() { return sshUser; },
		set sshUser(value: string) { sshUserOverride = value; },
		get loading() { return loading; },
		get failed() { return failed; },
		get rechecking() { return rechecking; },
		get refreshing() { return refreshing; },
		get refreshError() { return refreshError; },
		get saving() { return saving; },
		get error() { return error; },
		/** The resident id once the server accepted the request. */
		get submitted() { return submitted; },
		get blocks() { return blocks; },
		get warnings() { return warnings; },
		get missing() { return missing; },
		get canNext() { return canNext; },
		get dirty() { return dirty; },
		load,
		recheck,
		refreshFlavors,
		submit,
		selectProject(id: string) {
			if (id === projectId || saving) return;
			projectId = id;
			clearProjectInput();
			void load();
		},
		selectManagement(next: ResidentManagement) {
			if (next === management || saving) return;
			management = next;
			if (next !== 'managed') powerMode = 'resident';
			void load();
		},
		selectImage(id: string) {
			imageId = id;
			if (disk < minDisk) disk = minDisk;
			if (step === 'image' && missingIn('image') === null) go('flavor');
		},
		selectFlavor(id: string) {
			const found = gpuFlavors.find((entry) => entry.id === id);
			if (!found || flavorCreateBlock(found) !== null || refreshing || refreshError) return;
			composed = null;
			flavorId = id;
			composer.rememberSelection(id);
			if (step === 'flavor') go('network');
		},
		next() { if (canNext && step !== 'review') go(steps[index + 1]); },
		previous() { if (index > 0) go(steps[index - 1]); },
		/** Only backwards, like the VM wizard: later steps are reached by completing the earlier ones. */
		goTo(target: ResidentStep) {
			const position = steps.indexOf(target);
			if (position >= 0 && position < index) go(target);
		},
		reset() {
			powerMode = 'resident';
			if (saving) return;
			submitted = null;
			clearProjectInput();
			vpnOnly = false;
			name = '';
			disk = DEFAULT_DISK_GB;
			protectionOn = true;
			sshUserOverride = null;
			external.reset();
			externalSetup.reset();
			linkedSetup.reset();
			composer.setMode('compose');
			composer.edit({ vcpus: 2, ram_mb: 1024, gpu_profile_id: null, gpu_count: 0 });
			step = 'method';
			void load();
		},
		destroy() {
			externalSetup.destroy();
			linkedSetup.destroy();
			lifetime.abort();
			unsubscribe();
			composer.destroy();
		},
	};
}

export type ResidentDraft = ReturnType<typeof createResidentDraft>;
