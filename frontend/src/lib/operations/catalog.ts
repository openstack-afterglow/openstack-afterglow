import type { MutationEvent } from './events';
import type { ReaderName } from './readers';
import type { OperationAction, ResourceType, Target } from './types';

/**
 * Every change that the interface can request, and what its card may claim:
 * - a reader name: the provider goes on working; the reader asks until it says that it finished;
 * - `done`: the change is complete when the request returns;
 * - `accepted`: the service took the request but has no state to read, and the card says exactly that.
 * `catalog.test.ts` compares the table with all requests in the source, so a new one cannot be forgotten.
 */
export type Outcome = ReaderName | 'done' | 'accepted';

interface Call { params: Record<string, string>; query: URLSearchParams; body: Record<string, unknown>; response: Record<string, unknown>; admin: boolean }
type Found = string | undefined;
interface Rule {
	method: string;
	path: string;
	pattern: RegExp;
	type: ResourceType;
	action: OperationAction | ((call: Call) => OperationAction | null);
	outcome: Outcome | ((call: Call) => Outcome);
	id?: (call: Call) => Found;
	name?: (call: Call) => Found;
	want?: (call: Call) => Target['want'];
	/** One request for many resources. */
	many?: (call: Call) => { id: string; name?: string }[];
}
type Extra = Pick<Rule, 'id' | 'name' | 'want' | 'many'>;

/** `~` stands for the optional administrator prefix, `{name}` for one segment and `*` for the rest. */
const rule = (method: string, path: string, type: ResourceType, action: Rule['action'], outcome: Rule['outcome'] = 'done', extra: Extra = {}): Rule => ({
	method, path, type, action, outcome, ...extra,
	pattern: new RegExp(`^/api/v1${path.replace('~', '(?:/admin)?').replace('*', '(?<rest>.+)').replace(/\{(\w+)\}/g, '(?<$1>[^/]+)')}$`),
});

const str = (value: unknown): Found => typeof value === 'string' && value ? value : typeof value === 'number' ? String(value) : undefined;
const from = (...keys: string[]) => (call: Call): Found => keys.map((key) => str(call.body[key])).find(Boolean);
const answer = (...keys: string[]) => (call: Call): Found => keys.map((key) => str(call.response[key])).find(Boolean);
const param = (key: string) => (call: Call): Found => call.params[key];
const list = (value: unknown): Record<string, unknown>[] =>
	Array.isArray(value) ? value.filter((item): item is Record<string, unknown> => !!item && typeof item === 'object') : [];
const results = (call: Call) => list(call.response.results)
	.filter((row) => row.ok !== false && row.success !== false && !row.error && row.status !== 'failed')
	.map((row) => ({ id: str(row.id) ?? str(row.volume_id) ?? '', name: str(row.name) }))
	.filter((row) => row.id);
const packages = (call: Call) => list(call.response.items).flatMap((row) => {
	const id = str((row.operation as Record<string, unknown> | null)?.id);
	return id ? [{ id, name: str(row.name) ?? str(row.resident_id) }] : [];
});
const objects = (call: Call) => [call.body.names, call.body.object_names, call.body.objects, call.body.keys].filter(Array.isArray).flat()
	.flatMap((value) => str(value) ? [{ id: str(value)!, name: str(value) }] : []);
const server = { want: (call: Call) => ({ server: call.params.parent }) };
const extended = { want: (call: Call) => ({ size: Number(call.body.new_size) || 0 }) };
const host = { want: (call: Call) => str(call.body.host) ? { host: str(call.body.host)! } : undefined };
const address = { name: answer('floating_ip_address') };

const LB = '/loadbalancers/{parent}';
const K3S = '/k3s/clusters/{parent}';
const OBJECTS = `${K3S}/namespaces/{namespace}`;
const RESIDENT = '/gpu-reservations/resident-instances/{parent}';
const HUB = '/palimpsest/hub';

export const RULES: readonly Rule[] = [
	// Compute
	rule('POST', '~/instances/bulk-action', 'instance', ({ body }) => ['start', 'stop', 'reboot', 'delete'].includes(String(body.action)) ? body.action as OperationAction : null, 'instance', { many: results }),
	rule('DELETE', '~/instances/{id}', 'instance', 'delete', 'instance'),
	...(['start', 'stop', 'reboot', 'shelve', 'unshelve', 'recover'] as const).map((action) => rule('POST', `~/instances/{id}/${action}`, 'instance', action, 'instance')),
	rule('POST', '~/instances/{id}/resize', 'instance', 'resize', 'instanceResize', { want: ({ body }) => ({ flavor: str(body.flavor_id) ?? '' }) }),
	rule('POST', '~/instances/{id}/confirm-resize', 'instance', 'confirm', 'instance'),
	rule('POST', '~/instances/{id}/revert-resize', 'instance', 'revert', 'instance'),
	rule('POST', '~/instances/{id}/(?:live|cold)-migrate', 'instance', 'migrate', 'instanceMigration', host),
	rule('POST', '~/instances/{id}/evacuate', 'instance', 'evacuate', 'instanceMigration', host),
	rule('POST', '~/instances/{id}/live-migrate/abort', 'instance', 'cancel', 'accepted'),
	rule('POST', '~/instances/{id}/live-migrate/force-complete', 'instance', 'migrate', 'instanceMigration'),
	rule('POST', '/instances', 'instance', 'create', 'instance'),
	rule('PUT', '~/instances/{id}/name', 'instance', 'update'),
	rule('POST', '~/instances/{parent}/volumes', 'volume', 'attach', 'volume', { id: from('volume_id'), ...server }),
	rule('DELETE', '~/instances/{parent}/volumes/{id}', 'volume', 'detach', 'volume', server),
	rule('PATCH', '~/instances/{parent}/volumes/{id}', 'volume', 'update'),
	rule('POST', '~/instances/{parent}/volumes/{id}/extend', 'volume', 'resize', 'volume', extended),
	rule('POST', '~/instances/{parent}/interfaces', 'port', 'attach', 'done', { id: answer('port_id') }),
	rule('DELETE', '~/instances/{parent}/interfaces/{id}', 'port', 'detach', 'accepted'),
	rule('POST', '~/instances/{parent}/ports/{id}/security-groups', 'port', 'update'),
	rule('POST', '~/instances/{parent}/floating-ip', 'floatingIp', 'attach', 'done', address),
	rule('DELETE', '~/instances/{parent}/floating-ip', 'floatingIp', 'detach'),
	rule('DELETE', '~/instances/{parent}/floating-ips/{id}', 'floatingIp', 'detach'),
	rule('POST', '~/instances/{parent}/storage-attachments', 'fileStorage', 'attach', 'done', { id: from('file_storage_id') }),
	rule('DELETE', '~/instances/{parent}/storage-attachments/{id}', 'fileStorage', 'detach'),
	rule('POST', '/instances/{parent}/credentials/rotate-cephx', 'fileStorage', 'rotate', 'accepted'),
	rule('POST', '/keypairs', 'keyPair', 'create', 'done', { id: from('name') }),
	rule('DELETE', '/keypairs/{id}', 'keyPair', 'delete'),
	rule('DELETE', '~/images/{id}', 'image', 'delete'),
	rule('PATCH', '~/images/{id}(?:/properties)?', 'image', 'update'),
	rule('POST', '~/images/{id}/deactivate', 'image', 'disable'),
	rule('POST', '~/images/{id}/reactivate', 'image', 'enable'),
	rule('PUT', '~/images/{id}/verification', 'image', 'update'),
	rule('POST', '~/images/{id}/members', 'image', 'update'),
	rule('DELETE', '~/images/{id}/members/{member}', 'image', 'update'),
	rule('POST', '/admin/flavors', 'flavor', 'create'),
	rule('DELETE', '/admin/flavors/{id}', 'flavor', 'delete'),
	rule('POST', '(?:/flavors/|/admin/instances/flavor-)compositions', 'flavor', 'create'),
	rule('POST', '/admin/hypervisors/{id}/remove', 'host', 'delete'),
	rule('POST', '/admin/hypervisors/{id}/relocate', 'host', 'migrate', 'accepted'),
	rule('PUT', '/admin/hypervisors/{id}/service', 'host', ({ body }) => body.status === 'disabled' ? 'disable' : 'enable'),
	rule('PUT', '/admin/hypervisors/{id}/provider', 'host', 'update'),
	rule('POST', '/admin/orphans/cleanup', 'orphans', 'cleanup'),

	// Block storage
	rule('POST', '/volumes', 'volume', 'create', 'volume'),
	rule('POST', '/volumes/{source}/clone', 'volume', 'create', 'volume'),
	rule('PATCH', '~/volumes/{id}', 'volume', 'update'),
	rule('DELETE', '~/volumes/{id}', 'volume', 'delete', 'volume'),
	rule('POST', '~/volumes/{id}/(?:force|recover)-delete', 'volume', 'delete', 'volume'),
	rule('POST', '/admin/volumes/{id}/recover-delete', 'volume', 'delete', 'volume'),
	rule('POST', '/admin/volumes/bulk-delete', 'volume', 'delete', 'volume', { many: results }),
	rule('POST', '~/volumes/{id}/extend', 'volume', 'resize', 'volume', extended),
	rule('POST', '/admin/volumes/{id}/reset-status', 'volume', 'recover'),
	rule('POST', '~/volumes/{parent}/transfer', 'volumeTransfer', 'create'),
	rule('POST', '~/volumes/transfer/{id}/accept', 'volumeTransfer', 'accept'),
	rule('DELETE', '~/volumes/transfer/{id}', 'volumeTransfer', 'cancel'),
	rule('POST', '/volume-snapshots', 'volumeSnapshot', 'create', 'volumeSnapshot'),
	rule('DELETE', '/volume-snapshots/{id}', 'volumeSnapshot', 'delete', 'volumeSnapshot'),
	rule('POST', '/volumes/backups', 'volumeBackup', 'create', 'volumeBackup'),
	rule('DELETE', '/volumes/backups/{id}', 'volumeBackup', 'delete', 'volumeBackup'),
	rule('POST', '/volumes/backups/{backup}/restore', 'volume', 'restore', 'volume', { id: answer('volume_id'), name: answer('volume_name') }),
	rule('POST', '/(?:volumes/backups/auto-backup|volume-snapshots/auto-snapshot)/{id}', 'backupPolicy', 'enable'),
	rule('DELETE', '/(?:volumes/backups/auto-backup|volume-snapshots/auto-snapshot)/{id}', 'backupPolicy', 'disable'),

	// Network
	rule('POST', '~/networks', 'network', 'create'),
	rule('POST', '/networks/ensure-default', 'network', 'create'),
	rule('PUT', '/networks/default', 'network', 'update', 'done', { id: from('network_id') }),
	rule('POST', '(?:/networks|/admin)/floating-ips', 'floatingIp', 'create', 'done', address),
	rule('DELETE', '(?:/networks|/admin)/floating-ips/{id}', 'floatingIp', 'delete'),
	rule('POST', '/networks/floating-ips/{id}/associate', 'floatingIp', 'attach', 'done', address),
	rule('POST', '/networks/floating-ips/{id}/disassociate', 'floatingIp', 'detach', 'done', address),
	rule('POST', '/networks/{parent}/subnets', 'subnet', 'create'),
	rule('PUT', '/networks/subnets/{id}', 'subnet', 'update'),
	rule('PATCH', '/admin/subnets/{id}', 'subnet', 'update'),
	rule('DELETE', '/networks/subnets/{id}', 'subnet', 'delete'),
	rule('PUT', '/admin/networks/{id}', 'network', 'update'),
	rule('DELETE', '~/networks/{id}', 'network', 'delete'),
	rule('POST', '~/routers', 'router', 'create'),
	rule('PUT', '/admin/routers/{id}', 'router', 'update'),
	rule('DELETE', '~/routers/{id}', 'router', 'delete'),
	rule('POST', '/routers/{id}/interfaces', 'routerInterface', 'attach'),
	rule('DELETE', '/routers/{id}/interfaces/{subnet}', 'routerInterface', 'detach'),
	rule('POST', '/routers/{id}/gateway', 'routerGateway', 'attach'),
	rule('DELETE', '/routers/{id}/gateway', 'routerGateway', 'detach'),
	rule('POST', '/admin/ports', 'port', 'create'),
	rule('PUT', '/admin/ports/{id}', 'port', 'update'),
	rule('DELETE', '/admin/ports/{id}', 'port', 'delete'),
	rule('POST', '/security-groups', 'securityGroup', 'create'),
	rule('DELETE', '/security-groups/{id}', 'securityGroup', 'delete'),
	rule('POST', '/security-groups/{parent}/rules', 'securityGroupRule', 'create'),
	rule('DELETE', '/security-groups/{parent}/rules/{id}', 'securityGroupRule', 'delete'),
	rule('POST', '/loadbalancers', 'loadBalancer', 'create', 'loadBalancer'),
	rule('DELETE', '/loadbalancers/{id}', 'loadBalancer', 'delete', 'loadBalancer'),
	rule('POST', `${LB}/listeners`, 'listener', 'create', 'loadBalancer'),
	rule('DELETE', `${LB}/listeners/{id}`, 'listener', 'delete', 'loadBalancer'),
	rule('POST', `${LB}/pools`, 'pool', 'create', 'loadBalancer'),
	rule('DELETE', `${LB}/pools/{id}`, 'pool', 'delete', 'loadBalancer'),
	rule('POST', `${LB}/pools/{pool}/members`, 'member', 'create', 'loadBalancer', { name: from('name', 'address') }),
	rule('DELETE', `${LB}/pools/{pool}/members/{id}`, 'member', 'delete', 'loadBalancer'),
	rule('POST', `${LB}/pools/{id}/health-monitor`, 'pool', 'update', 'loadBalancer', { id: param('id') }),
	rule('DELETE', `${LB}/pools/{id}/health-monitor/{monitor}`, 'pool', 'update', 'loadBalancer'),

	// Databases
	rule('POST', '/database-instances', 'databaseInstance', 'create', 'databaseInstance'),
	rule('POST', '/database-instances/restore', 'databaseInstance', 'restore', 'databaseInstance'),
	rule('DELETE', '/database-instances/backups/{id}', 'databaseBackup', 'delete', 'databaseBackup'),
	rule('DELETE', '/database-instances/{id}', 'databaseInstance', 'delete', 'databaseInstance'),
	rule('POST', '/database-instances/{id}/restart', 'databaseInstance', 'reboot', 'databaseInstance'),
	rule('POST', '/database-instances/{id}/root', 'databaseUser', 'enable', 'done', { name: () => 'root' }),
	rule('POST', '/database-instances/{parent}/backups', 'databaseBackup', 'create', 'databaseBackup'),
	rule('PUT', '/database-instances/{id}/auto-backup', 'backupPolicy', 'enable'),
	rule('DELETE', '/database-instances/{id}/auto-backup', 'backupPolicy', 'disable'),
	rule('POST', '/database-instances/{parent}/floating-ip', 'floatingIp', 'attach', 'done', address),
	rule('DELETE', '/database-instances/{parent}/floating-ip', 'floatingIp', 'detach'),
	rule('POST', '/database-instances/{parent}/databases', 'database', 'create', 'accepted', { id: from('name') }),
	rule('DELETE', '/database-instances/{parent}/databases/{id}', 'database', 'delete', 'accepted'),
	rule('POST', '/database-instances/{parent}/users', 'databaseUser', 'create', 'accepted', { id: from('name') }),
	rule('DELETE', '/database-instances/{parent}/users/{id}', 'databaseUser', 'delete', 'accepted'),

	// Clusters. Creation and deletion of k3s clusters have their own event stream (k3sOperations).
	rule('PATCH', '/(?:admin/k3s-|k3s/)clusters/{id}/scale', 'k3sCluster', 'scale', 'k3sScale', { want: ({ body }) => ({ count: Number(body.agent_count) || 0 }) }),
	rule('POST', '/k3s/clusters/{id}/stampede/enable', 'k3sCluster', 'enable'),
	rule('POST', '/k3s/clusters/{id}/stampede/disable', 'k3sCluster', 'disable'),
	rule('POST', '/k3s/clusters/{id}/authorization', 'k3sCluster', 'rotate', 'accepted', { id: param('id') }),
	rule('POST', `${K3S}/nodegroups`, 'nodeGroup', 'create', 'nodeGroup'),
	rule('PATCH', `${K3S}/nodegroups/{id}`, 'nodeGroup', 'update', 'nodeGroup'),
	rule('DELETE', `${K3S}/nodegroups/{id}`, 'nodeGroup', 'delete', 'nodeGroup'),
	rule('POST', `${K3S}/nodes/{vm}/interfaces`, 'clusterInterface', 'attach', 'done', { id: answer('port_id') }),
	rule('DELETE', `${K3S}/nodes/{vm}/interfaces/{id}`, 'clusterInterface', 'detach', 'accepted'),
	rule('POST', `${OBJECTS}/(?:configmaps|secrets)`, 'clusterObject', 'create', 'done', { id: from('name') }),
	rule('PUT', `${OBJECTS}/(?:configmaps|secrets)/{id}`, 'clusterObject', 'update'),
	rule('DELETE', `${OBJECTS}/(?:configmaps|secrets|services)/{id}`, 'clusterObject', 'delete'),
	rule('DELETE', `${OBJECTS}/pods/{id}`, 'clusterObject', 'delete', 'accepted'),
	rule('POST', `${OBJECTS}/deployments/{id}/restart`, 'clusterObject', 'reboot', 'accepted'),
	rule('PATCH', `${OBJECTS}/deployments/{id}/scale`, 'clusterObject', 'scale', 'accepted'),
	rule('POST', `${K3S}/applications/{id}(?:/retry)?`, 'clusterApp', 'install', 'clusterApp', { name: param('id') }),
	rule('DELETE', `${K3S}/applications/{id}`, 'clusterApp', 'delete', 'clusterApp', { name: param('id') }),
	rule('POST', '/k3s/cluster-templates', 'clusterTemplate', 'create'),
	rule('PATCH', '/k3s/cluster-templates/{id}', 'clusterTemplate', 'update'),
	rule('DELETE', '/k3s/cluster-templates/{id}', 'clusterTemplate', 'delete'),
	rule('POST', '/clusters', 'containerCluster', 'create', 'containerCluster'),
	rule('DELETE', '/clusters/{id}', 'containerCluster', 'delete', 'containerCluster'),

	// File storage
	rule('POST', '/file-storage', 'fileStorage', 'create', 'fileStorage'),
	rule('POST', '/admin/file-storage/build', 'fileStorage', 'create', 'fileStorage', { id: answer('file_storage_id'), name: ({ query }) => query.get('library_id') ?? undefined }),
	rule('DELETE', '/file-storage/{id}', 'fileStorage', 'delete', 'fileStorage'),
	rule('POST', '/admin/file-storage/{id}/force-delete', 'fileStorage', 'delete', 'fileStorage'),
	rule('POST', '/file-storage/{parent}/access-rules', 'accessRule', 'create', 'accessRule', { name: from('access_to') }),
	rule('DELETE', '/file-storage/{parent}/access-rules/{id}', 'accessRule', 'delete', 'accessRule'),
	rule('POST', '/share-snapshots', 'shareSnapshot', 'create', 'shareSnapshot'),
	rule('DELETE', '/share-snapshots/{id}', 'shareSnapshot', 'delete', 'shareSnapshot'),
	rule('POST', '/share-snapshots/{id}/revert', 'shareSnapshot', 'restore', 'shareSnapshot', { id: param('id') }),
	rule('POST', '/share-networks', 'shareNetwork', 'create'),
	rule('DELETE', '/share-networks/{id}', 'shareNetwork', 'delete'),
	rule('POST', '/security-services', 'securityService', 'create'),
	rule('DELETE', '/security-services/{id}', 'securityService', 'delete'),
	rule('POST', '/security-services/{id}/attach', 'securityService', 'attach'),
	rule('DELETE', '/security-services/{id}/detach', 'securityService', 'detach'),

	// Object storage. Uploads have their own queue with progress and cancel.
	rule('POST', '/object-storage', 'bucket', 'create', 'done', { id: from('name') }),
	rule('DELETE', '/object-storage/trash/containers/{id}', 'bucket', 'delete'),
	rule('POST', '/object-storage/trash/containers/{id}/restore', 'bucket', 'restore'),
	rule('DELETE', '/object-storage/{id}', 'bucket', 'delete'),
	rule('POST', '/object-storage/{parent}/objects/directory', 'object', 'create', 'done', { id: from('path', 'name') }),
	rule('POST', '/object-storage/{parent}/objects/(?:move|rename)', 'object', 'move', 'done', { id: from('source', 'source_name', 'object_name', 'old_name', 'name') }),
	rule('POST', '/object-storage/{parent}/objects/copy', 'object', 'create', 'done', { id: from('destination', 'dst_name', 'name') }),
	rule('POST', '/object-storage/{parent}/objects/bulk-delete', 'object', 'delete', 'done', { many: objects }),
	rule('PUT', '/object-storage/{parent}/objects/*', 'object', 'create', 'done', { id: param('rest') }),
	rule('DELETE', '/object-storage/{parent}/objects/*', 'object', 'delete', 'done', { id: param('rest') }),
	rule('POST', '/object-storage/{parent}/trash/restore', 'object', 'restore', 'done', { id: from('trash_key', 'key', 'name') }),
	rule('DELETE', '/object-storage/{parent}/trash/*', 'object', 'delete', 'done', { id: param('rest') }),

	// Key manager
	rule('POST', '/secrets', 'secret', 'create'),
	rule('DELETE', '/secrets/{id}', 'secret', 'delete'),
	rule('PUT', '/secrets/{id}/acl', 'secret', 'update'),
	rule('DELETE', '/secrets/{id}/acl', 'secret', 'update'),
	rule('POST', '/secret-containers', 'secretContainer', 'create'),
	rule('PUT', '/secret-containers/{id}/acl', 'secretContainer', 'update'),
	rule('DELETE', '/secret-containers/{id}', 'secretContainer', 'delete'),
	rule('POST', '/secret-orders', 'secretOrder', 'create', 'secretOrder'),
	rule('DELETE', '/secret-orders/{id}', 'secretOrder', 'delete'),

	// VPN (Waygate)
	rule('POST', '/waygate/servers', 'vpnGateway', 'create', 'vpnGateway'),
	rule('PATCH', '/waygate/servers/{id}', 'vpnGateway', 'update'),
	rule('DELETE', '/waygate/servers/{id}', 'vpnGateway', 'delete', 'vpnGateway'),
	rule('POST', '/waygate/servers/{id}/import', 'vpnGateway', 'restore'),
	rule('POST', '/waygate/servers/{parent}/clients', 'vpnClient', 'create'),
	rule('PATCH', '/waygate/servers/{parent}/clients/{id}', 'vpnClient', 'update'),
	rule('DELETE', '/waygate/servers/{parent}/clients/{id}', 'vpnClient', 'delete'),
	rule('POST', '/waygate/servers/{parent}/networks', 'vpnNetwork', 'attach', 'vpnNetwork'),
	rule('PATCH', '/waygate/servers/{parent}/networks/{id}', 'vpnNetwork', 'update'),
	rule('DELETE', '/waygate/servers/{parent}/networks/{id}', 'vpnNetwork', 'detach', 'accepted'),

	// Palimpsest
	rule('POST', '/palimpsest/builds/dockerfile', 'imageBuild', 'create', 'imageBuild', { id: answer('build_id', 'id') }),
	rule('POST', '/admin/libraries/(?:build|profiles)', 'imageBuild', 'create', 'imageBuild', { id: answer('build_id', 'id'), name: from('name', 'profile_name') }),
	rule('POST', '/admin/libraries/imports/dockerfile', 'imageBuild', 'create', 'imageImport', { name: answer('profile_name') }),
	rule('POST', '/admin/libraries/builds/{id}/cancel', 'imageBuild', 'cancel', 'imageBuild'),
	rule('POST', '/admin/libraries/consume', 'environment', 'create', 'adminConsume', { id: answer('consume_id'), name: from('server_name') }),
	rule('DELETE', '/admin/libraries/consumes/{id}', 'environment', 'delete', 'adminConsume'),
	rule('DELETE', '/admin/libraries/(?:artifacts|profiles)/{id}', 'layerArtifact', 'delete'),
	rule('PATCH', '/admin/libraries/(?:artifacts|profiles)/{id}/publication', 'layerArtifact', 'update'),
	rule('POST', '/palimpsest/catalog/environments/{environment}/consume', 'environment', 'create', 'catalogConsume', { id: answer('consume_id'), name: from('server_name') }),
	rule('DELETE', '/palimpsest/catalog/environments/consumes/{id}', 'environment', 'delete', 'catalogConsume'),
	rule('POST', `${HUB}/image-exports`, 'imageExport', 'create', 'accepted'),
	rule('POST', `${HUB}/(?:registry-imports|dockerfile-builds|git-builds)`, 'imageBuild', 'create', 'hubBuild'),
	rule('DELETE', `${HUB}/image-jobs/{id}`, 'imageBuild', 'delete'),
	rule('DELETE', `${HUB}/published-images/{id}`, 'imageBuild', 'delete'),
	rule('POST', `${HUB}/instances`, 'environment', 'create', 'hubInstance'),
	rule('DELETE', `${HUB}/instances/{id}`, 'environment', 'delete', 'hubInstance'),
	rule('POST', `${HUB}/instances/{id}/advance`, 'environment', ({ body }) => body.operation === 'delete-volume' ? 'delete' : 'start', 'hubInstance'),
	rule('POST', `${HUB}/instances/{id}/stop`, 'environment', 'stop', 'hubInstance'),
	rule('POST', `${HUB}/instances/{id}/resume`, 'environment', 'start', 'hubInstance'),
	rule('POST', `${HUB}/instances/{id}/lifecycle/renew`, 'environment', 'update'),

	// GPU reservations: work on resident instances. Their creation and bookings are followed by gpuOperations.
	rule('DELETE', '/gpu-reservations/resident-instances/{id}', 'gpuResident', 'delete', 'gpuRemoval'),
	rule('POST', '/gpu-reservations/resident-instances/{id}/delete', 'gpuResident', 'delete', 'gpuRemoval'),
	rule('POST', '/gpu-reservations/external-servers/{id}/abandon', 'gpuResident', 'delete', 'gpuRemoval'),
	rule('POST', '/gpu-reservations/resident-instances/{id}/resize(?:/retry)?', 'gpuResident', 'resize', 'gpuResize', { id: param('id') }),
	rule('POST', `${RESIDENT}/volumes`, 'gpuVolume', 'create', 'gpuVolume'),
	rule('POST', `${RESIDENT}/volumes/loans`, 'gpuVolume', 'attach', 'gpuLoan'),
	rule('POST', `${RESIDENT}/volumes/loans/new`, 'gpuVolume', 'create', 'gpuLoan'),
	rule('POST', `${RESIDENT}/volumes/loans/{id}/release`, 'gpuVolume', 'detach', 'gpuLoan'),
	rule('DELETE', `${RESIDENT}/volumes/{id}`, 'gpuVolume', 'delete', 'gpuVolume'),
	rule('POST', `${RESIDENT}/volumes/{id}/extend`, 'gpuVolume', 'resize', 'gpuVolume'),
	rule('POST', `${RESIDENT}/volumes/{id}/retry`, 'gpuVolume', ({ response }) => response.operation === 'remove' ? 'delete' : response.operation === 'extend' ? 'resize' : 'create', 'gpuVolume'),
	rule('POST', `${RESIDENT}/shared-volumes`, 'gpuVolume', 'create', 'gpuSharedVolume'),
	rule('POST', `${RESIDENT}/shared-volumes/node`, 'gpuResident', 'update', 'gpuSharedNode', { id: param('parent') }),
	rule('POST', `${RESIDENT}/shared-volumes/{id}/join`, 'gpuVolume', 'attach', 'gpuSharedVolume', { id: param('id') }),
	rule('POST', `${RESIDENT}/shared-volumes/{id}/leave`, 'gpuVolume', 'detach', 'gpuSharedVolume', { id: param('id') }),
	rule('DELETE', `${RESIDENT}/shared-volumes/{id}`, 'gpuVolume', 'delete', 'gpuSharedVolume'),
	rule('POST', '/gpu-reservations/resident-packages/check', 'gpuSoftware', 'check', 'gpuSoftware', { many: packages }),
	rule('POST', '/gpu-reservations/resident-packages/run', 'gpuSoftware', 'install', 'gpuSoftware', { many: packages }),
	rule('POST', '/gpu-reservations/resident-packages/instances/{id}/apt-cache/refresh', 'gpuSoftware', 'check', 'gpuSoftware', { many: packages }),
	rule('POST', '/gpu-reservations/resident-packages/requests/{id}/check', 'gpuSoftware', 'check', 'gpuSoftware', { id: answer('id') }),
	rule('POST', '/gpu-reservations/resident-packages/requests/{id}/approve', 'gpuSoftware', 'install', 'gpuSoftware', { id: answer('id') }),
	rule('POST', '/gpu-reservations/resident-packages/source', 'gpuSoftware', ({ body }) => body.action === 'disable' ? 'disable' : 'delete', 'gpuSoftware'),
	rule('POST', '/gpu-reservations/resident-packages/reboot', 'gpuResident', 'reboot', 'gpuSoftware', { many: packages }),
	rule('POST', '/gpu-reservations/resident-packages/{id}/cancel', 'gpuSoftware', 'cancel', 'gpuSoftware', { id: param('id') }),
	rule('POST', '/gpu-reservations/vpn/gateways', 'gpuVpn', 'create', 'gpuVpn', { id: answer('gateway_id') }),
	rule('DELETE', '/gpu-reservations/vpn/gateways/{id}', 'gpuVpn', 'delete', 'gpuVpn'),

	// Projects
	rule('POST', '~/projects', 'project', 'create'),
	rule('PATCH', '/admin/projects/{id}', 'project', 'update'),
	rule('DELETE', '~/projects/{id}', 'project', 'delete'),
	rule('DELETE', '/admin/projects/{parent}/resources/{kind}/{id}', 'project', 'cleanup', 'accepted'),
];

/** Requests without a card, each with the reason. The coverage test accepts nothing that is in neither table. */
export const WITHOUT_CARD: readonly (readonly [pattern: RegExp, reason: string])[] = [
	[/^\/api\/v1\/(?:auth|profile|account)(?:\/|$)/, 'own account and session: complete at once, and the page says so'],
	[/^\/api\/v1\/(?:iam|admin\/(?:users|groups|roles|identity|domains|signup-requests|enrollment-policy|second-factor-policy|gpu-quota-requests|user-\w+|application-\w+|self-service-\w+))(?:\/|$)/, 'people and permissions: complete at once, and the page says so'],
	[/^\/api\/v1\/(?:admin\/)?projects\/[^/]+\/(?:members|owner|display-name|ownership-transfer|sync-monitoring-sg)(?:\/|$)/, 'people and permissions: complete at once, and the page says so'],
	[/^\/api\/v1\/chat(?:\/|$)/, 'chat and model work show their progress in the conversation or studio'],
	[/^\/api\/v1\/(?:announcements|admin\/announcements|admin\/email|admin\/notion|tutorials|activity|site-config|monitoring)(?:\/|$)/, 'messages, settings and records: no cloud resource'],
	[/^\/api\/v1\/admin\/(?:resource-policies|runtime-settings|quotas|gpu-quotas|personal-project-quotas|compute-policy|key-manager|gpu-devices|flavor-automation|worker-runtime|telemetry|physical-paths|infrastructure-topology|network-traffic)(?:\/|$)/, 'settings, limits and catalogues: complete at once, and the page says so'],
	[/^\/api\/v1\/admin\/flavors\/[^/]+\/(?:access|extra-specs|frontend-visibility|usage-schedule-requirement)(?:\/|$)/, 'settings of a flavor: complete at once in an open dialog'],
	[/^\/api\/v1\/admin\/hypervisors\/[^/]+\/removal-check$/, 'only checks'],
	[/^\/api\/v1\/palimpsest\/builds\/dockerfile\/(?:fetch-url|lint|plan)$/, 'only checks or reads'],
	[/^\/api\/v1\/palimpsest\/package/, 'package keys and names: complete at once, and the page says so'],
	[/^\/api\/v1\/admin\/palimpsest\/image-quota\//, 'limits of the Hub: complete at once, and the page reads them again'],
	[/^\/api\/v1\/.*\/(?:download-token|shell-ticket|connection-info|health\/check|export)$/, 'only reads or opens something'],
	[/^\/api\/v1\/k3s\/clusters\/[^/]+\/authorization\/retire$/, 'second half of the key rotation, whose dialog reports it'],
	[/^\/api\/v1\/instances\/(?:cloud-init|github-users|usage-)/, 'saved texts, lookups and usage requests: no cloud resource'],
	[/^\/api\/v1\/(?:admin\/)?instances\/[^/]+\/(?:usage-schedule|admin-\w+)(?:\/|$)/, 'complete at once, and the dialog says so'],
	[/^\/api\/v1\/admin\/usage-extension-requests\//, 'usage requests: no cloud resource'],
	[/^\/api\/v1\/gpu-reservations\/resident-packages\/(?:analysis|templates\/admin(?:\/.*)?|requests(?:\/[^/]+\/(?:cancel|reject))?)$/, 'template publication and package requests: complete at once and shown in the panel'],
	[/^\/api\/v1\/gpu-reservations\/(?:external-servers(?:\/(?:check|host-key|[^/]+\/(?:check|reboot-setting|monitoring)))?|resident-instances)$/, 'followed by gpuOperations in the same dock, or only a check'],
	[/^\/api\/v1\/gpu-reservations\/server-setups(?:\/[^/]+)?$/, 'makes or withdraws a setup command: complete at once, and the wizard shows the progress of the server'],
	[/^\/api\/v1\/gpu-reservations\/(?:settings|keys|github-accounts|resident-protection|resident-instances\/[^/]+\/(?:protection|vpn|power|gpu-device-limit|resource-limits|display-name)|vpn\/gateways\/[^/]+\/profile)(?:\/|$)/, 'settings and keys: complete at once, and the page says so'],
	[/^\/api\/v1\/gpu-reservations\/resident-instances\/[^/]+\/disconnect(?:\/abandon)?$/, 'disconnect leaves the server running: followed by the resident disconnect status'],
	[/^\/api\/v1\/gpu-reservations(?:\/(?:resident(?:\/[^/]+)?|(?!resident-|external-|vpn)[^/]+(?:\/(?:cancel|finish|extension|keys))?))?$/, 'bookings: followed by gpuOperations, or complete at once'],
	[/^\/api\/v1\/(?:admin\/)?instances\/async$/, 'event stream: reported by the creation wizard to the same tracker'],
	[/^\/api\/v1\/(?:admin\/k3s-|k3s\/)clusters\/(?:async|[^/]+\/delete-async)$/, 'event stream: followed by k3sOperations in the same dock'],
	[/^\/api\/v1\/k3s\/clusters\/[^/]+\/rotate-certs$/, 'event stream: reported by its dialog to the same tracker'],
	[/^\/api\/v1\/admin\/(?:account-topology|organization-bindings)\//, 'people and permissions: complete at once, and the page says so'],
	[/^\/api\/v1\/admin\/(?:libraries\/artifacts\/[^/]+\/block-source|palimpsest\/artifacts\/backfill-digest)$/, 'maintenance interface without a page'],
	[/^\/api\/v1\/(?:mcp|sd|internal|k3s\/callback|setup)(?:\/|$)|\/health\/report$|\/agent\/(?:register|status)$/, 'called by machines, never by this interface'],
	[/^\/api\/v1\/(?:images|object-storage\/[^/]+\/(?:upload|objects))$/, 'upload: followed by the upload queue in the same dock'],
];

export interface StartedItem { id: string; name: string | undefined; target: Omit<Target, 'id'> }
export interface Started { type: ResourceType; action: OperationAction; outcome: Outcome; items: StartedItem[] }

const decode = (value: string): string => { try { return decodeURIComponent(value); } catch { return value; } };
const record = (value: unknown): Record<string, unknown> => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};

function find(method: string, path: string): { found: Rule; groups: Record<string, string> } | null {
	const excluded = reasonWithoutCard(path) !== null;
	if (excluded) return null;
	for (const found of RULES) {
		if (found.method !== method) continue;
		const match = found.pattern.exec(path);
		if (match) return { found, groups: match.groups ?? {} };
	}
	return null;
}

export function reasonWithoutCard(path: string): string | null {
	return WITHOUT_CARD.find(([pattern]) => pattern.test(path.split('?')[0]))?.[1] ?? null;
}
export function isTracked(method: string, path: string): boolean {
	return find(method.toUpperCase(), path.split('?')[0]) !== null;
}

/** Turns an accepted request into what its card follows; null when it has none. */
export function startedBy(event: Pick<MutationEvent, 'method' | 'path' | 'body' | 'response'>): Started | null {
	const [path, search = ''] = event.path.split('?');
	const match = find(event.method.toUpperCase(), path);
	if (!match) return null;
	const { found } = match;
	const params = Object.fromEntries(Object.entries(match.groups).map(([key, value]) => [key, decode(value ?? '')]));
	const admin = path.startsWith('/api/v1/admin/');
	const call: Call = { params, query: new URLSearchParams(search), body: record(event.body), response: record(event.response), admin };
	const action = typeof found.action === 'function' ? found.action(call) : found.action;
	if (!action) return null;
	let outcome = typeof found.outcome === 'function' ? found.outcome(call) : found.outcome;
	const want = found.want?.(call);
	const target = { admin, ...(params.parent ? { parent: params.parent } : {}), ...(want ? { want } : {}) };
	const rows = found.many ? found.many(call) : [{
		// A changed resource is named by its path; a new one by the answer.
		id: (found.id ? found.id(call) : params.id ?? str(call.response.id)) ?? '',
		name: found.name?.(call) ?? str(call.body.name) ?? str(call.response.name),
	}];
	if (!rows.length) return null;
	// Without an id nothing can be asked again; the honest outcome is that the request was accepted.
	if (outcome !== 'done' && rows.some((row) => !row.id)) outcome = 'accepted';
	return { type: found.type, action, outcome, items: rows.map((row) => ({ id: row.id, name: row.name, target })) };
}
