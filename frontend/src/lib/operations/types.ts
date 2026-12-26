export const RESOURCE_TYPES = [
	'instance', 'volume', 'volumeSnapshot', 'volumeBackup', 'volumeTransfer', 'backupPolicy',
	'network', 'subnet', 'router', 'routerInterface', 'routerGateway', 'floatingIp', 'port', 'securityGroup', 'securityGroupRule',
	'loadBalancer', 'listener', 'pool', 'member', 'image', 'keyPair', 'flavor',
	'databaseInstance', 'databaseBackup', 'database', 'databaseUser',
	'k3sCluster', 'nodeGroup', 'clusterInterface', 'clusterObject', 'clusterApp', 'clusterTemplate', 'containerCluster',
	'fileStorage', 'accessRule', 'shareSnapshot', 'shareNetwork', 'securityService',
	'bucket', 'object', 'secret', 'secretContainer', 'secretOrder',
	'vpnGateway', 'vpnClient', 'vpnNetwork',
	'imageBuild', 'layerArtifact', 'environment', 'imageExport',
	'gpuResident', 'gpuVolume', 'gpuSoftware', 'gpuVpn',
	'project', 'host', 'orphans',
] as const;
export type ResourceType = typeof RESOURCE_TYPES[number];

export const ACTIONS = [
	'create', 'delete', 'update', 'resize', 'attach', 'detach', 'start', 'stop', 'reboot', 'shelve', 'unshelve',
	'migrate', 'evacuate', 'recover', 'confirm', 'revert', 'restore', 'transfer', 'accept', 'cancel', 'scale', 'rotate',
	'move', 'enable', 'disable', 'install', 'cleanup', 'check',
] as const;
export type OperationAction = typeof ACTIONS[number];

/**
 * `done`, `failed`: the provider said so. `accepted`: the service took the request but offers no state to read.
 * `attention`: still watched, waits for a person. `gone`: the resource is no longer there although nobody here deleted it.
 * `unknown`: this browser cannot find out what became of it; it no longer looks.
 */
export type OperationState = 'running' | 'attention' | 'done' | 'accepted' | 'failed' | 'gone' | 'unknown';
export const FINAL_STATES: readonly OperationState[] = ['done', 'accepted', 'failed', 'gone', 'unknown'];

/** Reasons that the interface words itself. Everything else comes from the provider and is shown as it is. */
export type ReasonCode = 'noHost' | 'stillThere' | 'unchanged' | 'deleteBlocked' | 'confirmResize' | 'slow' | 'lost' | 'waitsForPerson';

export interface Observation {
	state: OperationState;
	/** Provider status, for the sentence and never for a guess. */
	status?: string | null;
	reason?: ReasonCode | null;
	/** Text from the provider. */
	detail?: string | null;
	/** Only a percentage that the provider itself reports. */
	percent?: number | null;
}

/** Everything a reader needs to find a resource again, also after a reload. Never a secret. */
export interface Target {
	id: string;
	/** The resource that contains this one, such as the server of a VPN client. */
	parent?: string;
	admin: boolean;
	/** What the action asked for, to tell a change that happened from one that did not. */
	want?: Record<string, string | number>;
}

export interface OperationItem extends Observation {
	readonly target: Target;
	readonly name: string;
	/** False when the last question failed, so the shown state may be outdated. */
	readonly readable: boolean;
}

export interface ReadContext {
	action: OperationAction;
	target: Target;
	name: string;
	startedAt: number;
	now: number;
	/** Rejects with ApiError; a 404 is left to the reader. */
	get: <T>(path: string) => Promise<T>;
}
/** Returning null means that the provider answered something unusable: the state counts as unreadable. */
export type Reader = (context: ReadContext) => Promise<Observation | null>;
