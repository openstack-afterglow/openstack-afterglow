import type { MockupProfileId } from '$lib/mockup/contracts';
import type { ResourceKind } from './resources';
import type { TourId, TourStep } from './tours';

/** Why a tour is not offered with real resources. Texts: `choice.why.*`. */
export type PracticeOnlyReason = 'platform' | 'shared' | 'announce' | 'volume' | 'credential';

export interface TourPolicy {
	/** Who can run it with real resources; `null` with the reason when nobody should. */
	real: 'everyone' | 'manager' | 'admin' | null;
	why?: PracticeOnlyReason;
	/** Example session it runs in, or `null` when no example data exists. */
	practice: MockupProfileId | null;
	/** What the tour creates; absent for tours that only look. */
	kind?: ResourceKind;
}

const looks = (real: 'everyone' | 'admin', practice: MockupProfileId | null): TourPolicy => ({ real, practice });
const creates = (kind: ResourceKind, real: 'everyone' | 'manager' | 'admin' = 'everyone', practice: MockupProfileId | null = 'on'): TourPolicy => ({ real, practice, kind });
const practiceOnly = (why: PracticeOnlyReason): TourPolicy => ({ real: null, why, practice: 'admin' });

export const TOUR_POLICY: Readonly<Record<TourId, TourPolicy>> = {
	'vm-create': creates('instance'),
	'instance-detail-delete': creates('instance'),
	'gpu-reservation': creates('reservation'),
	'gpu-resident-create': creates('resident', 'manager', 'admin'),
	// Its form makes a new volume or moves an existing one, so no single create warning is true: example data only.
	'gpu-volume': { real: null, why: 'volume', practice: 'on' },
	volume: creates('volume'),
	'volume-clone': creates('volume'),
	buckets: creates('bucket'),
	secrets: creates('secret'),
	'volume-backups': creates('volumeBackup'),
	'iam-projects': creates('project'),
	keypairs: creates('keypair'),
	'floating-ips': creates('floatingIp'),
	'security-groups': creates('securityGroup'),
	networks: creates('network'),
	'volume-snapshots': creates('volumeSnapshot'),
	'file-storage': creates('share'),
	'load-balancers': creates('loadBalancer'),
	routers: creates('router'),
	'containers-clusters': creates('cluster'),
	'database-instances': creates('databaseInstance'),
	'database-backups': creates('databaseBackup'),
	drover: creates('k3sCluster'),
	waygate: looks('everyone', 'on'),
	'instance-traffic': looks('everyone', 'on'),
	images: looks('everyone', 'on'),
	'account-mcp': creates('mcpToken'),
	'account-api-access': creates('apiCredential'),
	'admin-images': looks('admin', 'admin'),
	'admin-compute': looks('admin', 'admin'),
	'admin-storage': looks('admin', 'admin'),
	'admin-library': looks('admin', 'admin'),
	'admin-waygate': looks('admin', null),
	'admin-network': looks('admin', 'admin'),
	'admin-key-manager': looks('admin', 'admin'),
	'admin-monitoring': looks('admin', 'admin'),
	'admin-system': looks('admin', 'admin'),
	'admin-identity': looks('admin', 'admin'),
	'admin-system-admins': looks('admin', null),
	'admin-settings': looks('admin', null),
	'admin-user-credentials': creates('userCredential', 'admin', null),
	'admin-projects': practiceOnly('platform'),
	'admin-flavors': practiceOnly('platform'),
	'admin-users': practiceOnly('platform'),
	'admin-groups': practiceOnly('platform'),
	'admin-roles': practiceOnly('platform'),
	'admin-domains': practiceOnly('platform'),
	'admin-networks': practiceOnly('shared'),
	'admin-routers': practiceOnly('shared'),
	'admin-floating-ips': practiceOnly('shared'),
	'admin-ports': practiceOnly('shared'),
	'admin-object-storage': practiceOnly('shared'),
	'admin-announcements': practiceOnly('announce'),
	'admin-application-credentials': practiceOnly('credential'),
};

/** What the person's click in a step does to a real resource. */
export type StepEffect = 'create' | 'stop' | 'delete';

const anchor = (name: string) => `[data-tour="${name}"]`;
const CREATE = new Set([
	'wizard-next', 'gpu-booking-submit', 'volume-create-submit', 'volume-clone-submit', 'object-storage-create-submit', 'secrets-create-submit',
	'volume-backups-create-submit', 'project-create-submit', 'keypairs-create-submit', 'floating-ips-allocate-submit',
	'security-groups-create-submit', 'networks-create-submit', 'volume-snapshots-create-submit', 'file-storage-create-submit',
	'load-balancers-create-submit', 'routers-create-submit', 'containers-clusters-create-submit',
	'database-instances-create-submit', 'database-backups-create-submit', 'drover-create-submit', 'mcp-token-submit',
	'api-access-submit', 'admin-user-credentials-submit',
].map(anchor));
const DELETE = new Set([
	'instance-detail-delete', 'object-storage-delete', 'secrets-delete', 'volume-backups-delete', 'iam-projects-delete',
	'project-delete-confirm', 'keypairs-delete', 'floating-ips-release', 'security-groups-delete', 'networks-delete',
	'volume-snapshots-delete', 'file-storage-delete', 'load-balancers-delete', 'routers-delete', 'containers-clusters-delete',
	'database-instances-delete', 'database-backups-delete', 'mcp-token-revoke', 'api-access-delete',
	'admin-user-credentials-delete', 'admin-user-credentials-delete-confirm',
].map(anchor));
const STOP = anchor('instance-detail-stop');
const CONFIRM = anchor('confirm-accept');

export function advanceSelector(step: TourStep): string | null {
	return step.advanceOn === 'click' ? step.advanceElement ?? step.element : null;
}

/** A shared confirmation dialog takes the effect of the step that opened it. */
export function stepEffect(steps: readonly TourStep[], index: number): StepEffect | null {
	const selector = steps[index] ? advanceSelector(steps[index]) : null;
	if (!selector) return null;
	if (CREATE.has(selector)) return 'create';
	if (DELETE.has(selector)) return 'delete';
	if (selector === STOP) return 'stop';
	if (selector === CONFIRM && index > 0) return stepEffect(steps, index - 1);
	return null;
}

/** The second click of a stop or delete: valid only right after the first one. */
export function isConfirmStep(steps: readonly TourStep[], index: number): boolean {
	const effect = stepEffect(steps, index);
	if (index === 0 || !effect || effect === 'create' || stepEffect(steps, index - 1) !== effect) return false;
	return advanceSelector(steps[index]) !== advanceSelector(steps[index - 1]);
}

export function createStepIndex(steps: readonly TourStep[]): number {
	return steps.findIndex((_, index) => stepEffect(steps, index) === 'create');
}

/**
 * What a step after the create click needs: a resource of this run that still exists (`live`), one that existed
 * (`any`: the closing look at the list after a delete), or nothing. Steps with their own `skipIf` decide themselves.
 */
export function stepNeeds(steps: readonly TourStep[], index: number): 'live' | 'any' | null {
	const created = createStepIndex(steps);
	if (created < 0 || index <= created) return null;
	if (steps[index].skipIf && !stepEffect(steps, index) && index > created + 1) return null;
	const removes = steps.some((_, position) => stepEffect(steps, position) === 'delete');
	return removes && index === steps.length - 1 ? 'any' : 'live';
}
