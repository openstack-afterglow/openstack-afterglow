import { ApiError } from '$lib/api/errors';
import type {
	KnownSource, ManagedPackageRequest, PackageInventory, PackageSource, RepositoryAnalysis, SimulationDetail, StoredPlace,
} from '$lib/utils/gpuPackageRequests';
import type { PackageBooking, PackageInstance, PackageOperation, PackageView } from '$lib/utils/gpuPackages';
import { getMockupRevision } from './state';

// Explicit tutorial example data. Nothing here is ever sent to a real server.
const BASE = '/api/v1/gpu-reservations/resident-packages';
const PREFIX = 'gpu_resident_packages_';
const HOUR = 3_600_000;
/** How long an example operation takes, so that its progress can be watched. */
const DURATION = 5000;
const UBUNTU_KEY = 'F6ECB3762474EDA9D21B7022871920D1991BC93C';
const DOCKER_KEY = '9DC858229FC7DD38854AE2D88D81803C0EBFCD88';
const EXAMPLE_KEY = '0123456789ABCDEF0123456789ABCDEF01234567';

export interface ExampleInstance { id: string; name: string; status: string; linked: boolean; bookings: PackageBooking[]; mine: boolean }
interface Operation { id: string; resident: string; kind: PackageOperation['kind']; at: number; names: string[]; repository: boolean; source?: string; request?: string }
interface Store { revision: number; operations: Operation[]; requests: ManagedPackageRequest[]; installed: string[]; added: string[] }

const KNOWN: KnownSource[] = [
	{ id: 'docker', title: 'Docker Engine', owner: 'Docker, Inc.', uri: 'https://download.docker.com/linux/ubuntu', docs: 'https://docs.docker.com/engine/install/ubuntu/' },
	{ id: 'nvidia-container-toolkit', title: 'NVIDIA Container Toolkit', owner: 'NVIDIA Corporation', uri: 'https://nvidia.github.io/libnvidia-container/stable/deb/amd64', docs: '' },
	{ id: 'postgresql', title: 'PostgreSQL', owner: 'PostgreSQL Global Development Group', uri: 'https://apt.postgresql.org/pub/repos/apt', docs: '' },
];
const UPDATES: [string, string, string, boolean][] = [
	['openssl', '3.0.13-0ubuntu3.4', '3.0.13-0ubuntu3.6', true],
	['libssl3t64', '3.0.13-0ubuntu3.4', '3.0.13-0ubuntu3.6', true],
	['curl', '8.5.0-2ubuntu10.5', '8.5.0-2ubuntu10.6', true],
	['docker-ce', '5:28.0.4-1~ubuntu.24.04~noble', '5:28.1.1-1~ubuntu.24.04~noble', false],
	['containerd.io', '1.7.25-1', '1.7.27-1', false],
	['git', '1:2.43.0-1ubuntu7.1', '1:2.43.0-1ubuntu7.2', false],
	['python3.12', '3.12.3-1ubuntu0.4', '3.12.3-1ubuntu0.5', false],
	['nvidia-driver-550-server', '550.144.03-0ubuntu0.24.04.1', '550.163.01-0ubuntu0.24.04.1', false],
];
const LIBRARIES = ['avahi', 'boost', 'cairo', 'dbus', 'expat', 'ffmpeg', 'glib', 'hdf5', 'icu', 'jpeg', 'krb5', 'lapack', 'mpfr', 'numa', 'openblas', 'pcre', 'qt', 'rdma', 'sqlite', 'tiff', 'usb', 'vulkan', 'webp', 'xml', 'yaml', 'zstd'];
/** Hundreds of rows, as a real machine has them. */
const GENERATED = LIBRARIES.flatMap(name => ['', '-dev', '-common', '-utils', '-data', '-tools', '-bin', '-doc'].map(part => `lib${name}${part}`));

let store: Store | null = null;
let now = 0;

function data(): Store {
	if (store?.revision === getMockupRevision()) return store;
	const at = (hours: number) => new Date(now + hours * HOUR).toISOString();
	const ppa: StoredPlace = { kind: 'ppa', address: 'ppa:git-core/ppa', suite: '', parts: [], key_url: '' };
	const row = (over: Partial<ManagedPackageRequest>): ManagedPackageRequest => ({
		id: 'mock-package-request-1', resident_id: 'mock-resident-2', name: 'gpu-lab-2', state: 'requested', packages: ['git-lfs', 'htop'], repository: ppa,
		reason: 'Large model files of the course are kept in Git LFS.', approved_packages: null, decision_note: null, error_code: null, created_at: at(-3), decided_at: null,
		updated_at: at(-3), can_cancel: true, user: 'demo-user', decided_by: null, operation_id: null, booking: { status: 'active', starts_at: at(-1), ends_at: at(4) }, ...over,
	});
	store = {
		revision: getMockupRevision(), operations: [], installed: [], added: ['docker'],
		requests: [
			row({}),
			row({ id: 'mock-package-request-2', user: 'sam', packages: ['tmux'], repository: null, reason: 'Sessions that stay when the connection ends.', created_at: at(-1), updated_at: at(-1), booking: { status: 'scheduled', starts_at: at(6), ends_at: at(9) } }),
			row({ id: 'mock-package-request-3', state: 'installed', packages: ['ffmpeg'], approved_packages: ['ffmpeg'], repository: null, reason: 'Video preprocessing', created_at: at(-50), updated_at: at(-48), decided_at: at(-48), can_cancel: false, decided_by: 'mock-admin', booking: null }),
			row({ id: 'mock-package-request-4', state: 'rejected', packages: ['nvidia-driver-570'], repository: null, reason: 'Newest driver', decision_note: 'The driver is updated for everybody next Monday.', created_at: at(-30), updated_at: at(-28), decided_at: at(-28), can_cancel: false, decided_by: 'mock-admin', booking: null }),
		],
	};
	return store;
}

const hold = (name: string) => name.startsWith('nvidia') ? 'protected' as const : null;

function sources(manager: boolean): PackageSource[] {
	const ubuntu = (uri: string, suites: string[]): PackageSource => ({
		uri, vendor: 'Ubuntu', path: '/etc/apt/sources.list.d/ubuntu.sources', format: 'deb822', enabled: true, public: true, login: false, trusted: false,
		suites: suites.map(name => ({ name, result: 'ok', priority: 500 })), parts: ['main', 'restricted', 'universe', 'multiverse'], architectures: [],
		key_file: '/usr/share/keyrings/ubuntu-archive-keyring.gpg', keys: [{ fingerprint: UBUNTU_KEY, user_ids: ['Ubuntu Archive Automatic Signing Key (2018) <ftpmaster@ubuntu.com>'] }], managed: null,
	});
	const rows: PackageSource[] = [
		ubuntu('http://archive.ubuntu.com/ubuntu/', ['noble', 'noble-updates', 'noble-backports']),
		ubuntu('http://security.ubuntu.com/ubuntu/', ['noble-security']),
		...data().added.map((name): PackageSource => ({
			uri: name === 'docker' ? KNOWN[0].uri : 'https://ppa.launchpadcontent.net/git-core/ppa/ubuntu', vendor: name === 'docker' ? 'Docker' : 'Launchpad PPA',
			path: `/etc/apt/sources.list.d/afterglow-${name}.sources`, format: 'deb822', enabled: true, public: true, login: false, trusted: false,
			suites: [{ name: 'noble', result: 'ok', priority: 100 }], parts: [name === 'docker' ? 'stable' : 'main'], architectures: ['amd64'], key_file: `/etc/apt/keyrings/afterglow-${name}.gpg`,
			keys: [name === 'docker' ? { fingerprint: DOCKER_KEY, user_ids: ['Docker Release (CE deb) <docker@docker.com>'] } : { fingerprint: EXAMPLE_KEY, user_ids: ['Launchpad PPA example'] }],
			managed: { name, intact: true, added_at: new Date(now - 90 * HOUR).toISOString() },
		})),
		{ uri: 'https://apt.lab.internal/tools', vendor: null, path: '/etc/apt/sources.list.d/lab.list', format: 'one-line', enabled: true, public: false, login: true, trusted: false, suites: [{ name: 'noble', result: 'failed', priority: 500 }], parts: ['main'], architectures: [], key_file: '/etc/apt/keyrings/lab.gpg', keys: [], managed: null },
	];
	if (manager) return rows;
	return rows.map(({ path: _path, key_file: _file, managed, ...row }) => row.public ? { ...row, managed: Boolean(managed) } : { private: true, suites: [{ name: '', result: row.suites[0].result }] });
}

function inventory(instance: ExampleInstance, manager: boolean): PackageInventory {
	const updates = UPDATES.map(([name, old, next, security]) => ({
		name, old, new: next, security, hold: hold(name),
		origin: name.startsWith('docker') || name === 'containerd.io' ? 'download.docker.com noble/stable' : `${security ? 'security' : 'archive'}.ubuntu.com noble-${security ? 'security' : 'updates'}/main`,
	}));
	return {
		resident_id: instance.id, name: instance.name, manager, supported: true, checked: true, os: { id: 'ubuntu', version: '24.04' }, kernel: '6.8.0-55-generic', reboot_required: true,
		updated_at: new Date(now - 2 * HOUR).toISOString(), outdated: false, statement: 'security', totals: { pending: updates.length, security: 3, held: 1 },
		installed_total: installed().length, available_total: 71_284, upgradable: updates, held: ['nvidia-driver-550-server'], sources: sources(manager), known_sources: KNOWN,
		messages: manager ? ['W: Failed to fetch https://apt.lab.internal/tools/dists/noble/InRelease  Connection timed out'] : [],
	};
}

const installed = (): [string, string][] => [
	...UPDATES.map(([name, old]): [string, string] => [name, old]), ...data().installed.map((name): [string, string] => [name, '1.0-1']),
	...GENERATED.map((name, index): [string, string] => [name, `${1 + index % 5}.${index % 13}.${index % 7}-${1 + index % 3}ubuntu${index % 4}`]),
].sort(([a], [b]) => a.localeCompare(b)) as [string, string][];

function search(params: URLSearchParams) {
	const own = new Map(installed());
	const available = params.get('list') === 'available';
	const words = (params.get('q') ?? '').toLowerCase().split(/\s+/);
	const names = available ? [...new Set([...own.keys(), 'btop', 'git-lfs', 'htop', 'neovim', 'nvtop', 'tmux', 'ffmpeg'])].sort() : [...own.keys()];
	const found = names.filter(name => words.every(word => name.includes(word)));
	const offset = Number(params.get('offset') ?? 0);
	return {
		items: found.slice(offset, offset + 100).map(name => ({
			name, version: own.get(name) ?? '1.0-1', installed: own.get(name) ?? null, update: UPDATES.find(row => row[0] === name)?.[2] ?? null, held: hold(name) !== null,
		})),
		total: found.length, offset,
	};
}

function analysis(residentId: string, place: { address?: string }, names: string[]): RepositoryAnalysis {
	const address = String(place.address ?? '');
	const docker = address === 'docker';
	const broken = address.startsWith('https:');
	const key = docker ? { fingerprint: DOCKER_KEY, user_ids: ['Docker Release (CE deb) <docker@docker.com>'] } : { fingerprint: EXAMPLE_KEY, user_ids: ['Launchpad PPA example'] };
	return {
		id: `mock-analysis-${names.join('-')}`, cached: false, created_at: new Date(now).toISOString(), kind: docker ? 'known' : broken ? 'https' : 'ppa', address, docs: null, key_url: null,
		title: docker ? 'Docker Engine' : broken ? new URL(address).hostname : 'The Git PPA', owner: docker ? 'Docker, Inc.' : broken ? null : 'Ubuntu Git Maintainers',
		uri: docker ? KNOWN[0].uri : broken ? address : 'https://ppa.launchpadcontent.net/git-core/ppa/ubuntu', suite: 'noble', parts: [docker ? 'stable' : 'main'], known: docker ? 'docker' : null,
		target: { os: 'ubuntu', version: '24.04', codename: 'noble', architecture: 'amd64' }, keys: broken ? [] : [key], expected: { fingerprints: docker ? [DOCKER_KEY] : [] },
		signature: broken ? 'no_key' : 'valid', signer: broken ? null : key.fingerprint, release: { date: new Date(now - 20 * 24 * HOUR).toISOString(), architectures: ['amd64', 'arm64'], origin: 'example' },
		packages: names.map(name => ({
			name, installed: installed().find(row => row[0] === name)?.[1] ?? null,
			versions: name === 'htop' ? [] : [{ version: name === 'git-lfs' ? '3.6.1' : '5:28.1.1-1~ubuntu.24.04~noble', depends: ['git (>= 1:1.8.2)', 'libc6 (>= 2.34)'], size: 8_412_000, description: name === 'git-lfs' ? 'Git Large File Support' : 'Example package' }],
		})),
		package_count: docker ? 412 : 38, replaces: docker ? [] : [{ name: 'git', installed: '1:2.43.0-1ubuntu7.1', version: '1:2.49.0-1ppa1~ubuntu24.04.1' }], replaces_total: docker ? 0 : 1,
		warnings: [
			...(broken ? [{ code: 'signature_no_key', names: [], blocking: true }] : []),
			...(names.includes('htop') ? [{ code: 'package_missing', names: ['htop'], blocking: false }] : []),
		],
		usable: !broken,
	};
}

function operation(row: Operation): SimulationDetail {
	const working = now - row.at < DURATION && row.kind !== 'reboot';
	const plan = row.names.map(name => ({
		step: 'install', action: 'install' as const, name, old: null, new: name === 'git-lfs' ? '3.6.1' : '1.0-1', origin: name === 'git-lfs' && row.repository ? 'ppa.launchpadcontent.net noble/main' : 'archive.ubuntu.com noble/universe',
	}));
	return {
		id: row.id, resident_id: row.resident, kind: row.kind, status: working ? 'working' : 'succeeded', step: 'running', phase: working ? row.kind === 'check' ? 'plan' : 'install' : null,
		error_code: null, cancel_requested: false, request: { update: row.names.length ? 'none' : 'all', packages: row.names, include_gpu: false, removals: [] }, actor: 'mock-admin',
		created_at: new Date(row.at).toISOString(), started_at: new Date(row.at).toISOString(), finished_at: working ? null : new Date(row.at + DURATION).toISOString(),
		report: working ? null : {
			os: { id: 'ubuntu', version: '24.04' }, kernel: '6.8.0-55-generic', totals: { pending: UPDATES.length, security: 3, held: 1, changed: row.kind === 'run' ? plan.length : 0 },
			steps: row.names.length ? { install: { state: row.kind === 'check' ? 'planned' : 'done', code: null } } : {}, warnings: [],
			gpu: { state: 'ok', kernel_version: '550.144.03', library_version: '550.144.03', devices: 1 }, gpu_before: null, reboot_required: true,
		},
		pending: [], changed: row.kind === 'run' && !working ? plan.map(item => ({ action: 'installed' as const, name: item.name, old: null, new: item.new })) : [],
		plan: row.kind === 'check' && !working ? plan : [], removals: [], blocked: [], unknown: [], log: '', digest: working || row.kind !== 'check' ? null : 'e'.repeat(64),
		affects_normal: row.repository ? [{ name: 'git', old: '1:2.43.0-1ubuntu7.1', new: '1:2.49.0-1ppa1~ubuntu24.04.1' }] : null,
		space_kib: { install: { download: 8215, installed: 19_020 } },
	};
}

function start(row: Omit<Operation, 'id' | 'at'>): SimulationDetail {
	const created = { ...row, id: `mock-package-operation-${data().operations.length + 1}`, at: now };
	data().operations.push(created);
	return operation(created);
}

function follow(): void {
	for (const row of data().operations) {
		if (now - row.at < DURATION) continue;
		if (row.kind === 'run') for (const name of row.names) if (!data().installed.includes(name)) data().installed.push(name);
		if (row.kind === 'run' && row.repository && !data().added.includes('ppa-git-core-ppa')) data().added.push('ppa-git-core-ppa');
		const request = data().requests.find(item => item.id === row.request);
		if (row.kind === 'run' && request?.state === 'installing') Object.assign(request, { state: 'installed', updated_at: new Date(now).toISOString() });
	}
}

function view(instances: ExampleInstance[]): PackageView {
	return {
		max_packages: 32,
		instances: instances.map((row): PackageInstance => ({
			resident_id: row.id, name: row.name, gpu_count: 1, status: row.status, blocker: row.linked ? 'account' : row.status === 'ready' ? null : 'not_ready',
			operation: null, reported: null, check_id: null, removals: [], affected: row.bookings,
		})),
	};
}

export function mockGpuPackages(method: string, path: string, params: URLSearchParams, payload: Record<string, unknown>, manager: boolean, instances: ExampleInstance[], at: number): unknown | undefined {
	if (path !== BASE && !path.startsWith(`${BASE}/`)) return undefined;
	now = at;
	follow();
	const names = (Array.isArray(payload.packages) ? payload.packages : []) as string[];
	const managed = (): void => { if (!manager) throw new ApiError(403, 'Default project manager is required'); };
	const [first = '', second = '', third = ''] = path.slice(BASE.length + 1).split('/').map(decodeURIComponent);
	const route = `${method} ${first}`;
	const instance = instances.find(row => row.id === (first === 'instances' ? second : payload.resident_id));
	if (route === 'GET instances') {
		if (!instance || instance.status !== 'ready' || (!manager && !instance.mine)) throw new ApiError(404, `${PREFIX}not_found`);
		return third === 'search' ? search(params) : inventory(instance, manager);
	}
	if (route === 'GET requests' && second === 'mine') return { items: data().requests.filter(row => row.user === 'demo-user'), max_open: 5 };
	if (route === 'POST requests' && !second) {
		if (!instance?.mine) throw new ApiError(403, `${PREFIX}booking_required`);
		const place = payload.repository as { address: string } | null;
		const created: ManagedPackageRequest = {
			id: `mock-package-request-${data().requests.length + 1}`, resident_id: instance.id, name: instance.name, state: 'requested', packages: names,
			repository: place ? { kind: 'ppa', suite: '', parts: [], key_url: '', ...place } : null, reason: String(payload.reason ?? ''), approved_packages: null, decision_note: null, error_code: null,
			created_at: new Date(now).toISOString(), decided_at: null, updated_at: new Date(now).toISOString(), can_cancel: true, user: 'demo-user', decided_by: null, operation_id: null,
			booking: { status: 'active', starts_at: new Date(now - HOUR).toISOString(), ends_at: new Date(now + 4 * HOUR).toISOString() },
		};
		data().requests.unshift(created);
		return created;
	}
	const request = first === 'requests' ? data().requests.find(row => row.id === second) : undefined;
	if (request && method === 'POST' && third === 'cancel') return Object.assign(request, { state: 'cancelled', can_cancel: false, updated_at: new Date(now).toISOString() });
	managed();
	if (request && method === 'POST') {
		const decided = { can_cancel: false, decided_by: 'mock-admin', decided_at: new Date(now).toISOString(), updated_at: new Date(now).toISOString() };
		if (third === 'check') return start({ resident: request.resident_id, kind: 'check', names, repository: Boolean(payload.repository), request: request.id });
		if (third === 'reject') return Object.assign(request, decided, { state: 'rejected', decision_note: String(payload.reason ?? '') });
		const checked = data().operations.find(row => row.id === payload.check_id);
		if (third === 'approve' && checked) {
			Object.assign(request, decided, { state: 'installing', approved_packages: checked.names });
			return start({ ...checked, kind: 'run' });
		}
	}
	if (route === 'GET requests') return { items: data().requests };
	if (route === 'GET ') return view(instances);
	if (route === 'POST analysis') return analysis(String(payload.resident_id), (payload.repository ?? {}) as { address?: string }, names);
	if (route === 'POST check') {
		return { items: (payload.resident_ids as string[]).map(id => ({ resident_id: id, operation: start({ resident: id, kind: 'check', names, repository: Boolean(payload.repository) }), error_code: null })) };
	}
	if (route === 'POST run') {
		return { items: (payload.instances as { resident_id: string; check_id: string }[]).map(({ resident_id: id, check_id: check }) => {
			const checked = data().operations.find(row => row.id === check);
			return { resident_id: id, operation: checked ? start({ ...checked, kind: 'run' }) : null, error_code: checked ? null : `${PREFIX}check_required` };
		}) };
	}
	if (route === 'POST source') {
		data().added = data().added.filter(name => name !== payload.source);
		return start({ resident: String(payload.resident_id), kind: 'check', names: [], repository: false });
	}
	const found = data().operations.find(row => row.id === first);
	if (method === 'GET' && found) return operation(found);
	throw new ApiError(404, `${PREFIX}not_found`);
}
