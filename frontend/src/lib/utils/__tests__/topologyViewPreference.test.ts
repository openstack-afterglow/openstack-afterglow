import { afterEach, describe, expect, it, vi } from 'vitest';
import { TOPOLOGY_VIEW_STORAGE_KEY, isTopologyView, readTopologyView, writeTopologyView } from '../topologyViewPreference';

afterEach(() => {
	vi.unstubAllGlobals();
	try { localStorage.removeItem(TOPOLOGY_VIEW_STORAGE_KEY); } catch { /* 무시 */ }
});

describe('topologyViewPreference', () => {
	it('기본값은 workbench 이고 저장한 값을 다시 읽는다', () => {
		expect(readTopologyView()).toBe('workbench');
		writeTopologyView('lane');
		expect(readTopologyView()).toBe('lane');
		writeTopologyView('canvas');
		expect(readTopologyView()).toBe('canvas');
	});

	it('remembers the legacy grid only in the user route', () => {
		expect(readTopologyView(true)).toBe('workbench');
		writeTopologyView('grid');
		expect(readTopologyView(true)).toBe('grid');
		expect(readTopologyView()).toBe('workbench');
		writeTopologyView('lane');
		expect(readTopologyView(true)).toBe('lane');
	});

	it('알 수 없는 값은 기본값으로 대체한다', () => {
		localStorage.setItem(TOPOLOGY_VIEW_STORAGE_KEY, 'bogus');
		expect(readTopologyView()).toBe('workbench');
		expect(isTopologyView('lane')).toBe(true);
		expect(isTopologyView('grid')).toBe(false);
		expect(isTopologyView(null)).toBe(false);
	});

	it('localStorage 가 없거나 throw 해도 안전하다(SSR)', () => {
		vi.stubGlobal('localStorage', undefined);
		expect(readTopologyView()).toBe('workbench');
		expect(() => writeTopologyView('lane')).not.toThrow();
		vi.stubGlobal('localStorage', { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } });
		expect(readTopologyView()).toBe('workbench');
		expect(() => writeTopologyView('lane')).not.toThrow();
	});
});
