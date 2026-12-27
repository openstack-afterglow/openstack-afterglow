import { cleanup, render } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import ChatWindow from '../ChatWindow.svelte';
import { createRunViewState, reduceRunEvent, type RunActivityItem } from '$lib/api/chatRunReducer';
import { parseChatRunEvent } from '$lib/api/chatContracts';

afterEach(cleanup);

// The order Lumen journals an approval-gated built-in call in.
const call = { call_id: 'image-1', name: 'generate_image' };
const approvalRequired = ['tool.approval_required', {
	...call, redacted_arguments: { prompt: 'cat' }, preview: [], effect: 'external_mutation',
	destination: null, expires_at: '2099-01-01T00:00:00Z', source: 'builtin', expected_state_revision: null, writer_fence: null
}] as const;
const resolved = (decision: 'approve' | 'deny') => ['tool.approval_resolved', {
	call_id: 'image-1', decision, decided_by_user_id: 'user-1', decided_at: '2026-12-22T00:00:01Z'
}] as const;
const queued = ['run.stage.changed', { stage: 'queued', tool_name: null }] as const;
const started = ['tool.call.started', { ...call, arguments: { prompt: 'cat' }, source: 'builtin', category: '기본 도구' }] as const;
const stage = ['run.stage.changed', { stage: 'tool_execution', tool_name: 'generate_image' }] as const;
const completed = (status: 'completed' | 'failed') => ['tool.call.completed', {
	...call, content: [], status, error_code: status === 'failed' ? 'image_tool_failed' : null, source: 'builtin', category: '기본 도구'
}] as const;
const runEnded = (status: 'failed' | 'canceled') => [`run.${status}`, {
	status, message_id: null, error_code: status, safe_message: 'stopped'
}] as const;

function journal(...events: (readonly [string, object])[]): RunActivityItem[] {
	return events.reduce((state, [type, payload], index) => reduceRunEvent(state, parseChatRunEvent({
		event_id: `run-1:${index + 1}`, run_id: 'run-1', seq: index + 1, type, created_at: '2026-12-22T00:00:00Z', payload
	})), createRunViewState('run-1')).activity;
}

const callbacks = { models: [], onCopy: () => {}, onRegenerate: () => {}, onRetry: () => {}, onFork: () => {}, onSwitchVersion: () => {} };
const props = (activityItems: RunActivityItem[], streaming: boolean) => ({
	...callbacks,
	activePath: [{
		id: 'assistant-1', conversation_id: 'conversation-1', parent_id: null, role: 'assistant' as const,
		content: '', created_at: null, streaming, activityItems
	}]
});
const phases = (container: HTMLElement) => [...container.querySelectorAll('[data-image-progress]')].map((node) => node.getAttribute('data-image-progress'));

it('follows approval, resume, execution and success without a lingering indicator', async () => {
	const view = render(ChatWindow, props(journal(approvalRequired), true));
	expect(phases(view.container)).toEqual([]);
	await view.rerender(props(journal(approvalRequired, resolved('approve'), queued), true));
	expect(phases(view.container)).toEqual(['queued']);
	await view.rerender(props(journal(approvalRequired, resolved('approve'), queued, started, stage), true));
	expect(phases(view.container)).toEqual(['running']);
	const indicator = view.container.querySelector('[data-image-progress]')!;
	expect(indicator.getAttribute('role')).toBe('status');
	expect(indicator.textContent).toContain('이미지를 생성하는 중…');
	expect(indicator.textContent).not.toContain('%');
	expect(indicator.querySelector('.sweep')?.getAttribute('aria-hidden')).toBe('true');
	await view.rerender(props(journal(approvalRequired, resolved('approve'), queued, started, stage, completed('completed')), true));
	expect(phases(view.container)).toEqual([]);
});

it('shows a terminal failure or cancellation without an active indicator, also from stored history', () => {
	for (const [events, phase] of [
		[[started, completed('failed')], 'failed'],
		[[started, runEnded('failed')], 'failed'],
		[[started, runEnded('canceled')], 'canceled'],
		[[approvalRequired, resolved('approve'), runEnded('canceled')], 'canceled']
	] as const) {
		const view = render(ChatWindow, props(journal(...events), false));
		expect(phases(view.container)).toEqual([phase]);
		expect(view.container.querySelector('[data-image-progress] .sweep')).toBeNull();
		view.unmount();
	}
});

it('claims nothing for a denied call or a disconnected follower', () => {
	for (const [events, streaming] of [
		[[approvalRequired, resolved('deny'), started, completed('failed')], true],
		[[started, stage], false]
	] as const) {
		const view = render(ChatWindow, props(journal(...events), streaming));
		expect(phases(view.container)).toEqual([]);
		view.unmount();
	}
});
