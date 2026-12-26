import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/errors';
import { isTracked, RULES } from '../catalog';
import { READERS, type ReaderName } from '../readers';
import type { OperationAction, ReadContext, Target } from '../types';

const NOW = Date.parse('2026-12-26T00:10:00Z');
type Answers = Record<string, unknown>;
interface Options { action?: OperationAction; target?: Partial<Target>; age?: number; name?: string }

async function read(reader: ReaderName, answers: Answers | ((path: string) => unknown), { action = 'create', target = {}, age = 60_000, name = 'n' }: Options = {}) {
	const asked: string[] = [];
	const context: ReadContext = {
		action, target: { id: 'r1', admin: false, ...target }, name, startedAt: NOW - age, now: NOW,
		get: vi.fn(async (path: string) => {
			asked.push(path);
			const answer = typeof answers === 'function' ? answers(path) : Object.entries(answers).find(([key]) => path.endsWith(key))?.[1];
			if (answer === undefined) throw new ApiError(404, 'gone');
			if (answer instanceof Error) throw answer;
			return answer;
		}) as ReadContext['get'],
	};
	return { result: await READERS[reader](context), asked, target: context.target };
}
const state = async (...args: Parameters<typeof read>) => (await read(...args)).result;
const missing = new ApiError(404, 'gone', 'instance_not_found');

/** Name, one answer in progress, one complete answer, one failed answer, for everything with an ordinary life. */
const p = { parent: 'p1' };
const row = (values: object) => ({ id: 'r1', ...values });
const LIVES: [ReaderName, string, unknown, unknown, unknown, Options?][] = [
	['volume', '/volumes/r1', row({ status: 'creating' }), row({ status: 'available' }), row({ status: 'error' })],
	['volumeSnapshot', '/volume-snapshots/r1', row({ status: 'creating' }), row({ status: 'available' }), row({ status: 'error' })],
	['volumeBackup', '/volumes/backups/r1', row({ status: 'creating' }), row({ status: 'available' }), row({ status: 'error' })],
	['loadBalancer', '/loadbalancers/r1', row({ status: 'PENDING_CREATE' }), row({ status: 'ACTIVE' }), row({ status: 'ERROR' })],
	['databaseInstance', '/database-instances/r1', row({ status: 'BUILD' }), row({ status: 'HEALTHY' }), row({ status: 'ERROR' })],
	['databaseBackup', '/database-instances/p1/backups', [row({ status: 'BUILDING' })], [row({ status: 'COMPLETED' })], [row({ status: 'FAILED' })], { target: p }],
	['containerCluster', '/clusters/r1', row({ status: 'CREATE_IN_PROGRESS' }), row({ status: 'CREATE_COMPLETE' }), row({ status: 'CREATE_FAILED' })],
	['fileStorage', '/file-storage/r1', row({ status: 'creating' }), row({ status: 'available' }), row({ status: 'error' })],
	['accessRule', '/file-storage/p1/access-rules', [row({ state: 'queued_to_apply' })], [row({ state: 'active' })], [row({ state: 'error' })], { target: p }],
	['shareSnapshot', '/share-snapshots/r1', row({ status: 'creating' }), row({ status: 'available' }), row({ status: 'error' })],
	['secretOrder', '/secret-orders/r1', row({ status: 'PENDING' }), row({ status: 'ACTIVE' }), row({ status: 'ERROR' })],
	['vpnGateway', '/waygate/servers/r1', row({ status: 'BUILD' }), row({ status: 'ACTIVE' }), row({ status: 'ERROR' })],
	['vpnNetwork', '/waygate/servers/p1/networks', [row({ status: 'CREATING' })], [row({ status: 'ACTIVE' })], [row({ status: 'ERROR' })], { target: p }],
	['clusterApp', '/k3s/clusters/p1/applications/r1', { state: 'INSTALLING' }, { state: 'READY' }, { state: 'FAILED' }, { target: p }],
	['imageBuild', '/admin/libraries/builds/r1', row({ status: 'building' }), row({ status: 'complete' }), row({ status: 'timeout' })],
	['imageImport', '/admin/libraries/imports/r1', row({ status: 'building' }), row({ status: 'complete' }), row({ status: 'error' })],
	['adminConsume', '/admin/libraries/consumes/r1', row({ status: 'creating' }), row({ status: 'active' }), row({ status: 'error' })],
	['catalogConsume', '/environments/consumes/r1', { status: 'creating', ready: false }, { status: 'active', ready: true }, { status: 'error', ready: false }],
	['hubBuild', '/image-jobs/r1', row({ status: 'running' }), row({ status: 'complete' }), row({ status: 'failed' })],
	['hubInstance', '/hub/instances/r1', row({ status: 'booting' }), row({ status: 'ready' }), row({ status: 'error' })],
	['k3sScale', '/k3s/clusters/r1', row({ status: 'SCALING', agent_vm_ids: ['a'] }), row({ status: 'ACTIVE', agent_vm_ids: ['a', 'b'] }), row({ status: 'ERROR', agent_vm_ids: [] }), { action: 'scale', target: { want: { count: 2 } } }],
	['nodeGroup', '/nodegroups/r1', { node_count: 1, vms: [{ status: 'BUILD' }] }, { node_count: 1, vms: [{ status: 'ACTIVE' }] }, { node_count: 1, vms: [{ status: 'ERROR' }] }, { target: p }],
	['instance', '/instances/r1/status', { status: 'BUILD', task_state: 'spawning' }, { status: 'ACTIVE', task_state: null }, { status: 'ERROR', task_state: null }],
	['instanceResize', '/instances/r1/status', { status: 'RESIZE', task_state: 'resize_migrating' }, null, { status: 'ERROR', task_state: null }, { action: 'resize' }],
	['instanceMigration', '/instances/r1/status', null, null, { status: 'ERROR', task_state: null }, { action: 'migrate', target: { admin: true } }],
	['gpuVolume', '/resident-instances/p1/volumes', { volumes: [row({ status: 'working' })] }, { volumes: [row({ status: 'ready' })] }, { volumes: [row({ status: 'error', last_error_code: 'c' })] }, { target: p }],
	['gpuSharedVolume', '/resident-instances/p1/shared-volumes', { volumes: [row({ status: 'working' })] }, { volumes: [row({ status: 'ready' })] }, { volumes: [row({ status: 'error', last_error_code: 'c' })] }, { target: p }],
	['gpuSharedNode', '/resident-instances/p1/shared-volumes', { node: { status: 'working' } }, { node: { status: 'ready' } }, { node: { status: 'error', last_error_code: 'c' } }, { action: 'update', target: p }],
	['gpuLoan', '/resident-instances/p1/volumes/loans', { loans: [row({ step: 'attaching' })] }, { loans: [row({ step: 'mounted' })] }, { loans: [row({ step: 'refused', last_error_code: 'c' })] }, { action: 'attach', target: p }],
	['gpuResize', '/resident-instances/r1/resize', { operation: { status: 'working' } }, { operation: { status: 'succeeded' } }, { operation: { status: 'failed', error_code: 'c' } }, { action: 'resize' }],
	['gpuRemoval', '/resident-instances/status', { residents: [{ resident_id: 'r1', status: 'removing' }] }, { residents: [] }, null, { action: 'delete' }],
	['gpuSoftware', '/resident-packages/r1', { status: 'working' }, { status: 'succeeded' }, { status: 'partial', error_code: 'c' }, { action: 'install' }],
	['gpuVpn', '/gpu-reservations/vpn', { gateways: [{ gateway_id: 'r1', state: 'working' }] }, { gateways: [{ gateway_id: 'r1', state: 'ready' }] }, { gateways: [{ gateway_id: 'r1', state: 'failed', last_error_code: 'c' }] }],
];

describe('every reader', () => {
	it('is described here', () => expect(LIVES.map(([name]) => name).sort()).toEqual(Object.keys(READERS).sort()));

	it.each(LIVES)('%s: goes on, ends and fails only when the provider says so', async (name, path, going, done, failed, options) => {
		const about = (answer: unknown) => read(name, { [path]: answer, ...(name.startsWith('instance') ? { '/instances/r1': { id: 'r1' } } : {}) }, options);
		if (going) {
			const { result, asked } = await about(going);
			expect(result?.state).toBe('running');
			expect(asked[0]).toMatch(/^\/api\/v1\//);
			expect(asked[0].endsWith(path)).toBe(true);
		}
		if (done) expect((await about(done)).result?.state).toBe('done');
		if (failed) expect((await about(failed)).result?.state).toBe('failed');
	});

	it.each(LIVES)('%s: never turns an unreadable answer into a result', async (name, _path, _going, _done, _failed, options) => {
		for (const problem of [new ApiError(503, 'down'), new ApiError(403, 'no'), new ApiError(429, 'slow down'), new TypeError('network')]) {
			await expect(state(name, () => problem, options)).rejects.toBe(problem);
			await expect(state(name, () => problem, { ...options, action: 'delete' })).rejects.toBe(problem);
		}
		for (const nonsense of ['text', 7, null]) {
			const result = await state(name, () => nonsense, options).catch(() => null);
			expect(result).toBeNull();
		}
	});
});

describe('deletion', () => {
	const DELETED: [ReaderName, Options?][] = [
		['volume'], ['volumeSnapshot'], ['volumeBackup'], ['loadBalancer'], ['databaseInstance'], ['containerCluster'], ['fileStorage'], ['shareSnapshot'], ['vpnGateway'], ['adminConsume'], ['catalogConsume'], ['hubInstance'],
		['clusterApp', { target: p }], ['nodeGroup', { target: p }],
	];
	it.each(DELETED)('%s: is complete only when the resource is gone', async (name, options) => {
		expect(await state(name, {}, { ...options, action: 'delete' })).toMatchObject({ state: 'done' });
		expect(await state(name, {}, options)).toMatchObject({ state: 'gone' });
	});
	it('does not take the last stable state for a refusal at once, but does later', async () => {
		const answers = { '/volumes/r1': row({ status: 'available' }) };
		expect(await state('volume', answers, { action: 'delete', age: 3000 })).toMatchObject({ state: 'running' });
		expect(await state('volume', answers, { action: 'delete', age: 30_000 })).toMatchObject({ state: 'failed', reason: 'stillThere' });
	});
	it('names a deletion that ended with an error', async () => {
		expect(await state('volume', { '/volumes/r1': row({ status: 'error_deleting' }) }, { action: 'delete' })).toMatchObject({ state: 'failed', reason: 'deleteBlocked' });
		expect(await state('containerCluster', { '/clusters/r1': row({ status: 'DELETE_FAILED', status_reason: 'port in use' }) }, { action: 'delete' })).toMatchObject({ state: 'failed', detail: 'port in use' });
	});
	it('takes a missing list entry as gone, but not a missing list', async () => {
		expect(await state('accessRule', { '/access-rules': [] }, { action: 'delete', target: p })).toMatchObject({ state: 'done' });
		await expect(state('accessRule', { '/access-rules': { detail: 'x' } }, { action: 'delete', target: p })).rejects.toThrow();
	});
	it('takes a deleted load balancer with its listener as gone', async () => {
		expect(await state('loadBalancer', {}, { action: 'delete', target: p })).toMatchObject({ state: 'gone' });
		expect(await state('loadBalancer', { '/loadbalancers/p1': { status: 'ACTIVE' } }, { action: 'delete', target: p })).toMatchObject({ state: 'done' });
		expect(await state('loadBalancer', { '/loadbalancers/p1': { status: 'PENDING_UPDATE' } }, { action: 'delete', target: p })).toMatchObject({ state: 'running' });
	});
});

describe('instances', () => {
	const status = (value: string, task: string | null = null) => ({ '/instances/r1/status': { id: 'r1', status: value, task_state: task } });
	it('knows the goal of each action', async () => {
		for (const [action, goal] of [['start', 'ACTIVE'], ['stop', 'SHUTOFF'], ['reboot', 'ACTIVE'], ['shelve', 'SHELVED_OFFLOADED'], ['unshelve', 'ACTIVE'], ['confirm', 'ACTIVE'], ['revert', 'ACTIVE']] as const) {
			expect(await state('instance', status(goal), { action })).toMatchObject({ state: 'done' });
			expect(await state('instance', status(goal, 'working'), { action })).toMatchObject({ state: 'running' });
		}
		expect(await state('instance', status('ACTIVE'), { action: 'stop', age: 5000 })).toMatchObject({ state: 'running' });
		expect(await state('instance', status('ACTIVE'), { action: 'stop' })).toMatchObject({ state: 'failed', reason: 'unchanged' });
	});
	it('asks for the cause of an error and words a full cloud', async () => {
		const answer = (message: string) => ({ ...status('ERROR'), '/instances/r1': { fault: { message } } });
		expect(await state('instance', answer('No valid host was found. There are not enough hosts available.'))).toEqual({ state: 'failed', status: 'ERROR', reason: 'noHost', detail: null });
		expect(await state('instance', answer('Volume did not finish'))).toMatchObject({ state: 'failed', detail: 'Volume did not finish' });
	});
	it('only believes the 404 that is about the instance', async () => {
		expect(await state('instance', () => missing, { action: 'delete' })).toMatchObject({ state: 'done' });
		await expect(state('instance', () => new ApiError(404, 'Not Found'), { action: 'delete' })).rejects.toThrow();
	});
	it('uses the administrator path for an administrator', async () => {
		expect((await read('instance', status('ACTIVE'), { target: { admin: true } })).asked).toEqual(['/api/v1/admin/instances/r1/status']);
	});
	it('compares the size after a resize, because Nova returns to ACTIVE after a refusal', async () => {
		const options = { action: 'resize' as const, target: { want: { flavor: 'big' } } };
		expect(await state('instanceResize', status('VERIFY_RESIZE'), options)).toMatchObject({ state: 'attention', reason: 'confirmResize' });
		expect(await state('instanceResize', { ...status('ACTIVE'), '/instances/r1': { flavor_id: 'big' } }, options)).toMatchObject({ state: 'done' });
		expect(await state('instanceResize', { ...status('ACTIVE'), '/instances/r1': { flavor_id: 'small', fault: { message: 'No valid host' } } }, options)).toMatchObject({ state: 'failed', reason: 'noHost' });
		expect(await state('instanceResize', { ...status('ACTIVE'), '/instances/r1': { flavor_id: 'small' } }, options)).toMatchObject({ state: 'failed', reason: 'unchanged' });
	});
	it('reports the progress and the end of a migration', async () => {
		const options = { action: 'migrate' as const, target: { admin: true } };
		const migration = (value: unknown, host = 'h2') => ({ ...status('ACTIVE'), '/migration-status': { host, error: null, migration: value } });
		expect(await state('instanceMigration', { ...migration({ status: 'running', memory_percent: 40.5 }), ...status('MIGRATING', 'migrating') }, options)).toMatchObject({ state: 'running', percent: 40.5 });
		expect(await state('instanceMigration', migration(null), options)).toMatchObject({ state: 'done' });
		expect(await state('instanceMigration', migration({ status: 'error', created_at: '2026-12-26T00:09:05' }), options)).toMatchObject({ state: 'failed' });
		expect(await state('instanceMigration', migration({ status: 'error', created_at: '2026-12-01T00:00:00' }), options)).toMatchObject({ state: 'done' });
		expect(await state('instanceMigration', migration(null), { ...options, target: { admin: true, want: { host: 'h3' } } })).toMatchObject({ state: 'failed', reason: 'unchanged' });
	});
	it('finds an instance by its unique name when the connection broke before its id was known', async () => {
		const lost = { target: { id: '' }, name: 'web' };
		const found = await read('instance', { '/instances': [{ id: 'old', name: 'web', status: 'ACTIVE', created_at: '2026-12-01T00:00:00' }, { id: 'new', name: 'web', status: 'BUILD', created_at: '2026-12-26T00:09:10' }] }, lost);
		expect(found.result).toMatchObject({ state: 'running', status: 'BUILD' });
		expect(found.target.id).toBe('new');
		expect(await state('instance', { '/instances': [] }, lost)).toBeNull();
		expect(await state('instance', { '/instances': [] }, { ...lost, age: 6 * 60_000 })).toMatchObject({ state: 'unknown', reason: 'lost' });
	});
});

describe('volumes', () => {
	const volume = (values: object) => ({ '/volumes/r1': row(values) });
	it('checks the new size, the attachment and its removal', async () => {
		const resize = { action: 'resize' as const, target: { want: { size: 20 } } };
		expect(await state('volume', volume({ status: 'extending', size: 10 }), resize)).toMatchObject({ state: 'running' });
		expect(await state('volume', volume({ status: 'available', size: 20 }), resize)).toMatchObject({ state: 'done' });
		expect(await state('volume', volume({ status: 'available', size: 10 }), resize)).toMatchObject({ state: 'failed', reason: 'unchanged' });
		const to = { target: { want: { server: 's1' } } };
		expect(await state('volume', volume({ status: 'in-use', attachments: [{ server_id: 's1' }] }), { action: 'attach', ...to })).toMatchObject({ state: 'done' });
		expect(await state('volume', volume({ status: 'attaching', attachments: [] }), { action: 'attach', ...to })).toMatchObject({ state: 'running' });
		expect(await state('volume', volume({ status: 'in-use', attachments: [{ server_id: 's1' }] }), { action: 'detach', age: 2000, ...to })).toMatchObject({ state: 'running' });
		expect(await state('volume', volume({ status: 'available', attachments: [] }), { action: 'detach', ...to })).toMatchObject({ state: 'done' });
	});
});

describe('builds and shared work', () => {
	it('does not call a cancelled build a failure or a success', async () => {
		const answer = { '/builds/r1': { status: 'cancelled' } };
		expect(await state('imageBuild', answer)).toMatchObject({ state: 'gone' });
		expect(await state('imageBuild', answer, { action: 'cancel' })).toMatchObject({ state: 'done' });
	});
	it('leaves an uncertain outcome uncertain', async () => {
		expect(await state('catalogConsume', { '/consumes/r1': { status: 'indeterminate', ready: false, error_message: 'owner gone' } })).toMatchObject({ state: 'unknown' });
		expect(await state('hubInstance', { '/instances/r1': row({ status: 'uncertain' }) })).toMatchObject({ state: 'unknown' });
	});
	it('follows membership of a shared volume', async () => {
		const answer = (members: object[]) => ({ '/shared-volumes': { volumes: [row({ status: 'ready', members })] } });
		expect(await state('gpuSharedVolume', answer([{ here: true, step: 'mounting', status: 'working' }]), { action: 'attach', target: p })).toMatchObject({ state: 'running' });
		expect(await state('gpuSharedVolume', answer([{ here: true, step: 'mounted', status: 'ready' }]), { action: 'attach', target: p })).toMatchObject({ state: 'done' });
		expect(await state('gpuSharedVolume', answer([]), { action: 'detach', target: p })).toMatchObject({ state: 'done' });
	});
	it('says when a removal waits for a person', async () => {
		expect(await state('gpuRemoval', { '/status': { residents: [{ resident_id: 'r1', status: 'removing', last_error_code: 'gpu_resident_disk_delete_failed' }] } }, { action: 'delete' })).toMatchObject({ state: 'attention', detail: 'gpu_resident_disk_delete_failed' });
	});
});

it('reaches every rule: none is hidden behind an exception', () => {
	const hidden = RULES.filter(({ method, path }) => !isTracked(method, `/api/v1${path
		.replace('~', '')
		.replace(/\(\?:([^()]*?)\)\?/g, '').replace(/\(\?:([^()|]*)(?:\|[^()]*)*\)/g, '$1')
		.replace(/\{\w+\}/g, 'x').replace('*', 'x')}`));
	expect(hidden.map(({ method, path }) => `${method} ${path}`)).toEqual([]);
});
