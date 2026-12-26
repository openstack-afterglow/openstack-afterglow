import { ApiError } from '$lib/api/errors';
import type { Observation, ReadContext, Reader } from './types';

type Row = Record<string, unknown>;
const enc = encodeURIComponent;
const root = (context: ReadContext) => `/api/v1/${context.target.admin ? 'admin/' : ''}`;
const text = (value: unknown): string | null => typeof value === 'string' && value.trim() ? value : null;
const isRow = (value: unknown): value is Row => !!value && typeof value === 'object' && !Array.isArray(value);

/**
 * An accepted change shows in the provider's state at once. When the old state is still there after this time,
 * the provider took the request back.
 */
const SETTLE_MS = 15_000;
const settled = (context: ReadContext) => context.now - context.startedAt > SETTLE_MS;

const FAILED = /^(?:error|killed|timeout)$|^error[_-]|[_-](?:error|failed)$|^fail/i;
const DELETED = /^(?:soft[_-])?deleted$|^removed$|^delete_complete$/i;
const DELETING = /delet|remov|shutdown/i;

function reasonText(row: Row): string | null {
	const fault = isRow(row.fault) ? text(row.fault.message) : null;
	return fault ?? text(row.status_reason) ?? text(row.error_reason) ?? text(row.error_message) ?? text(row.fail_reason);
}

const NO_HOST = /no valid host|not enough hosts/i;
export function failure(status: string | null, detail: string | null): Observation {
	if (detail && NO_HOST.test(detail)) return { state: 'failed', status, reason: 'noHost', detail: null };
	if (status && /delet/i.test(status) && !detail) return { state: 'failed', status, reason: 'deleteBlocked' };
	return { state: 'failed', status, detail };
}
const running = (status: string | null, percent: number | null = null): Observation => ({ state: 'running', status, percent });
const done = (status: string | null = null): Observation => ({ state: 'done', status });
/** A resource that is not there: the goal of a deletion, a surprise for everything else. */
export const absent = (context: ReadContext): Observation => context.action === 'delete' ? done() : { state: 'gone' };

function codeOf(error: unknown): number | null {
	return error instanceof ApiError ? error.status : null;
}

/** Reads one resource; null when it is not there. */
async function one(context: ReadContext, path: string): Promise<Row | null> {
	try {
		const row = await context.get<unknown>(path);
		if (!isRow(row)) throw new TypeError('Unusable state answer');
		return row;
	} catch (error) {
		if (codeOf(error) === 404) return null;
		throw error;
	}
}

/** For resources that are only listed inside their parent. A missing parent takes its children with it. */
async function listed(context: ReadContext, path: string, key?: string, idKey = 'id'): Promise<Row | null> {
	let answer: unknown;
	try {
		answer = await context.get<unknown>(path);
	} catch (error) {
		if (codeOf(error) === 404) return null;
		throw error;
	}
	const rows = key && isRow(answer) ? answer[key] : answer;
	if (!Array.isArray(rows)) throw new TypeError('Unusable state answer');
	return (rows as unknown[]).filter(isRow).find((row) => String(row[idKey]) === context.target.id) ?? null;
}

/** The common life of a provider resource: a transition, then a stable state or an error. */
export function lifecycle(context: ReadContext, row: Row | null, ready: RegExp, statusKey = 'status'): Observation | null {
	if (!row) return absent(context);
	const status = text(row[statusKey]);
	if (!status) return null;
	if (DELETED.test(status)) return absent(context);
	if (context.action === 'delete') {
		if (/delet.*(?:error|fail)|error[_-]delet/i.test(status)) return failure(status, reasonText(row));
		if (DELETING.test(status) || !settled(context)) return running(status);
		if (FAILED.test(status)) return failure(status, reasonText(row));
		return ready.test(status) ? { state: 'failed', status, reason: 'stillThere', detail: reasonText(row) } : running(status);
	}
	if (FAILED.test(status)) return failure(status, reasonText(row));
	return ready.test(status) ? done(status) : running(status);
}

interface ServerState { status: string; task_state: string | null }
async function serverState(context: ReadContext): Promise<ServerState | null> {
	try {
		const row = await context.get<unknown>(`${root(context)}instances/${enc(context.target.id)}/status`);
		if (!isRow(row) || !text(row.status)) throw new TypeError('Unusable state answer');
		return { status: String(row.status).toUpperCase(), task_state: text(row.task_state) };
	} catch (error) {
		// Another 404 can come from a server that does not know this route; it says nothing about the instance.
		if (error instanceof ApiError && error.status === 404 && error.code === 'instance_not_found') return null;
		throw error;
	}
}

/** Nova keeps the cause of an ERROR in the details only. They are asked once, when the failure is known. */
async function serverFault(context: ReadContext, status: string): Promise<Observation> {
	let detail: string | null = null;
	try { detail = reasonText(await context.get<Row>(`${root(context)}instances/${enc(context.target.id)}`)); } catch { /* The state alone is still true. */ }
	return failure(status, detail);
}

const SERVER_GOAL: Partial<Record<ReadContext['action'], RegExp>> = {
	stop: /^SHUTOFF$/, shelve: /^SHELVED(?:_OFFLOADED)?$/, delete: /^(?:SOFT_)?DELETED$/,
};

/** After a request with a lost answer only the unique name is known. */
async function byName(context: ReadContext): Promise<Observation | null> {
	const rows = await context.get<unknown>(`${root(context)}${context.target.admin ? 'all-instances' : 'instances'}`);
	const list = Array.isArray(rows) ? rows : isRow(rows) && Array.isArray(rows.items) ? rows.items : null;
	if (!list) return null;
	const row = (list as unknown[]).filter(isRow).find((item) => item.name === context.name
		&& Date.parse(/(?:Z|[+-]\d\d:?\d\d)$/.test(String(item.created_at)) ? String(item.created_at) : `${item.created_at}Z`) >= context.startedAt - 120_000);
	if (!row || !text(row.id)) return context.now - context.startedAt > 5 * 60_000 ? { state: 'unknown', reason: 'lost' } : null;
	context.target.id = String(row.id);
	return running(text(row.status));
}

const instance: Reader = async (context) => {
	if (!context.target.id) return byName(context);
	const server = await serverState(context);
	if (!server) return absent(context);
	const { status, task_state } = server;
	const goal = SERVER_GOAL[context.action] ?? /^ACTIVE$/;
	if (context.action === 'delete') {
		if (goal.test(status)) return done(status);
		if (task_state || !settled(context)) return running(status);
		return status === 'ERROR' ? serverFault(context, status) : { state: 'failed', status, reason: 'stillThere' };
	}
	if (task_state) return running(status);
	if (status === 'ERROR') return context.action === 'recover' && !settled(context) ? running(status) : serverFault(context, status);
	if (goal.test(status)) return done(status);
	// The old stable state without any work in progress: Nova gave the request up.
	if (settled(context) && /^(?:ACTIVE|SHUTOFF|SHELVED|SHELVED_OFFLOADED)$/.test(status)) return { state: 'failed', status, reason: 'unchanged' };
	return running(status);
};

const instanceResize: Reader = async (context) => {
	const server = await serverState(context);
	if (!server) return absent(context);
	const { status, task_state } = server;
	if (status === 'VERIFY_RESIZE') return { state: 'attention', status, reason: 'confirmResize' };
	if (status === 'ERROR' && !task_state) return serverFault(context, status);
	if (task_state || !/^(?:ACTIVE|SHUTOFF)$/.test(status)) return running(status);
	const row = await one(context, `${root(context)}instances/${enc(context.target.id)}`);
	if (!row) return absent(context);
	// Nova goes back to ACTIVE after a resize that found no host, so the size decides and not the state.
	if (!text(row.flavor_id)) return { state: 'accepted', status };
	if (row.flavor_id === context.target.want?.flavor) return done(status);
	if (!settled(context)) return running(status);
	const detail = reasonText(row);
	return detail ? failure(status, detail) : { state: 'failed', status, reason: 'unchanged' };
};

const instanceMigration: Reader = async (context) => {
	const server = await serverState(context);
	if (!server) return absent(context);
	const { status, task_state } = server;
	if (status === 'VERIFY_RESIZE') return { state: 'attention', status, reason: 'confirmResize' };
	if (status === 'ERROR' && !task_state) return serverFault(context, status);
	const row = await context.get<{ host?: string | null; error?: string | null; migration?: { status?: string | null; memory_percent?: number | null; created_at?: string | null } | null }>(
		`/api/v1/admin/instances/${enc(context.target.id)}/migration-status`);
	const migration = row?.migration;
	const active = !!migration && !FAILED.test(migration.status ?? '');
	if (task_state || active || !/^(?:ACTIVE|SHUTOFF|PAUSED)$/.test(status)) {
		const percent = active && typeof migration.memory_percent === 'number' ? migration.memory_percent : null;
		return running(status, percent);
	}
	const created = migration?.created_at ? Date.parse(/(?:Z|[+-]\d\d:?\d\d)$/.test(migration.created_at) ? migration.created_at : `${migration.created_at}Z`) : NaN;
	if (migration && created >= context.startedAt - 60_000) return failure(status, row.error ?? null);
	if (!row?.host) return null;
	const host = context.target.want?.host;
	if (host && row.host !== host) return settled(context) ? { state: 'failed', status, reason: 'unchanged' } : running(status);
	return settled(context) ? done(status) : running(status);
};

const AVAILABLE = /^available$/i;
const volume: Reader = async (context) => {
	const row = await one(context, `${root(context)}volumes/${enc(context.target.id)}`);
	const state = lifecycle(context, row, /^(?:available|in-use|in_use)$/i);
	if (!row || state?.state !== 'done') return state;
	const status = text(row.status);
	const { action, target: { want } } = context;
	if (action === 'resize' && want?.size && Number(row.size) < Number(want.size)) {
		return settled(context) ? { state: 'failed', status, reason: 'unchanged' } : running(status);
	}
	if (action === 'attach' || action === 'detach') {
		const attachments = Array.isArray(row.attachments) ? (row.attachments as unknown[]).filter(isRow) : [];
		const here = want?.server ? attachments.some((item) => item.server_id === want.server) : !AVAILABLE.test(status ?? '');
		if (here === (action === 'attach')) return done(status);
		return settled(context) ? { state: 'failed', status, reason: 'unchanged' } : running(status);
	}
	return state;
};

const simple = (path: (context: ReadContext) => string, ready: RegExp): Reader =>
	async (context) => lifecycle(context, await one(context, path(context)), ready);
const inList = (path: (context: ReadContext) => string, ready: RegExp, options: { key?: string; id?: string; status?: string } = {}): Reader =>
	async (context) => lifecycle(context, await listed(context, path(context), options.key, options.id), ready, options.status);
const own = (path: string) => (context: ReadContext) => `/api/v1/${path}/${enc(context.target.id)}`;
const parent = (context: ReadContext) => enc(context.target.parent ?? '');

const loadBalancer: Reader = async (context) =>
	// A listener, pool or member is applied when its load balancer is ACTIVE again.
	lifecycle({ ...context, action: context.target.parent ? 'update' : context.action },
		await one(context, `${root(context)}loadbalancers/${enc(context.target.parent ?? context.target.id)}`), /^ACTIVE$/);

const k3sScale: Reader = async (context) => {
	const row = await one(context, `/api/v1/k3s/clusters/${enc(context.target.id)}`);
	const state = lifecycle(context, row, /^ACTIVE$/);
	if (state?.state !== 'done' || !Array.isArray(row?.agent_vm_ids)) return state;
	return row.agent_vm_ids.length === Number(context.target.want?.count) ? state : running(text(row.status));
};

const nodeGroup: Reader = async (context) => {
	const row = await one(context, `/api/v1/k3s/clusters/${parent(context)}/nodegroups/${enc(context.target.id)}`);
	if (!row) return absent(context);
	if (context.action === 'delete') return running(null);
	if (!Array.isArray(row.vms) || typeof row.node_count !== 'number') return null;
	const states = (row.vms as unknown[]).filter(isRow).map((vm) => String(vm.status ?? '').toUpperCase());
	if (states.includes('ERROR')) return failure('ERROR', null);
	const ready = states.filter((state) => state === 'ACTIVE').length;
	return ready === row.node_count && states.length === row.node_count ? done('ACTIVE') : running(states.find((state) => state !== 'ACTIVE') ?? null);
};

const residentRow = (context: ReadContext) => `/api/v1/gpu-reservations/resident-instances/${parent(context)}`;
/** Work of the GPU reservation service ends in `ready` or `error` with a code that the card words. */
function residentWork(context: ReadContext, row: Row | null): Observation | null {
	const state = lifecycle(context, row, /^ready$/);
	if (!row || !state) return state;
	const code = text(row.last_error_code);
	if (row.status === 'error') return { state: 'failed', status: 'error', detail: code };
	return context.action === 'delete' && row.status === 'ready' ? running('working') : state;
}
const gpuVolume: Reader = async (context) => residentWork(context, await listed(context, `${residentRow(context)}/volumes`, 'volumes'));
const gpuSharedVolume: Reader = async (context) => {
	const row = await listed(context, `${residentRow(context)}/shared-volumes`, 'volumes');
	if (context.action !== 'attach' && context.action !== 'detach') return residentWork(context, row);
	if (!row) return { state: 'gone' };
	const member = Array.isArray(row.members) ? (row.members as unknown[]).filter(isRow).find((item) => item.here) : undefined;
	if (context.action === 'detach') {
		if (!member || member.step === 'left') return done();
		return member.status === 'error' ? { state: 'failed', status: 'error', detail: text(member.last_error_code) } : running('working');
	}
	if (!member) return running('working');
	return residentWork({ ...context, action: 'update' }, member);
};
const gpuSharedNode: Reader = async (context) => {
	const row = await one(context, `${residentRow(context)}/shared-volumes`);
	return row && isRow(row.node) ? residentWork(context, row.node) : null;
};
const gpuLoan: Reader = async (context) => {
	const row = await listed(context, `${residentRow(context)}/volumes/loans`, 'loans');
	const step = text(row?.step);
	if (context.action === 'detach') return !row || step === 'returned' ? done() : running('working');
	if (!row) return { state: 'gone' };
	if (step === 'mounted') return done();
	if (step === 'refused') return { state: 'failed', status: 'error', detail: text(row.last_error_code) };
	return row.last_error_code ? { state: 'attention', status: 'working', detail: text(row.last_error_code), reason: 'waitsForPerson' } : running('working');
};
const gpuResize: Reader = async (context) => {
	const row = await one(context, `/api/v1/gpu-reservations/resident-instances/${enc(context.target.id)}/resize`);
	const work = isRow(row?.operation) ? row.operation : null;
	if (!work) return row ? null : { state: 'gone' };
	const detail = text(work.error_code);
	if (work.status === 'succeeded') return done();
	if (work.status === 'restored' || work.status === 'failed') return { state: 'failed', reason: detail ? null : 'unchanged', detail };
	return work.status === 'attention' ? { state: 'attention', detail, reason: detail ? null : 'waitsForPerson' } : running('working');
};
const gpuRemoval: Reader = async (context) => {
	const row = await listed(context, '/api/v1/gpu-reservations/resident-instances/status', 'residents', 'resident_id');
	if (!row) return done();
	const detail = text(row.last_error_code);
	return row.status === 'removing' && detail ? { state: 'attention', status: 'deleting', detail } : running('deleting');
};
const gpuSoftware: Reader = async (context) => {
	const row = await one(context, `/api/v1/gpu-reservations/resident-packages/${enc(context.target.id)}`);
	if (!row) return { state: 'gone' };
	if (row.status === 'succeeded') return done();
	if (row.status === 'working') return running('working');
	if (row.status === 'cancelled') return context.action === 'cancel' ? done() : { state: 'gone' };
	return { state: 'failed', detail: text(row.error_code), status: text(row.status) };
};
const gpuVpn: Reader = async (context) => {
	const row = await listed(context, '/api/v1/gpu-reservations/vpn', 'gateways', 'gateway_id');
	if (!row) return absent(context);
	const detail = text(row.last_error_code);
	if (row.state === 'failed' || row.state === 'unsupported') return { state: 'failed', detail };
	if (row.state === 'action') return { state: 'attention', detail, reason: detail ? null : 'waitsForPerson' };
	return context.action !== 'delete' && row.state === 'ready' ? done() : running('working');
};

const catalogConsume: Reader = async (context) => {
	const row = await one(context, `/api/v1/palimpsest/catalog/environments/consumes/${enc(context.target.id)}`);
	if (!row) return absent(context);
	if (row.ready === true) return done(text(row.status));
	const state = lifecycle(context, row, /^(?:active|ready)$/i);
	return row.status === 'indeterminate' ? { state: 'unknown', status: 'indeterminate', detail: text(row.error_message) }
		: state?.state === 'done' ? running(text(row.status)) : state;
};

const HUB = '/api/v1/palimpsest/hub';
const hubInstance: Reader = async (context) => {
	const row = await one(context, `${HUB}/instances/${enc(context.target.id)}`);
	if (row?.status === 'uncertain') return { state: 'unknown', status: 'uncertain' };
	if (row && ['volume_ready', 'delete_volume_ready'].includes(String(row.provider_phase)) && !(row.provider_phase === 'volume_ready' && row.server_create_attempted)) {
		return { state: 'attention', status: text(row.status), reason: 'waitsForPerson' };
	}
	const ready = context.action === 'stop' ? /^(?:stopped|shelved)$/ : context.action === 'start' ? /^(?:ready|resumed)$/ : /^ready$/;
	const state = lifecycle(context, row, ready);
	return state?.state === 'failed' && row ? { ...state, detail: state.detail ?? text(row.error_code) } : state;
};
/** A build that somebody cancelled did not succeed, but it is not an error either. */
const build = (path: string): Reader => async (context) => {
	const row = await one(context, `${path}/${enc(context.target.id)}`);
	if (row && /^cancell?ed$/i.test(String(row.status))) return context.action === 'cancel' ? done(text(row.status)) : { state: 'gone', status: text(row.status) };
	if (context.action === 'cancel' && row && /^complete/i.test(String(row.status))) return { state: 'gone', status: text(row.status) };
	const state = lifecycle(context, row, /^(?:complete|completed|succeeded|active)$/i);
	return state?.state === 'failed' && row ? { ...state, detail: state.detail ?? text(row.error_code) } : state;
};

export const READERS = {
	instance, instanceResize, instanceMigration, volume, loadBalancer, k3sScale, nodeGroup,
	volumeSnapshot: simple(own('volume-snapshots'), AVAILABLE),
	volumeBackup: simple(own('volumes/backups'), AVAILABLE),
	databaseInstance: simple((c) => `${root(c)}database-instances/${enc(c.target.id)}`, /^(?:ACTIVE|HEALTHY|RUNNING|RESTART_REQUIRED)$/i),
	databaseBackup: inList((c) => c.target.parent ? `${root(c)}database-instances/${parent(c)}/backups` : '/api/v1/database-instances/backups', /^COMPLETED$/i),
	containerCluster: simple(own('clusters'), /_COMPLETE$/i),
	fileStorage: simple((c) => `${root(c)}file-storage/${enc(c.target.id)}`, AVAILABLE),
	accessRule: inList((c) => `${root(c)}file-storage/${parent(c)}/access-rules`, /^active$/i, { status: 'state' }),
	shareSnapshot: simple(own('share-snapshots'), AVAILABLE),
	secretOrder: simple(own('secret-orders'), /^ACTIVE$/i),
	vpnGateway: simple(own('waygate/servers'), /^ACTIVE$/i),
	vpnNetwork: inList((c) => `/api/v1/waygate/servers/${parent(c)}/networks`, /^ACTIVE$/i),
	clusterApp: simple((c) => `/api/v1/k3s/clusters/${parent(c)}/applications/${enc(c.target.id)}`, /^READY$/),
	imageBuild: build('/api/v1/admin/libraries/builds'),
	imageImport: build('/api/v1/admin/libraries/imports'),
	adminConsume: simple(own('admin/libraries/consumes'), /^active$/i),
	catalogConsume, hubInstance,
	hubBuild: build(`${HUB}/image-jobs`),
	gpuVolume, gpuSharedVolume, gpuSharedNode, gpuLoan, gpuResize, gpuRemoval, gpuSoftware, gpuVpn,
} satisfies Record<string, Reader>;
export type ReaderName = keyof typeof READERS;

/** Asks the provider once. Null and any error other than "not there" mean that the state cannot be read. */
export async function readState(name: ReaderName, context: ReadContext): Promise<Observation | null> {
	const observation = await READERS[name](context);
	// The application reader answers its state in `state`; every other one in `status`.
	return observation;
}
