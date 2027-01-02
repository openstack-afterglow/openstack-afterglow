import { intlLocale } from '$lib/i18n/runtime.svelte';

/** Real resources a tutorial can create: how a request creates or deletes one, and where the person finds it. */
export const RESOURCE_KINDS = [
	'instance', 'reservation', 'resident', 'volume', 'bucket', 'secret', 'volumeBackup', 'project', 'keypair',
	'floatingIp', 'securityGroup', 'network', 'volumeSnapshot', 'share', 'loadBalancer', 'router', 'cluster',
	'databaseInstance', 'databaseBackup', 'k3sCluster', 'mcpToken', 'apiCredential', 'userCredential',
] as const;
export type ResourceKind = (typeof RESOURCE_KINDS)[number];

interface KindRoutes {
	/** Paths whose POST creates one resource of this kind. */
	create: RegExp;
	/** Paths whose DELETE removes one; group 1 is the id. */
	remove: RegExp;
	/** Response or request field that identifies it, in order. */
	id: readonly string[];
	href: (id: string) => string;
}

const ID = '([^/?]+)';
const at = (path: string) => new RegExp(`^/api/v1/${path}$`);
const page = (path: string) => () => path;
const detail = (path: string) => (id: string) => `${path}/${encodeURIComponent(id)}`;

// The order decides for nested paths: `volumes/backups` is never read as a volume named "backups".
const ROUTES: Record<ResourceKind, KindRoutes> = {
	instance: { create: at('(?:admin/)?instances(?:/async)?'), remove: at(`instances/${ID}`), id: ['instance_id', 'id'], href: detail('/dashboard/compute/instances') },
	resident: { create: at('gpu-reservations/resident-instances'), remove: at(`gpu-reservations/resident-instances/${ID}`), id: ['resident_id', 'id'], href: detail('/dashboard/compute/gpu-reservations/resident') },
	reservation: { create: at('gpu-reservations(?:/resident)?'), remove: at(`gpu-reservations/${ID}/(?:cancel|finish)`), id: ['reservation_id', 'id'], href: page('/dashboard/compute/gpu-reservations') },
	volumeBackup: { create: at('volumes/backups'), remove: at(`volumes/backups/${ID}`), id: ['id'], href: page('/dashboard/volumes/backups') },
	volume: { create: at(`volumes(?:/${ID}/clone)?`), remove: at(`volumes/${ID}(?:/force-delete)?`), id: ['id'], href: detail('/dashboard/volumes') },
	volumeSnapshot: { create: at('volume-snapshots'), remove: at(`volume-snapshots/${ID}`), id: ['id'], href: page('/dashboard/volumes/snapshots') },
	bucket: { create: at('object-storage'), remove: at(`object-storage/${ID}`), id: ['name'], href: detail('/dashboard/object-storage/buckets') },
	secret: { create: at('secrets'), remove: at(`secrets/${ID}`), id: ['id'], href: page('/dashboard/secrets') },
	project: { create: at('projects'), remove: at(`projects/${ID}`), id: ['id'], href: page('/dashboard/iam/projects') },
	keypair: { create: at('keypairs'), remove: at(`keypairs/${ID}`), id: ['name'], href: page('/dashboard/compute/keypairs') },
	floatingIp: { create: at('networks/floating-ips'), remove: at(`networks/floating-ips/${ID}`), id: ['id'], href: page('/dashboard/network/floating-ips') },
	network: { create: at('networks'), remove: at(`networks/${ID}`), id: ['id'], href: detail('/dashboard/network/networks') },
	securityGroup: { create: at('security-groups'), remove: at(`security-groups/${ID}`), id: ['id'], href: page('/dashboard/network/security-groups') },
	share: { create: at('file-storage'), remove: at(`file-storage/${ID}`), id: ['id'], href: detail('/dashboard/file-storage') },
	loadBalancer: { create: at('loadbalancers'), remove: at(`loadbalancers/${ID}`), id: ['id'], href: detail('/dashboard/network/loadbalancers') },
	router: { create: at('routers'), remove: at(`routers/${ID}`), id: ['id'], href: detail('/dashboard/network/routers') },
	cluster: { create: at('clusters'), remove: at(`clusters/${ID}`), id: ['id', 'uuid'], href: detail('/dashboard/containers/clusters') },
	databaseBackup: { create: at(`database-instances/(?:${ID}/)?backups`), remove: at(`database-instances/backups/${ID}`), id: ['id'], href: page('/dashboard/database/backups') },
	databaseInstance: { create: at('database-instances(?:/restore)?'), remove: at(`database-instances/${ID}`), id: ['id'], href: detail('/dashboard/database/instances') },
	k3sCluster: { create: at('k3s/clusters(?:/async)?'), remove: at(`k3s/clusters/${ID}(?:/delete-async)?`), id: ['cluster_id', 'id'], href: detail('/dashboard/drover') },
	mcpToken: { create: at('auth/mcp-tokens'), remove: at(`auth/mcp-tokens/${ID}`), id: ['id'], href: page('/dashboard/account/mcp') },
	apiCredential: { create: at('profile/credentials/(?:applications|access-keys)'), remove: at(`profile/credentials/(?:applications|access-keys)/${ID}`), id: ['id', 'access'], href: page('/dashboard/account/api-access') },
	userCredential: { create: at('admin/user-credentials(?:/all)?'), remove: at(`admin/user-credentials/(?:[^/]+/)?${ID}`), id: ['id'], href: page('/admin/user-credentials') },
};

const ORDER = Object.keys(ROUTES) as ResourceKind[];
const bare = (path: string) => path.split('?')[0];

export function createdKind(method: string, path: string): ResourceKind | null {
	if (method !== 'POST') return null;
	return ORDER.find((kind) => ROUTES[kind].create.test(bare(path))) ?? null;
}

export function removedResource(method: string, path: string): { kind: ResourceKind; id: string } | null {
	if (method !== 'DELETE' && method !== 'POST') return null;
	for (const kind of ORDER) {
		const match = ROUTES[kind].remove.exec(bare(path));
		if (!match) continue;
		// These removals are POSTs; every other POST on the item changes it but keeps it.
		if (method === 'POST' && !/\/(?:cancel|finish|force-delete|delete-async)$/.test(bare(path))) continue;
		return { kind, id: decodeURIComponent(match[1]) };
	}
	return null;
}

const text = (value: unknown): string | null =>
	typeof value === 'string' && value ? value : typeof value === 'number' ? String(value) : null;

function field(source: unknown, names: readonly string[]): string | null {
	if (!source || typeof source !== 'object') return null;
	const row = source as Record<string, unknown>;
	for (const name of names) {
		const found = text(row[name]);
		if (found) return found;
	}
	return null;
}

export interface CreatedResource {
	kind: ResourceKind;
	id: string;
	name: string;
	href: string;
	status: string | null;
	deleted: boolean;
}

/** A booking has no name: its GPU and its time are what the person recognizes. */
function bookingName(source: unknown): string | null {
	const times = ['starts_at', 'ends_at'].map((key) => new Date(field(source, [key]) ?? NaN));
	if (times.some((time) => Number.isNaN(time.getTime()))) return null;
	const range = new Intl.DateTimeFormat(intlLocale(), { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }).formatRange(times[0], times[1]);
	const gpu = field(source, ['gpu_profile']);
	return gpu ? `${gpu} · ${range}` : range;
}

/** One resource from the answer of a create request; the request body fills what the answer leaves out. */
export function readCreated(kind: ResourceKind, answer: unknown, request: unknown): CreatedResource | null {
	const id = field(answer, ROUTES[kind].id) ?? field(request, ROUTES[kind].id);
	if (!id) return null;
	const names = ['name', 'instance_name', 'display_name', 'floating_ip_address'];
	return {
		kind, id, href: ROUTES[kind].href(id), deleted: false,
		name: field(answer, names) ?? field(request, names) ?? bookingName(answer) ?? bookingName(request) ?? id,
		status: field(answer, ['status', 'state', 'provisioning_status']),
	};
}

const IDENTITY = ['id', 'instance_id', 'reservation_id', 'resident_id', 'cluster_id', 'uuid', 'name'] as const;

/** States of known resources found in an answer the page asked for. */
export function readStates(answer: unknown, wanted: ReadonlySet<string>): Map<string, string> {
	const states = new Map<string, string>();
	const visit = (value: unknown, depth: number) => {
		if (!value || typeof value !== 'object' || depth > 4) return;
		if (Array.isArray(value)) { for (const item of value) visit(item, depth + 1); return; }
		const row = value as Record<string, unknown>;
		const state = field(row, ['status', 'state', 'provisioning_status']);
		if (state) for (const name of IDENTITY) {
			const id = text(row[name]);
			if (id && wanted.has(id)) { states.set(id, state); break; }
		}
		for (const item of Object.values(row)) visit(item, depth + 1);
	};
	visit(answer, 0);
	return states;
}
