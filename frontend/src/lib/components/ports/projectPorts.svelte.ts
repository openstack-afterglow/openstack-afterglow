import { get } from 'svelte/store';
import { auth } from '$lib/stores/auth';
import { api } from '$lib/api/client';
import type { PortInfo } from '$lib/types/networks';

export type ProjectPort = PortInfo & { device_id?: string };

/**
 * 현재 프로젝트의 포트를 네트워크 또는 장치 기준으로 읽는다(기존 `/networks/ports`, 프로젝트 범위 유지).
 * `refreshOn` 이 바뀌면(상세 자동 새로고침) 그려진 포트를 유지한 채 다시 읽는다.
 * 컴포넌트 초기화 중에 호출해야 한다.
 */
export function useProjectPorts(filter: () => { key: 'network_id' | 'device_id'; id: string }, refreshOn: () => unknown) {
	let rows = $state<ProjectPort[]>([]);
	let loaded = $state(false);
	let failed = $state(false);
	let owner = '';
	$effect(() => {
		void refreshOn();
		const { key, id } = filter();
		const { token, projectId } = get(auth);
		const next = `${projectId}:${key}:${id}`;
		if (next !== owner) { owner = next; rows = []; loaded = false; failed = false; }
		if (!token || !projectId) return;
		const abort = new AbortController();
		api.get<ProjectPort[]>(`/api/v1/networks/ports?${new URLSearchParams({ [key]: id })}`, token, projectId, { signal: abort.signal })
			.then((result) => { if (!abort.signal.aborted) { rows = Array.isArray(result) ? result : []; loaded = true; failed = false; } })
			.catch(() => { if (!abort.signal.aborted) failed = true; });
		return () => abort.abort();
	});
	return {
		get rows() { return rows; },
		get loaded() { return loaded; },
		get failed() { return failed; },
	};
}
