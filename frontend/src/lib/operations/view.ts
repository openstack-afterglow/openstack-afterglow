import { getStatusLabel } from '$lib/config/statusColors';
import { t } from '$lib/i18n/ns/operations';
import { t as wizard } from '$lib/i18n/ns/vm-wizard';
import type { Operation } from '$lib/stores/operations.svelte';
import { reservationErrorCodeText } from '$lib/utils/gpuReservationErrors';
import { packageErrorText } from '$lib/utils/gpuPackages';
import type { OperationItem, OperationState, ResourceType } from './types';

export type CardTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger';
export interface OperationCardView {
	title: string;
	name: string;
	/** One sentence with the present state; this is what screen readers announce. */
	headline: string;
	message: string | null;
	hint: string | null;
	tone: CardTone;
	/** Something moves on its own right now. Never true when the state could not be read. */
	active: boolean;
	steps: { position: number; total: number } | null;
	percent: number | null;
	elapsed: string | null;
	href: string | null;
}

export function elapsedText(milliseconds: number): string {
	const seconds = Math.max(0, Math.floor(milliseconds / 1000));
	return t('elapsed', { minutes: Math.floor(seconds / 60), seconds: seconds % 60 });
}

const INSTANCE_STEPS: Record<string, () => string> = {
	manila_preparing: () => wizard('stages.fileStorage'),
	boot_volume_creating: () => wizard('stages.bootVolume'),
	userdata_generating: () => 'cloud-init',
	server_creating: () => wizard('stages.server'),
	attaching_volume: () => wizard('stages.attachVolume'),
	floating_ip_creating: () => wizard('stages.floatingIp'),
	completed: () => wizard('stages.completed'),
};

const enc = encodeURIComponent;
const PAGES: Partial<Record<ResourceType, string | ((item: OperationItem) => string)>> = {
	instance: ({ target }) => target.admin ? '/admin/instances' : target.id ? `/dashboard/compute/instances/${enc(target.id)}` : '/dashboard/compute/instances',
	volume: ({ target }) => `${target.admin ? '/admin' : '/dashboard'}/volumes/${enc(target.id)}`,
	volumeSnapshot: '/dashboard/volumes/snapshots', volumeBackup: '/dashboard/volumes/backups', volumeTransfer: '/dashboard/volumes', backupPolicy: '/dashboard/volumes/backups',
	network: ({ target }) => `${target.admin ? '/admin/networks' : '/dashboard/network/networks'}/${enc(target.id)}`,
	subnet: ({ target }) => target.admin ? `/admin/subnets/${enc(target.id)}` : `/dashboard/network/networks${target.parent ? `/${enc(target.parent)}` : ''}`,
	router: ({ target }) => target.admin ? '/admin/routers' : `/dashboard/network/routers/${enc(target.id)}`,
	routerInterface: ({ target }) => `/dashboard/network/routers/${enc(target.id)}`,
	routerGateway: ({ target }) => `/dashboard/network/routers/${enc(target.id)}`,
	floatingIp: ({ target }) => target.admin ? '/admin/floating-ips' : '/dashboard/network/floating-ips',
	port: ({ target }) => target.parent ? target.admin ? '/admin/instances' : `/dashboard/compute/instances/${enc(target.parent)}` : '/admin/ports',
	securityGroup: '/dashboard/network/security-groups', securityGroupRule: '/dashboard/network/security-groups',
	loadBalancer: ({ target }) => `/dashboard/network/loadbalancers/${enc(target.id)}`,
	listener: ({ target }) => `/dashboard/network/loadbalancers/${enc(target.parent ?? '')}`,
	pool: ({ target }) => `/dashboard/network/loadbalancers/${enc(target.parent ?? '')}`,
	member: ({ target }) => `/dashboard/network/loadbalancers/${enc(target.parent ?? '')}`,
	image: ({ target }) => target.admin ? '/admin/images' : '/dashboard/compute/images',
	keyPair: '/dashboard/compute/keypairs', flavor: '/admin/flavors',
	databaseInstance: ({ target }) => `/dashboard/database/instances/${enc(target.id)}`,
	databaseBackup: '/dashboard/database/backups',
	database: ({ target }) => `/dashboard/database/instances/${enc(target.parent ?? '')}`,
	databaseUser: ({ target }) => `/dashboard/database/instances/${enc(target.parent ?? target.id)}`,
	k3sCluster: ({ target }) => target.admin ? '/admin/drover' : `/dashboard/drover/${enc(target.id)}`,
	nodeGroup: ({ target }) => `/dashboard/drover/${enc(target.parent ?? '')}`,
	clusterInterface: ({ target }) => `/dashboard/drover/${enc(target.parent ?? '')}`,
	clusterObject: ({ target }) => `/dashboard/drover/${enc(target.parent ?? '')}`,
	clusterApp: ({ target }) => `/dashboard/drover/${enc(target.parent ?? '')}`,
	clusterTemplate: '/admin/drover/templates',
	containerCluster: ({ target }) => `/dashboard/containers/clusters/${enc(target.id)}`,
	fileStorage: ({ target }) => target.admin ? '/admin/file-storage' : `/dashboard/file-storage/${enc(target.id)}`,
	accessRule: ({ target }) => `/dashboard/file-storage/${enc(target.parent ?? '')}`,
	shareSnapshot: '/dashboard/file-storage/snapshots', shareNetwork: '/dashboard/file-storage/networks', securityService: '/dashboard/file-storage/security-services',
	bucket: ({ target }) => `/dashboard/object-storage/buckets/${enc(target.id)}`,
	object: ({ target }) => `/dashboard/object-storage/buckets/${enc(target.parent ?? '')}`,
	secret: '/dashboard/secrets', secretContainer: '/dashboard/secrets', secretOrder: '/dashboard/secrets',
	vpnGateway: '/dashboard/network/waygate', vpnClient: '/dashboard/network/waygate', vpnNetwork: '/dashboard/network/waygate',
	gpuResident: ({ target }) => `/dashboard/compute/gpu-reservations/resident/${enc(target.id)}`,
	gpuVolume: ({ target }) => `/dashboard/compute/gpu-reservations/resident/${enc(target.parent ?? '')}`,
	gpuSoftware: '/dashboard/compute/gpu-reservations?tab=manage', gpuVpn: '/dashboard/compute/gpu-reservations?tab=vpn',
	project: ({ target }) => target.admin ? '/admin/projects' : '/dashboard/project-settings',
	host: '/admin/hypervisors', orphans: '/admin/orphans',
};
/** Pages inside a resource: after its deletion they would only show "not found". */
const INSIDE = /\/[^/]+\/[^/]+\/[^/]+$/;

function hrefOf(operation: Operation): string | null {
	const item = operation.items[0];
	const page = PAGES[operation.type];
	if (!page) return null;
	const href = typeof page === 'string' ? page : page(item);
	const several = operation.items.length > 1;
	const removed = operation.action === 'delete' && !item.target.parent && item.state === 'done' || item.state === 'gone';
	if (typeof page === 'string' || !item.target.id || (!several && !removed)) return href;
	return INSIDE.test(href) || /\/(?:volumes|networks|subnets|file-storage|drover)\/[^/]+$/.test(href) ? href.replace(/\/[^/]+$/, '') : href;
}

function reasonOf(operation: Operation, item: OperationItem): string | null {
	if (item.reason) return t(`reason.${item.reason}`);
	if (!item.detail) return null;
	if (operation.type === 'gpuSoftware' || operation.reader === 'gpuSoftware') return packageErrorText(item.detail);
	if (operation.type.startsWith('gpu')) return reservationErrorCodeText(item.detail) ?? t('reason.none');
	// Provider texts can be long; the details page has them in full.
	return item.detail.length > 300 ? `${item.detail.slice(0, 300)}…` : item.detail;
}

const statusText = (operation: Operation, item: OperationItem): string | null =>
	item.status ? getStatusLabel(item.status, operation.type === 'instance' ? 'server' : operation.type === 'volume' ? 'volume' : 'resource') : null;

const TONES: Record<OperationState, CardTone> = {
	running: 'info', attention: 'warning', done: 'success', accepted: 'neutral', failed: 'danger', gone: 'neutral', unknown: 'warning',
};

export function operationCardView(operation: Operation, now: number): OperationCardView {
	const { items } = operation;
	const several = items.length > 1;
	const count = (...states: OperationState[]) => items.filter((item) => states.includes(item.state)).length;
	const finished = operation.finishedAt !== null;
	const shown = items.find((item) => item.state === 'failed') ?? items.find((item) => item.state === 'attention')
		?? items.find((item) => item.state === 'unknown') ?? items.find((item) => item.state === 'running') ?? items.find((item) => item.state === 'accepted') ?? items[0];
	const unreadable = !finished && items.some((item) => !item.readable && item.state !== 'done');
	const failed = count('failed');
	const reason = reasonOf(operation, shown);
	const stepIndex = operation.step ? operation.steps.indexOf(operation.step) : -1;
	const stepLabel = operation.step ? INSTANCE_STEPS[operation.step]?.() ?? null : null;
	const status = statusText(operation, shown);
	const single = (): string => {
		switch (shown.state) {
			case 'done': return t(operation.action === 'delete' ? 'state.deleted' : operation.action === 'create' ? 'state.created' : 'state.done');
			case 'accepted': return t('state.accepted');
			case 'failed': return t('state.failed');
			case 'gone': return t('state.gone');
			case 'unknown': return t('state.unknown');
			case 'attention': return t('state.attention');
			default: return stepLabel ?? (status ? t('state.runningStatus', { status }) : t('state.running'));
		}
	};
	const headline = unreadable ? t('state.unreadable') : several
		? failed ? t('state.someFailed', { done: count('done', 'accepted'), total: items.length, failed })
			: finished && !count('unknown', 'gone') ? t(operation.action === 'delete' ? 'state.allDeleted' : count('accepted') ? 'state.allAccepted' : 'state.allDone', { total: items.length })
				: t('state.some', { done: count('done', 'accepted'), total: items.length })
		: single();
	const state: OperationState = failed ? 'failed' : finished ? shown.state : shown.state;
	const message = unreadable ? t('state.unreadableHelp', { status: status ?? t('state.notRead') })
		: several && failed && reason ? `${shown.name}: ${reason}` : reason ?? (state === 'failed' ? t('reason.none') : null);
	return {
		title: t('title', { type: t(`type.${operation.type}`), action: t(`action.${operation.action}`) }),
		name: several ? t('nameMore', { name: items[0].name, count: items.length - 1 }) : items[0].name,
		headline, message, tone: unreadable ? 'warning' : TONES[state],
		hint: state === 'failed' && !unreadable ? t(shown.reason === 'noHost' ? 'hint.noHost' : shown.reason === 'deleteBlocked' || shown.reason === 'stillThere' ? 'hint.delete' : 'hint.details') : null,
		active: !unreadable && state === 'running',
		steps: stepIndex >= 0 ? { position: stepIndex + 1, total: operation.steps.length } : several ? { position: count('done', 'accepted', 'failed', 'gone', 'unknown'), total: items.length } : null,
		percent: !several && typeof shown.percent === 'number' && shown.state === 'running' ? shown.percent : null,
		elapsed: operation.instant ? null : elapsedText((operation.finishedAt ?? now) - operation.startedAt),
		href: hrefOf(operation),
	};
}
