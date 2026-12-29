const driverHarness = vi.hoisted(() => {
	const highlight = vi.fn();
	const destroy = vi.fn();
	let options: Record<string, (popover: unknown) => void> = {};
	const driver = vi.fn((config: typeof options) => { options = config; return { highlight, refresh: vi.fn(), destroy, getState: () => ({}) }; });
	return { driver, highlight, destroy, get options() { return options; } };
});
vi.mock('driver.js', () => ({ driver: driverHarness.driver }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(async (url: string) => { window.history.replaceState({}, '', url); }) }));

import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { auth, authReady, exitMockAuth, setLoginAuth } from '$lib/stores/auth';
import { api } from '$lib/api/client';
import * as transport from '$lib/mockup/transport';
import { passStep, readPersistedTour, startTour, stopTour, tourView } from '../engine';
import { isConfirmStep, stepEffect, stepNeeds, TOUR_POLICY } from '../policy';
import { createdKind, readCreated, readStates, removedResource } from '../resources';
import { realRun, recordCreated, runSummary } from '../run';
import { tourTargetId } from '../target.svelte';
import { fillNameFields } from '../naming';
import { getTour, TOUR_IDS } from '../tours';

const rects = HTMLElement.prototype.getClientRects;
const fetchMock = vi.fn();
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'content-type': 'application/json' } });
const shown = () => driverHarness.highlight.mock.calls.at(-1)?.[0].element as string | undefined;
const click = (name: string) => document.querySelector<HTMLElement>(`[data-tour="${name}"]`)!.click();
const wait = (check: () => void) => vi.waitFor(check, { timeout: 7000, interval: 30 });
const reason = () => get(tourView)?.note?.reason;
const LIST = `<button data-tour="keypairs-create-open">+</button><div data-tour="keypairs-create-form"><button data-tour="keypairs-create-submit">ok</button></div><div data-tour="keypairs-list"></div>`;

beforeEach(() => {
	sessionStorage.clear();
	window.history.replaceState({}, '', '/dashboard/compute/keypairs');
	HTMLElement.prototype.getClientRects = function () { return [this.getBoundingClientRect()] as unknown as DOMRectList; };
	exitMockAuth();
	setLoginAuth({ token: 'real-token', userId: 'u1', username: 'kim', projectId: 'p1', projectName: 'lab', roles: ['member'] });
	authReady.set(true);
	fetchMock.mockReset();
	vi.stubGlobal('fetch', fetchMock);
	driverHarness.highlight.mockClear();
	driverHarness.destroy.mockClear();
});

afterEach(() => {
	stopTour();
	runSummary.set(null);
	document.body.innerHTML = '';
	HTMLElement.prototype.getClientRects = rects;
	vi.unstubAllGlobals();
	exitMockAuth();
	authReady.set(false);
});

/** The page's own handler: the person's click sends the request. */
function page(answer: Response) {
	document.body.innerHTML = LIST;
	fetchMock.mockResolvedValue(answer);
	document.querySelector('[data-tour="keypairs-create-submit"]')!.addEventListener('click', () => {
		void api.post('/api/v1/keypairs', { name: 'my-key' }, get(auth).token!, 'p1').then(() => {
			document.body.insertAdjacentHTML('beforeend', '<button data-tour="keypairs-delete">x</button>');
		}).catch(() => {});
	});
}

describe('a tour on real resources', () => {
	it('uses no example data and sends nothing by itself', async () => {
		const mock = vi.spyOn(transport, 'getActiveMockupProfile');
		document.body.innerHTML = LIST;
		expect(await startTour('keypairs')).toBe(true);
		await wait(() => expect(shown()).toBe('[data-tour="keypairs-create-open"]'));
		expect(get(tourView)).toMatchObject({ mode: 'real', note: null });
		expect(fetchMock).not.toHaveBeenCalled();
		expect(mock).not.toHaveBeenCalled();
		await passStep();
		await wait(() => expect(reason()).toBe('noResource'));
		expect(fetchMock).not.toHaveBeenCalled();
	});

	it('follows the created resource, marks its deletion, and points only at it', async () => {
		page(json({ name: 'my-key' }));
		await startTour('keypairs');
		await wait(() => expect(shown()).toContain('create-open'));
		click('keypairs-create-open');
		await wait(() => expect(shown()).toContain('create-form'));
		click('keypairs-create-submit');
		await wait(() => expect(shown()).toBe('[data-tour="keypairs-delete"]'));
		expect(get(realRun)?.resources).toMatchObject([{ kind: 'keypair', id: 'my-key', deleted: false }]);
		fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
		await api.delete('/api/v1/keypairs/my-key', get(auth).token!, 'p1');
		await wait(() => expect(get(realRun)?.resources[0].deleted).toBe(true));
		// A later delete step has nothing of this run to act on.
		const onDelete = vi.fn();
		document.querySelector('[data-tour="keypairs-delete"]')!.addEventListener('click', onDelete);
		click('keypairs-delete');
		expect(onDelete).not.toHaveBeenCalled();
	});

	it('returns to the form when the project refuses, and lists nothing', async () => {
		page(json({ detail: 'quota' }, 403));
		await startTour('keypairs', 1);
		await wait(() => expect(shown()).toContain('create-form'));
		driverHarness.highlight.mockClear();
		click('keypairs-create-submit');
		await wait(() => expect(shown()).toContain('create-form'));
		stopTour();
		expect(get(runSummary)).toBeNull();
	});

	it('explains a missing element at once and goes on when it appears', async () => {
		await startTour('volume', 0);
		await wait(() => expect(reason()).toBe('waiting'));
		document.body.innerHTML = '<div role="alert">Cinder does not answer</div>';
		await wait(() => expect(reason()).toBe('error'));
		document.body.innerHTML = '<button data-tour="volume-create-open">+</button>';
		await wait(() => expect(shown()).toContain('volume-create-open'));
	}, 20000);

	it('survives a reload with its record and never resumes in a confirmation dialog', async () => {
		page(json({ name: 'my-key' }));
		await startTour('keypairs', 1);
		await wait(() => expect(shown()).toContain('create-form'));
		click('keypairs-create-submit');
		await wait(() => expect(shown()).toContain('keypairs-delete'));
		const saved = { tour: sessionStorage.getItem('afterglow_tour')!, run: sessionStorage.getItem('afterglow_tour_run')! };
		expect(readPersistedTour()).toMatchObject({ tourId: 'keypairs', real: true });
		stopTour();
		runSummary.set(null);
		sessionStorage.setItem('afterglow_tour_run', saved.run);
		document.body.insertAdjacentHTML('beforeend', '<button data-tour="confirm-accept">ok</button>');
		await startTour('keypairs', 4, true);
		await wait(() => expect(shown()).toBe('[data-tour="keypairs-delete"]'));
		expect(get(realRun)).toMatchObject({ resumed: true, resources: [{ id: 'my-key' }] });
	});

	it('lists what is left when the person leaves, and ends without a list on a project change', async () => {
		page(json({ name: 'my-key' }));
		await startTour('keypairs', 1);
		await wait(() => expect(shown()).toContain('create-form'));
		click('keypairs-create-submit');
		await wait(() => expect(shown()).toContain('keypairs-delete'));
		stopTour();
		expect(get(runSummary)?.resources).toHaveLength(1);
		runSummary.set(null);
		await startTour('keypairs');
		auth.update((state) => ({ ...state, projectId: 'p2' }));
		expect(get(tourView)).toBeNull();
		expect(get(realRun)).toBeNull();
		expect(get(runSummary)).toBeNull();
		expect(readPersistedTour()).toBeNull();
	});
});

describe('the row a stop or delete mark may sit on', () => {
	const mine = { kind: 'keypair' as const, id: 'mine', name: 'mine', href: '/x', status: null, deleted: false };

	it('is only a resource of this run, never one the page remembers from before or guesses', async () => {
		document.body.innerHTML = LIST;
		expect(tourTargetId('keypair', 'older')).toBe('older');
		await startTour('keypairs');
		expect(tourTargetId('keypair', 'older')).toBeNull();
		recordCreated(mine);
		expect(tourTargetId('keypair', 'older')).toBe('mine');
		expect(tourTargetId('keypair', null)).toBe('mine');
		expect(tourTargetId('volume', 'mine')).toBeNull();
		realRun.update((run) => ({ ...run!, resources: [{ ...mine, deleted: true }] }));
		expect(tourTargetId('keypair', 'mine')).toBeNull();
	});
});

describe('tour policy', () => {
	it('gives every tour a decision, and a reason to every practice-only tour', () => {
		expect(Object.keys(TOUR_POLICY).sort()).toEqual([...TOUR_IDS].sort());
		for (const policy of Object.values(TOUR_POLICY)) expect(policy.real === null).toBe(policy.why !== undefined);
	});

	it('knows the effect of every click that writes', () => {
		for (const id of TOUR_IDS.filter((tour) => TOUR_POLICY[tour].real !== null)) {
			const { steps } = getTour(id)!;
			for (const [index, step] of steps.entries()) {
				const selector = step.advanceOn === 'click' ? step.advanceElement ?? step.element : '';
				if (/submit|-delete"|-delete-confirm|confirm-accept|release|revoke|-stop|wizard-next/.test(selector)) {
					expect(stepEffect(steps, index), `${id} ${index}`).not.toBeNull();
				} else {
					expect(stepEffect(steps, index), `${id} ${index}`).toBeNull();
				}
				if (stepEffect(steps, index) === 'delete' || stepEffect(steps, index) === 'stop') expect(stepNeeds(steps, index), `${id} ${index}`).toBe('live');
				if (selector.includes('confirm')) expect(isConfirmStep(steps, index) || selector.includes('private-key')).toBe(true);
			}
			expect(steps.some((_, index) => stepEffect(steps, index) === 'create'), id).toBe(TOUR_POLICY[id].kind !== undefined);
		}
	});
});

describe('requests of a run', () => {
	it('reads created and removed resources from the API paths', () => {
		expect(createdKind('POST', '/api/v1/instances/async')).toBe('instance');
		expect(createdKind('POST', '/api/v1/volumes/backups')).toBe('volumeBackup');
		expect(createdKind('POST', '/api/v1/gpu-reservations/resident')).toBe('reservation');
		expect(createdKind('POST', '/api/v1/gpu-reservations/keys')).toBeNull();
		expect(createdKind('GET', '/api/v1/volumes')).toBeNull();
		expect(removedResource('DELETE', '/api/v1/volumes/v-1')).toEqual({ kind: 'volume', id: 'v-1' });
		expect(removedResource('POST', '/api/v1/gpu-reservations/r-1/cancel')).toEqual({ kind: 'reservation', id: 'r-1' });
		expect(removedResource('POST', '/api/v1/instances/i-1/stop')).toBeNull();
		expect(readCreated('reservation', null, { reservation_id: 'r-1' })).toMatchObject({ id: 'r-1', name: 'r-1' });
		const booking = { reservation_id: 'r-1', starts_at: '2026-12-26T01:00:00Z', ends_at: '2026-12-26T03:00:00Z' };
		expect(readCreated('reservation', { ...booking, gpu_profile: 'A10', status: 'scheduled' }, booking)!.name).toMatch(/^A10 · .*12.*26/);
		expect(readCreated('reservation', null, booking)!.name).not.toBe('r-1');
		expect([...readStates({ items: [{ id: 'a', status: 'BUILD' }, { id: 'b', status: 'ACTIVE' }] }, new Set(['a']))]).toEqual([['a', 'BUILD']]);
	});
});

describe('names of what a real run creates', () => {
	const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

	it('fills empty and preset name fields with a tutorial- name, once, only during the run', async () => {
		document.body.innerHTML = `${LIST}<input id="empty" data-tour-name><input id="preset" data-tour-name="Lumen" value="Lumen"><input id="typed" data-tour-name value="mine"><input id="other">`;
		const value = (id: string) => (document.getElementById(id) as HTMLInputElement).value;
		await startTour('keypairs');
		const name = get(realRun)!.suggestedName;
		expect(name).toMatch(/^tutorial-[a-z0-9]{4}$/);
		expect([value('empty'), value('preset'), value('typed'), value('other')]).toEqual([name, name, 'mine', '']);
		// Cleared by the person: it stays cleared. A form opened later is filled.
		(document.getElementById('empty') as HTMLInputElement).value = '';
		document.body.insertAdjacentHTML('beforeend', '<input id="later" data-tour-name>');
		await settle();
		expect([value('empty'), value('later')]).toEqual(['', name]);
		stopTour();
		document.body.insertAdjacentHTML('beforeend', '<input id="after" data-tour-name>');
		await settle();
		expect(value('after')).toBe('');
	});

	it('tells the form about the name, so the page state holds it', () => {
		document.body.innerHTML = '<input data-tour-name>';
		const heard = vi.fn();
		document.querySelector('input')!.addEventListener('input', heard);
		fillNameFields('tutorial-abcd')();
		expect(heard).toHaveBeenCalledOnce();
	});
});
