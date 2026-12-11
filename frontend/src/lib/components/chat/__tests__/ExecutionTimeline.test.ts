import { fireEvent, render, waitFor } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import ExecutionTimeline from '../ExecutionTimeline.svelte';
import type { RunActivityItem } from '$lib/api/chatRunReducer';

it('enters streamed steps and pops live completion without replaying stored history', async () => {
	const running: RunActivityItem = { id: 'context:1', kind: 'context', seq: 1, createdAt: '2026-07-26T00:00:00Z', phase: 'compacting', cause: 'automatic', beforeTokens: 12000, afterTokens: null };
	const done: RunActivityItem = { ...running, id: 'context:2', seq: 2, phase: 'compacted', afterTokens: 7000 };
	const view = render(ExecutionTimeline, { items: [], active: true });
	await view.rerender({ items: [running] });
	expect(view.container.querySelector('li.motion-enter')).toBeTruthy();
	await view.rerender({ items: [running, done] });
	expect(view.container.querySelector('.timeline-check.motion-pop')).toBeTruthy();
	view.unmount();
	const stored = render(ExecutionTimeline, { items: [running, done], active: false });
	expect(stored.container.querySelector('.motion-enter, .motion-pop')).toBeNull();
});

it('shows observed model lifecycle steps alongside tools without inventing reasoning', async () => {
	const { getByText } = render(ExecutionTimeline, {
		active: true,
		items: [
			{
				id: 'stage:1',
				kind: 'stage',
				seq: 1,
				createdAt: '2026-07-26T00:00:00Z',
				stage: 'model_response',
				toolName: null
			},
			{
				id: 'reasoning:0',
				kind: 'reasoning',
				seq: 2,
				createdAt: '2026-07-26T00:00:01Z',
				text: '검색 범위를 정리합니다.',
				active: false
			},
			{
				id: 'stage:2',
				kind: 'stage',
				seq: 3,
				createdAt: '2026-07-26T00:00:02Z',
				stage: 'tool_execution',
				toolName: 'managed_web_search'
			},
			{
				id: 'tool:call-1',
				kind: 'tool',
				seq: 4,
				createdAt: '2026-07-26T00:00:03Z',
				callId: 'call-1',
				name: 'managed_web_search',
				source: 'managed',
				category: '관리형 도구',
				arguments: { query: 'Afterglow' },
				status: 'completed',
				content: [{ type: 'text', text: '검색 결과' }],
				durationMs: null,
				errorCode: null
			},
			{
				id: 'stage:3',
				kind: 'stage',
				seq: 5,
				createdAt: '2026-07-26T00:00:04Z',
				stage: 'response_writing',
				toolName: null
			}
		]
	});

	expect(getByText('모델 응답 수신')).toBeTruthy();
	expect(getByText('답변 작성')).toBeTruthy();
	await fireEvent.click(getByText('추론 과정'));
	expect(getByText('검색 범위를 정리합니다.')).toBeTruthy();
	await fireEvent.click(getByText('웹 검색'));
	expect(getByText('검색 결과')).toBeTruthy();
});

it('keeps completed execution details closed until each nested disclosure is opened', async () => {
	const { container, getByLabelText, getByText, queryByText } = render(ExecutionTimeline, {
		active: false,
		items: [
			{
				id: 'reasoning:0',
				kind: 'reasoning',
				seq: 1,
				createdAt: '2026-07-26T00:00:00Z',
				text: '도구 범위를 정리합니다.',
				active: false
			},
			{
				id: 'tool:call-1',
				kind: 'tool',
				seq: 2,
				createdAt: '2026-07-26T00:00:01Z',
				callId: 'call-1',
				name: 'mcp__7__search',
				source: 'mcp',
				category: 'MCP · 문서',
				arguments: { query: 'Afterglow' },
				status: 'completed',
				content: [{ type: 'text', text: '검색 결과' }],
				errorCode: null,
				durationMs: 210
			}
		]
	});

	const timeline = container.querySelector('.execution-timeline > summary') as HTMLElement;
	expect((timeline.closest('details') as HTMLDetailsElement).open).toBe(false);
	await fireEvent.click(timeline);
	expect(getByText('MCP · 문서').closest('.tool-category')).toBeTruthy();
	expect(container.querySelector('.tool-category details')).toBeNull();
	const toolButton = container.querySelector('.tool-head') as HTMLButtonElement;
	expect(toolButton.getAttribute('aria-expanded')).toBe('false');
	await fireEvent.click(toolButton);
	expect(getByText('검색 결과')).toBeTruthy();
	await fireEvent.click(getByText('추론 과정'));
	expect(getByText('도구 범위를 정리합니다.')).toBeTruthy();
});


it('renders durable generated files as owned download actions', async () => {
	const { container, getByLabelText, getByText } = render(ExecutionTimeline, {
		active: false,
		items: [
			{
				id: 'tool:call-file',
				kind: 'tool',
				seq: 1,
				createdAt: '2026-07-26T00:00:00Z',
				callId: 'call-file',
				name: 'workspace_report',
				source: 'workspace',
				category: '워크스페이스',
				arguments: {},
				status: 'completed',
				content: [
					{
						type: 'file',
						asset_id: 'asset-1',
						mime_type: 'text/csv',
						name: 'report.csv',
						size_bytes: 2048
					}
				],
				errorCode: null,
				durationMs: 40
			}
		]
	});

	await fireEvent.click(container.querySelector('.execution-timeline > summary') as HTMLElement);
	await fireEvent.click(getByText('워크스페이스'));
	await fireEvent.click(container.querySelector('.tool-head') as HTMLButtonElement);

	const download = getByLabelText('report.csv 다운로드');
	expect(download.textContent).toContain('report.csv');
	expect(download.textContent).toContain('2.0 KB');

	const fetchMock = vi.fn(async () => new Response('name,value\nlatency,12\n', { status: 200 }));
	const createObjectURL = vi.fn((_blob: Blob) => 'blob:report');
	const revokeObjectURL = vi.fn();
	const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
	const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
	Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
	Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
	const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
	vi.stubGlobal('fetch', fetchMock);
	try {
		await fireEvent.click(download);
		await waitFor(() => expect(anchorClick).toHaveBeenCalledOnce());
		expect(fetchMock).toHaveBeenCalledWith(
			expect.stringContaining('/api/v1/chat/assets/asset-1/download'),
			expect.any(Object)
		);
		const generatedBlob = createObjectURL.mock.calls[0]?.[0];
		expect(generatedBlob).toMatchObject({ size: 22, type: 'text/plain;charset=utf-8' });
		expect(revokeObjectURL).toHaveBeenCalledWith('blob:report');
	} finally {
		vi.unstubAllGlobals();
		anchorClick.mockRestore();
		if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
		else Reflect.deleteProperty(URL, 'createObjectURL');
		if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
		else Reflect.deleteProperty(URL, 'revokeObjectURL');
	}
});

it('shows automatic context compaction start and completion activity', () => {
	const { getByText } = render(ExecutionTimeline, {
		active: true,
		items: [
			{
				id: 'context:1',
				kind: 'context',
				seq: 1,
				createdAt: '2026-07-26T00:00:00Z',
				phase: 'compacting',
				cause: 'automatic',
				beforeTokens: 12000,
				afterTokens: null
			},
			{
				id: 'context:2',
				kind: 'context',
				seq: 2,
				createdAt: '2026-07-26T00:00:01Z',
				phase: 'compacted',
				cause: 'automatic',
				beforeTokens: 12000,
				afterTokens: 7000
			}
		]
	});
	expect(getByText('컨텍스트 압축 시작')).toBeTruthy();
	expect(getByText('컨텍스트 자동 압축 완료')).toBeTruthy();
});

it('retains an unfinished recorded context transition without claiming it is still running', () => {
	const { queryByText, getByText, container } = render(ExecutionTimeline, {
		active: false,
		items: [
			{
				id: 'context:1',
				kind: 'context',
				seq: 1,
				createdAt: '2026-07-26T00:00:00Z',
				phase: 'compacting',
				cause: 'automatic',
				beforeTokens: 12000,
				afterTokens: null
			}
		]
	});
	expect(queryByText('컨텍스트 자동 압축 중')).toBeNull();
	expect(getByText('컨텍스트 압축 시작')).toBeTruthy();
	expect(container.querySelector('.live, [role="status"]')).toBeNull();
});
it('shows model fallback with catalog display names', () => {
	const { getByText } = render(ExecutionTimeline, {
		active: false,
		models: [
			{ id: 4, display_name: 'GPT Terra', model_name: 'gpt-terra' },
			{ id: 7, display_name: 'GPT Luna', model_name: 'gpt-luna' }
		],
		items: [{
			id: 'model_fallback:3',
			kind: 'model_fallback',
			seq: 3,
			createdAt: '2026-11-03T00:00:00Z',
			from_model_row_id: 4,
			to_model_row_id: 7,
			reason_code: 'rate_limited'
		}]
	});
	expect(getByText('모델 대체: GPT Terra → GPT Luna (rate_limited)')).toBeTruthy();
});

it('does not turn a started tool without a result into completed or still-running history', () => {
	const { container, getByText, queryByText } = render(ExecutionTimeline, {
		active: false,
		items: [
			{
				id: 'tool:pending', kind: 'tool', seq: 1, createdAt: '2026-11-03T00:00:00Z',
				callId: 'pending', name: 'lookup', source: 'builtin', category: 'Tools',
				arguments: { query: 'recorded' }, status: 'running', content: [], errorCode: null, durationMs: null
			},
			{
				id: 'terminal:2', kind: 'terminal', seq: 2, createdAt: '2026-11-03T00:00:01Z',
				status: 'canceled', errorCode: 'canceled', message: 'recorded cancellation'
			}
		]
	});
	expect(getByText('확인되지 않음')).toBeTruthy();
	expect(queryByText('완료')).toBeNull();
	expect(queryByText('실행 중…')).toBeNull();
	expect(container.querySelector('.running, .live')).toBeNull();
});
