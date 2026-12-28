import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';
import { isTracked, reasonWithoutCard, RULES, startedBy } from '../catalog';
import { ACTIONS, RESOURCE_TYPES } from '../types';
import routes from './mutationRoutes.json';

const SOURCE = join(process.cwd(), 'src');
const METHODS: Record<string, string> = {
	post: 'POST', postSse: 'POST', upload: 'POST', uploadWithProgress: 'POST', put: 'PUT', putBlob: 'PUT', putWithProgress: 'PUT', patch: 'PATCH', delete: 'DELETE',
};

/** Requests whose path is put together elsewhere, with every path that they can have. */
const INDIRECT: Record<string, string[]> = JSON.parse(readFileSync(join(SOURCE, 'lib/operations/__tests__/indirectRequests.json'), 'utf8'));

function files(directory: string): string[] {
	return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
		const path = join(directory, entry.name);
		if (entry.isDirectory()) return ['__tests__', '__mocks__', 'mockup'].includes(entry.name) ? [] : files(path);
		return /\.(?:svelte|ts)$/.test(entry.name) && !/\.test\.ts$/.test(entry.name) ? [path] : [];
	});
}
/** The literal that starts at `at`, with each expression as one or, for a choice between texts, several segments. */
function literal(text: string, at: number): string[] {
	const quote = text[at];
	let paths = [''];
	const add = (parts: string[]) => { paths = paths.flatMap((path) => parts.map((part) => path + part)); };
	for (let index = at + 1; index < text.length && text[index] !== quote; index += 1) {
		if (quote !== '`' || text[index] !== '$' || text[index + 1] !== '{') { add([text[index]]); continue; }
		let depth = 1;
		const start = index += 2;
		while (depth) { if (text[index] === '{') depth += 1; else if (text[index] === '}') depth -= 1; index += 1; }
		index -= 1;
		const expression = text.slice(start, index);
		const choice = /\?\s*(['"`])([^'"`]*)\1\s*:\s*(['"`])([^'"`]*)\3$/.exec(expression.trim());
		add(choice ? [choice[2], choice[4]] : ['x']);
	}
	return paths;
}
interface Request { file: string; method: string; paths: string[] | null }
function requests(): Request[] {
	return files(SOURCE).flatMap((path) => {
		const text = readFileSync(path, 'utf8');
		const file = relative(SOURCE, path);
		return [...text.matchAll(/\.(postSse|post|putBlob|putWithProgress|uploadWithProgress|upload|put|patch|delete)(<|\()/g)].flatMap((match): Request[] => {
			let at = match.index + match[0].length;
			if (match[2] === '<') {
				for (let depth = 1; depth && at < text.length; at += 1) {
					if (text[at] === '<') depth += 1;
					else if (text[at] === '>' && text[at - 1] !== '=') depth -= 1;
				}
				if (text[at] !== '(') return [];
				at += 1;
			}
			while (/\s/.test(text[at])) at += 1;
			const method = METHODS[match[1]];
			if ('\'"`'.includes(text[at])) {
				const paths = literal(text, at);
				return paths.some((item) => item.startsWith('/api/')) ? [{ file, method, paths: paths.some((item) => /^\/api\/v1\/(?:images|gpu-reservations)\/x\/x$/.test(item)) ? null : paths }] : /^[x/]/.test(paths[0]) && paths[0].includes('/') ? [{ file, method, paths: null }] : [];
			}
			// A path in a variable: the client and its wrappers take a token as one of the next arguments.
			const call = text.slice(at, at + 400).split(/\n\s*\n/)[0];
			const receiver = /([\w$.()]+)$/.exec(text.slice(Math.max(0, match.index - 60), match.index))?.[1] ?? '';
			return /(?:^|\W)(?:api|request|client)(?:\.withExperience\(\w+(?:\.\w+)?\))?$/.test(receiver) || (/token/i.test(call.split(';')[0]) && !/Map|Set|registry/.test(receiver)) ? [{ file, method, paths: null }] : [];
		});
	});
}
const classified = (method: string, path: string) => isTracked(method, path) || reasonWithoutCard(path) !== null;

describe('coverage: every change has a card or a reason for having none', () => {
	it('decides about every route of the API', () => {
		const open = (routes as string[]).filter((route) => {
			const [method, path] = route.split(' ');
			return !classified(method, path.replace(/\{\w+\}/g, 'x'));
		});
		expect(open).toEqual([]);
	});

	it('decides about every request that the interface sends', () => {
		const direct = requests().flatMap(({ file, method, paths }) => (paths ?? []).map((path) => ({ file, method, path })));
		expect(direct.length).toBeGreaterThan(250);
		expect(direct.filter(({ method, path }) => !classified(method, path)).map(({ file, method, path }) => `${file}: ${method} ${path}`)).toEqual([]);
	});

	it('knows the paths of requests that are put together elsewhere', () => {
		const indirect = [...new Set(requests().filter(({ paths }) => !paths).map(({ file }) => file))].sort();
		expect(indirect).toEqual(Object.keys(INDIRECT).sort());
		const open = Object.entries(INDIRECT).flatMap(([file, list]) => list.filter((route) => {
			const [method, path] = route.split(' ');
			return !classified(method, path);
		}).map((route) => `${file}: ${route}`));
		expect(open).toEqual([]);
	});

	it('uses every resource type and action', () => {
		const types = new Set(RULES.map((rule) => rule.type));
		expect(RESOURCE_TYPES.filter((type) => !types.has(type))).toEqual([]);
		const fixed = new Set(RULES.flatMap((rule) => typeof rule.action === 'string' ? [rule.action] : []));
		expect(ACTIONS.filter((action) => !fixed.has(action))).toEqual(['transfer']);
	});
});

describe('what a request starts', () => {
	const start = (method: string, path: string, body: unknown = undefined, response: unknown = undefined) => startedBy({ method, path: `/api/v1${path}`, body, response });

	it('tracks a native resident deletion without treating a disconnect as deletion', () => {
		const resident = '/gpu-reservations/resident-instances/r1';
		expect(start('POST', `${resident}/delete`)).toEqual(start('DELETE', resident));
		expect(start('POST', `${resident}/delete`)).toMatchObject({ type: 'gpuResident', action: 'delete', outcome: 'gpuRemoval', items: [{ id: 'r1' }] });
		for (const operation of ['disconnect', 'disconnect/abandon']) {
			expect(start('POST', `${resident}/${operation}`)).toBeNull();
			expect(reasonWithoutCard(`/api/v1${resident}/${operation}`)).toContain('resident disconnect status');
		}
	});

	it('follows a new volume until the provider says that it is available', () => {
		expect(start('POST', '/volumes', { name: 'data' }, { id: 'v1', name: 'data', status: 'creating' }))
			.toEqual({ type: 'volume', action: 'create', outcome: 'volume', items: [{ id: 'v1', name: 'data', target: { admin: false } }] });
	});
	it('takes subnets, security groups and key pairs as complete with the answer', () => {
		expect(start('POST', '/networks/n1/subnets', { name: 's' }, { id: 's1' })).toMatchObject({ type: 'subnet', outcome: 'done', items: [{ id: 's1', target: { parent: 'n1' } }] });
		expect(start('POST', '/security-groups', { name: 'web' }, { id: 'g1' })).toMatchObject({ type: 'securityGroup', outcome: 'done' });
		expect(start('POST', '/keypairs', { name: 'k' }, { name: 'k', private_key: 'PRIVATE' })).toEqual({ type: 'keyPair', action: 'create', outcome: 'done', items: [{ id: 'k', name: 'k', target: { admin: false } }] });
	});
	it('never keeps a body or an answer', () => {
		expect(JSON.stringify(start('POST', '/keypairs', { name: 'k' }, { name: 'k', private_key: 'PRIVATE' }))).not.toContain('PRIVATE');
		expect(JSON.stringify(start('POST', '/secrets', { name: 's', payload: 'HIDDEN' }, { id: 'x', name: 's' }))).not.toContain('HIDDEN');
	});
	it('counts only the accepted resources of one request', () => {
		const started = start('POST', '/instances/bulk-action', { action: 'delete', instance_ids: ['a', 'b', 'c'] }, { results: [{ id: 'a', ok: true }, { id: 'b', ok: false, error: 'x' }, { id: 'c', ok: true }] });
		expect(started).toMatchObject({ action: 'delete', outcome: 'instance' });
		expect(started!.items.map((item) => item.id)).toEqual(['a', 'c']);
		expect(start('POST', '/instances/bulk-action', { action: 'stop' }, { results: [{ id: 'a', ok: false }] })).toBeNull();
	});
	it('knows the administrator view and what was asked for', () => {
		expect(start('POST', '/admin/volumes/v1/extend', { new_size: 50 })).toMatchObject({ type: 'volume', action: 'resize', items: [{ id: 'v1', target: { admin: true, want: { size: 50 } } }] });
		expect(start('DELETE', '/instances/i1/volumes/v1')).toMatchObject({ type: 'volume', action: 'detach', items: [{ id: 'v1', target: { want: { server: 'i1' } } }] });
	});
	it('says "accepted" instead of guessing when nothing can be asked again', () => {
		expect(start('POST', '/volumes/backups/b1/restore', {}, {})).toMatchObject({ type: 'volume', action: 'restore', outcome: 'accepted' });
		expect(start('POST', '/database-instances/d1/users', { name: 'app' })).toMatchObject({ outcome: 'accepted', items: [{ id: 'app' }] });
	});
	it('has no card for reads, settings and bookings', () => {
		expect(start('POST', '/gpu-reservations', {}, { reservation_id: 'b' })).toBeNull();
		expect(start('PUT', '/admin/quotas/p1', {})).toBeNull();
		expect(start('POST', '/object-storage/b/objects/a%2Fb.txt/download-token', {})).toBeNull();
	});
	it('keeps the path of an object', () => {
		expect(start('DELETE', '/object-storage/bucket/objects/folder/a%20b.txt')).toMatchObject({ type: 'object', items: [{ id: 'folder/a b.txt', target: { parent: 'bucket' } }] });
	});
});
