import type { RunActivityItem } from '$lib/api/chatRunReducer';

export type ImageGenerationState = {
	callId: string;
	phase: 'queued' | 'running' | 'failed' | 'canceled';
	/** width / height of the requested size, when the call names one. */
	ratio?: number;
	/** Why it failed, when the journal says. */
	reason?: { message?: string; code?: string };
};

/**
 * Unfinished or unsuccessful built-in `generate_image` calls, derived only from journal events.
 * Success is shown by the image itself; a pending or denied approval is not generation.
 * `active` is the live follower: without it (and without a terminal event) the outcome is unknown.
 */
export function imageGenerationStates(items: RunActivityItem[], active: boolean): ImageGenerationState[] {
	const terminal = items.find((item) => item.kind === 'terminal');
	const approvals = items.filter((item) => item.kind === 'approval');
	const tools = items.filter((item): item is Extract<RunActivityItem, { kind: 'tool' }> => item.kind === 'tool' && item.name === 'generate_image');
	const denied = new Set(approvals.filter((item) => item.decision === 'deny').map((item) => item.callId));
	const started = new Set(tools.map((item) => item.callId));
	const why = (code?: string | null): ImageGenerationState['reason'] =>
		terminal?.status === 'failed' && terminal.message ? { message: terminal.message } : code ? { code } : undefined;
	const failure = (callId: string, phase: 'failed' | 'canceled', code?: string | null): ImageGenerationState => {
		const reason = phase === 'failed' ? why(code) : undefined;
		return { callId, phase, ...(reason ? { reason } : {}) };
	};
	const unfinished = (callId: string, live: 'queued' | 'running'): ImageGenerationState[] => {
		if (terminal) return terminal.status === 'completed' ? [] : [failure(callId, terminal.status, terminal.errorCode)];
		return active ? [{ callId, phase: live }] : [];
	};
	const sized = (state: ImageGenerationState, args: Record<string, unknown>): ImageGenerationState => {
		const match = typeof args.size === 'string' ? /^([1-9]\d*)x([1-9]\d*)$/.exec(args.size) : null;
		return match ? { ...state, ratio: Number(match[1]) / Number(match[2]) } : state;
	};
	return [
		// Approved, but the resumed agent has not journaled the call start yet.
		...approvals
			.filter((item) => item.name === 'generate_image' && item.decision === 'approve' && !started.has(item.callId))
			.flatMap((item) => unfinished(item.callId, 'queued')),
		...tools.flatMap((item): ImageGenerationState[] => {
			if (denied.has(item.callId) || item.status === 'completed') return [];
			const states = item.status === 'failed' ? [failure(item.callId, 'failed', item.errorCode)] : unfinished(item.callId, 'running');
			return states.map((state) => sized(state, item.arguments ?? {}));
		})
	];
}

/** Retain factual model lifecycle steps as well as tool/reasoning activity. */
export function visibleActivityItems(items: RunActivityItem[], _active: boolean): RunActivityItem[] {
	return items.toSorted((a, b) => a.seq - b.seq).filter((item) =>
		item.kind !== 'stage' || item.stage !== 'tool_execution' || item.toolName === null ||
		!items.some((candidate) => candidate.kind === 'tool' && candidate.name === item.toolName && candidate.seq > item.seq)
	);
}

/** Only the latest journal stage can still be running; earlier stages are historical. */
export function activityIsRunning(item: RunActivityItem, items: RunActivityItem[], active: boolean): boolean {
	if (!active) return false;
	// Child creation reports admission only, not its current execution phase.
	if (item.kind === 'child') return false;
	if (item.kind === 'approval') return item.decision === null && !items.some((next) => next.kind === 'terminal');
	if (item.kind === 'terminal') return false;
	if (item.kind === 'tool') return item.status === 'running';
	if (item.kind === 'model_fallback') return false;
	if (item.kind === 'reasoning') return item.active;
	if (item.kind === 'context') return item.phase === 'compacting' && !items.some((next) => next.kind === 'context' && next.seq > item.seq);
	return !items.some((next) => next.seq > item.seq);
}
