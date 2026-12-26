import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/gpu-operations';
import type { GpuOperation } from '$lib/stores/gpuOperations.svelte';

vi.mock('$lib/api/client', () => ({ api: { get: vi.fn() }, getBaseUrl: () => 'http://localhost:8000' }));

const operation = (values: Partial<GpuOperation> = {}): GpuOperation => ({
	id: 'one', kind: 'link', name: 'rack-07', startedAt: 0, step: 'queued', state: 'running', code: null, readable: true,
	finishedAt: null, residentId: 'one', instanceId: null, startsAt: null, command: null, vpnRequired: false, ...values,
});
const load = () => import('../gpuOperationView');

beforeEach(() => { vi.resetModules(); sessionStorage.clear(); });
afterEach(() => sessionStorage.clear());

describe('texts of an operation', () => {
	it('tells an added external server from a linked instance, also after the page was loaded again', async () => {
		const { noteExternalServer, operationView } = await load();
		noteExternalServer('one');
		expect(operationView(operation(), 0).title).toBe(t('dock.title.external'));
		expect(operationView(operation({ id: 'two' }), 0).title).toBe(t('dock.title.link'));
		vi.resetModules();
		const again = await load();
		expect(again.operationView(operation({ state: 'done', step: 'ready', finishedAt: 1 }), 0)).toMatchObject({
			title: t('dock.title.external'), headline: t('dock.external.ready'),
		});
		expect(again.operationView(operation({ state: 'gone', finishedAt: 1 }), 0).headline).toBe(t('dock.external.gone'));
	});

	it('does not wait for a creation when nothing is created', async () => {
		const { operationView } = await load();
		expect(operationView(operation(), 0).headline).toBe(t('step.received'));
		expect(operationView(operation({ kind: 'create' }), 0).headline).toBe(t('step.queued'));
	});

	it('ignores broken tab storage', async () => {
		sessionStorage.setItem('afterglow_gpu_external_operations_v1', '{broken');
		const { operationSubject } = await load();
		expect(operationSubject(operation())).toBe('link');
	});
});
