// The workbench is the default; only user topology also offers the isometric grid.
export type TopologyView = 'workbench' | 'lane' | 'canvas';
export type UserTopologyView = TopologyView | 'grid';

export const TOPOLOGY_VIEW_STORAGE_KEY = 'topology.view.v2';
export const DEFAULT_TOPOLOGY_VIEW: TopologyView = 'workbench';

export function isTopologyView(v: unknown): v is TopologyView {
	return v === 'workbench' || v === 'lane' || v === 'canvas';
}

/** SSR and blocked browser storage use the workbench. Grid is user-only. */
export function readTopologyView(): TopologyView;
export function readTopologyView(allowGrid: true): UserTopologyView;
export function readTopologyView(allowGrid = false): UserTopologyView {
	try {
		const value = typeof localStorage === 'undefined' ? null : localStorage.getItem(TOPOLOGY_VIEW_STORAGE_KEY);
		return isTopologyView(value) || (allowGrid && value === 'grid') ? value : DEFAULT_TOPOLOGY_VIEW;
	} catch {
		return DEFAULT_TOPOLOGY_VIEW;
	}
}

export function writeTopologyView(v: UserTopologyView): void {
	try {
		if (typeof localStorage === 'undefined') return;
		localStorage.setItem(TOPOLOGY_VIEW_STORAGE_KEY, v);
	} catch {
		// 저장 실패는 무시(세션 동안 메모리 상태만 유지)
	}
}
