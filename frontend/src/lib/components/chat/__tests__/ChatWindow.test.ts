import { fireEvent, render } from '@testing-library/svelte';
import { tick } from 'svelte';
import { describe, expect, it, vi } from 'vitest';
import ChatWindow from '../ChatWindow.svelte';

const callbacks = {
	onCopy: () => {},
	onRegenerate: () => {},
	onRetry: () => {},
	onFork: () => {},
	onSwitchVersion: () => {}
};

describe('ChatWindow', () => {
	it('shows a source strip below the answer and opens that answer\'s sources', async () => {
		const message = {
			id: 'answer', conversation_id: 'conversation', parent_id: null,
			role: 'assistant' as const, content: '검색으로 확인한 답변입니다.', created_at: null,
			streaming: true,
			citations: [
				{ source_kind: 'web', url: 'https://docs.openstack.org/barbican/', title: 'Barbican 가이드' },
				{ source_kind: 'web', url: 'javascript:alert(1)', title: '실행 금지' },
				{ source_kind: 'document', document_index: 0, title: '첨부 문서' }
			]
		};
		const onOpenSources = vi.fn();
		const view = render(ChatWindow, { activePath: [message], models: [], onOpenSources, ...callbacks });
		const strip = view.getByRole('button', { name: '이 답변의 출처 보기' });
		expect(strip.textContent).toContain('출처 2개');
		expect(view.getByText(message.content).compareDocumentPosition(strip) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
		expect(view.queryByText('실행 금지')).toBeNull();
		await fireEvent.click(strip);
		expect(onOpenSources).toHaveBeenCalledWith('answer', 'web');
		await view.rerender({ activePath: [{ ...message, streaming: false }], onOpenSources, sourcesMessageId: 'answer' });
		expect(view.getByRole('button', { name: '이 답변의 출처 보기' }).getAttribute('aria-expanded')).toBe('true');
	});

	it('marks messages that arrived after the last seen message with a new divider', async () => {
		localStorage.setItem('afterglow.chat.lastSeen.conversation-u', 'm1');
		const base = { conversation_id: 'conversation-u', parent_id: null, created_at: null };
		const view = render(ChatWindow, {
			activePath: [
				{ ...base, id: 'm1', role: 'user' as const, content: '이전 질문' },
				{ ...base, id: 'm2', role: 'assistant' as const, content: '읽지 않은 답변' }
			],
			models: [],
			conversationKey: 'conversation-u',
			...callbacks
		});
		await tick();
		const divider = view.getByRole('separator', { name: '새로운' });
		expect(divider.compareDocumentPosition(view.getByText('읽지 않은 답변')) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
		expect(divider.compareDocumentPosition(view.getByText('이전 질문')) & Node.DOCUMENT_POSITION_PRECEDING).not.toBe(0);
		localStorage.removeItem('afterglow.chat.lastSeen.conversation-u');
	});

	it('shows manual context compaction as chat-window activity before other run activity', () => {
		const { getByRole, queryByText } = render(ChatWindow, {
			activePath: [],
			models: [],
			manualCompactionActivity: '컨텍스트 압축 중',
			agentActivity: {
				label: '응답을 작성 중',
				startedAt: new Date().toISOString()
			},
			...callbacks
		});

		expect(getByRole('status').textContent).toContain('컨텍스트 압축 중');
		expect(queryByText('응답을 작성 중')).toBeNull();
	});



	it('inserts a Lumen starter prompt through the normal chat input callback', async () => {
		const onStarterPrompt = vi.fn();
		const { getByRole } = render(ChatWindow, {
			activePath: [],
			models: [],
			empty: true,
			starterPrompts: [{ label: '프로젝트 현황', prompt: '현재 프로젝트를 요약해 주세요.' }],
			onStarterPrompt,
			...callbacks
		});

		await fireEvent.click(getByRole('button', { name: '프로젝트 현황' }));

		expect(onStarterPrompt).toHaveBeenCalledWith('현재 프로젝트를 요약해 주세요.');
	});

	it('renders a non-empty conversation without an undefined component error', () => {
		const { getByText } = render(ChatWindow, {
			activePath: [
				{
					id: 'message-1',
					conversation_id: 'conversation-1',
					role: 'user',
					parent_id: null,
					content: '확인할 메시지',
					created_at: '2026-07-23T00:00:00Z'
				}
			],
			models: [],
			...callbacks
		});

		expect(getByText('확인할 메시지')).toBeTruthy();
	});

	it('renders durable tool activity and its execution time inside the final assistant bubble', () => {
		const { container, getByText } = render(ChatWindow, {
			activePath: [
				{
					id: 'user-1',
					conversation_id: 'conversation-1',
					role: 'user',
					parent_id: null,
					content: 'Notion을 검색해 주세요.',
					created_at: '2026-07-28T00:00:00Z'
				},
				{
					id: 'assistant-tool-1',
					conversation_id: 'conversation-1',
					role: 'assistant',
					parent_id: 'user-1',
					content: '',
					parts: [
						{
							type: 'tool_call',
							call_id: 'call-1',
							name: 'mcp__1__notion_search',
							arguments: { query: 'Notion' },
							status: 'completed'
						},
						{
							type: 'tool_result',
							call_id: 'call-1',
							name: 'mcp__1__notion_search',
							content: [{ type: 'text', text: 'found' }],
							is_error: false
						}
					],
					execution: { tool_durations_ms: { 'call-1': 840 } },
					created_at: '2026-07-28T00:00:01Z'
				},
				{
					id: 'assistant-final-1',
					conversation_id: 'conversation-1',
					role: 'assistant',
					parent_id: 'assistant-tool-1',
					content: '검색 결과입니다.',
					created_at: '2026-07-28T00:00:02Z'
				}
			],
			models: [],
			...callbacks
		});

		expect(container.querySelectorAll('article.chat')).toHaveLength(2);
		expect(getByText('MCP: Notion Search')).toBeTruthy();
		expect(getByText('840ms')).toBeTruthy();
		expect(getByText('검색 결과입니다.')).toBeTruthy();
	});

	it('attaches persisted execution activity to the final assistant bubble', async () => {
		const { container, getByLabelText, getByText } = render(ChatWindow, {
			activePath: [
				{
					id: 'user-1',
					conversation_id: 'conversation-1',
					role: 'user',
					parent_id: null,
					content: '문서를 찾아 주세요.',
					created_at: '2026-07-28T00:00:00Z'
				},
				{
					id: 'assistant-final-1',
					conversation_id: 'conversation-1',
					role: 'assistant',
					parent_id: 'user-1',
					content: '검색 결과입니다.',
					execution: {
						activity: [
							{
								id: 'reasoning:1',
								kind: 'reasoning',
								seq: 1,
								createdAt: '2026-07-28T00:00:01Z',
								text: '검색 범위를 정리합니다.',
								active: false
							},
							{
								id: 'tool:call-1',
								kind: 'tool',
								seq: 2,
								createdAt: '2026-07-28T00:00:02Z',
								callId: 'call-1',
								name: 'mcp__1__notion_search',
								source: 'mcp',
								category: 'MCP · Notion',
								arguments: { query: 'Afterglow' },
								status: 'completed',
								content: [{ type: 'text', text: 'found' }],
								errorCode: null,
								durationMs: 840
							}
						]
					},
					created_at: '2026-07-28T00:00:03Z'
				}
			],
			models: [],
			...callbacks
		});

		expect(container.querySelectorAll('article.chat')).toHaveLength(2);
		const summary = getByLabelText('작업 내역 열기');
		expect((summary.closest('details') as HTMLDetailsElement).open).toBe(false);
		await fireEvent.click(summary);
		expect(getByText('MCP · Notion')).toBeTruthy();
		expect(getByText('검색 결과입니다.')).toBeTruthy();
	});

	it('shows a visible retry action for a failed user turn and invokes it', async () => {
		const onRetry = vi.fn();
		const { getByRole, getByText } = render(ChatWindow, {
			activePath: [
				{
					id: 'failed-user-message',
					conversation_id: 'conversation-1',
					role: 'user',
					parent_id: null,
					content: '다시 전송할 메시지',
					execution: { run_id: 'run-failed', status: 'failed', retryable: true },
					created_at: '2026-07-23T00:00:00Z'
				}
			],
			models: [],
			...callbacks,
			onRetry
		});

		expect(getByText('응답 생성에 실패했습니다')).toBeTruthy();
		await fireEvent.click(getByRole('button', { name: '다시 전송' }));
		expect(onRetry).toHaveBeenCalledOnce();
		expect(onRetry).toHaveBeenCalledWith('failed-user-message');
	});

	it('uses start/end chat anatomy with role metadata and a compact corner tail', () => {
		const { container, getByText } = render(ChatWindow, {
			activePath: [
				{
					id: 'message-1',
					conversation_id: 'conversation-1',
					role: 'user',
					parent_id: null,
					content: '배포 상태를 확인해 주세요.',
					created_at: '2026-07-23T00:00:00Z'
				},
				{
					id: 'message-2',
					conversation_id: 'conversation-1',
					role: 'assistant',
					parent_id: 'message-1',
					content: '현재 배포는 정상입니다.',
					model_name: 'afterglow-chat',
					created_at: '2026-07-23T00:01:00Z'
				}
			],
			models: [{ id: 1, provider_id: 1, provider_type: 'openai', provider_sort_order: 0, sort_order: 0, model_name: 'afterglow-chat', display_name: 'Afterglow Chat' }],
			...callbacks
		});

		const chats = container.querySelectorAll('article.chat');
		expect(chats).toHaveLength(2);
		expect(chats[0].classList.contains('chat-end')).toBe(true);
		expect(chats[0].querySelector('.chat-header')).toBeTruthy();
		expect(chats[0].querySelector('.chat-bubble')).toBeTruthy();
		expect(chats[0].querySelector('.chat-footer')).toBeTruthy();
		expect(chats[1].classList.contains('chat-start')).toBe(true);
		expect(chats[1].querySelector('.chat-bubble')).toBeTruthy();
		expect(getByText('나')).toBeTruthy();
		expect(getByText('Afterglow')).toBeTruthy();
		expect(getByText('Afterglow Chat')).toBeTruthy();
	});

	it('shows an explicit follow control after the reader scrolls away from streaming output', async () => {
		const { container, getByRole } = render(ChatWindow, {
			activePath: [],
			models: [],
			busy: true,
			...callbacks
		});
		await tick();
		const scroll = container.querySelector('.scroll') as HTMLDivElement;
		Object.defineProperties(scroll, {
			scrollHeight: { configurable: true, value: 1_000 },
			clientHeight: { configurable: true, value: 100 },
			scrollTop: { configurable: true, value: 0, writable: true }
		});

		await fireEvent.scroll(scroll);
		await tick();

		expect(getByRole('button', { name: '새 응답 따라가기' })).toBeTruthy();
	});

	it('uses explicit bidirectional controls and preserves a visible message anchor', async () => {
		let top = 100;
		const onLoadBefore = vi.fn(async () => { top = 140; });
		const onLoadAfter = vi.fn(async () => {});
		const onLoadFirst = vi.fn(async () => true);
		const onLoadLatest = vi.fn(async () => true);
		const message = {
			id: 'answer', conversation_id: 'conversation', parent_id: null,
			role: 'assistant' as const, content: 'bounded history', created_at: null
		};
		const view = render(ChatWindow, {
			activePath: [message], models: [], hasBefore: true, hasAfter: true,
			onLoadBefore, onLoadAfter, onLoadFirst, onLoadLatest, ...callbacks
		});
		const scroll = view.container.querySelector('.scroll') as HTMLDivElement;
		const anchor = view.container.querySelector('[data-history-message-id="answer"]') as HTMLDivElement;
		Object.defineProperty(scroll, 'scrollTop', { configurable: true, value: 50, writable: true });
		vi.spyOn(scroll, 'getBoundingClientRect').mockReturnValue({ top: 0 } as DOMRect);
		vi.spyOn(anchor, 'getBoundingClientRect').mockImplementation(() => ({ top, bottom: top + 20 } as DOMRect));

		expect(view.getByRole('button', { name: '처음' })).toBeTruthy();
		expect(view.getByRole('button', { name: '최신' })).toBeTruthy();
		await fireEvent.scroll(scroll);
		expect(onLoadBefore).not.toHaveBeenCalled();

		const beforeNavigation = scroll.scrollTop;
		await fireEvent.click(view.getByRole('button', { name: '이전' }));
		expect(onLoadBefore).toHaveBeenCalledOnce();
		expect(scroll.scrollTop).toBe(beforeNavigation + 40);
	});

	it('shows a latest-window action when a run completes off-window', () => {
		const message = {
			id: 'answer', conversation_id: 'conversation', parent_id: null,
			role: 'assistant' as const, content: 'old window', created_at: null
		};
		const view = render(ChatWindow, {
			activePath: [message], models: [], hasAfter: true, newHistoryActivity: true,
			onLoadLatest: vi.fn(async () => true), onLoadFirst: vi.fn(async () => true), ...callbacks
		});
		expect(view.getByText('새 응답이 도착했습니다.')).toBeTruthy();
		expect(view.getByRole('button', { name: '최신 응답 보기' })).toBeTruthy();
	});
});
