import type { TableViewState } from '$lib/utils/tableView.svelte';

/** Display-only conditions; never retain rows, credentials or pending operations. */
export interface WaygateViewState {
	servers: TableViewState;
	clients: TableViewState;
	attachments: TableViewState;
	detailTarget: string | null;
}

export function createWaygateViewState(): WaygateViewState {
	const state = $state<WaygateViewState>({
		servers: { sort: null, filters: {} },
		clients: { sort: null, filters: {} },
		attachments: { sort: null, filters: {} },
		detailTarget: null,
	});
	return state;
}
