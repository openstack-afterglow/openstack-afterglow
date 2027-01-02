<script lang="ts">
	/**
	 * Lumen 채팅 목업 — 실제 ChatSidebar/ChatWindow/ChatInput/ChatSourcesPanel 을 fixture 로 렌더한다.
	 * 헤더 마크업·스타일은 ChatPanel.svelte 와 앱 레이아웃 헤더를 그대로 옮겼다.
	 */
	import { onMount } from 'svelte';
	import ChatSidebar from '$lib/components/chat/ChatSidebar.svelte';
	import ChatWindow from '$lib/components/chat/ChatWindow.svelte';
	import ChatInput from '$lib/components/chat/ChatInput.svelte';
	import ChatSourcesPanel from '$lib/components/chat/ChatSourcesPanel.svelte';
	import AgentPicker from '$lib/components/chat/AgentPicker.svelte';
	import ModelPickerOverlay from '$lib/components/chat/ModelPickerOverlay.svelte';
	import { quickModels, readRecentModels, rememberRecentModel } from '$lib/api/chatRecentModels';
	import { normalizeEffort } from '$lib/api/chatEffort';
	import type { AvailableModel } from '$lib/api/chatTree';
	import { conversationSources, messageSources, sourceCount } from '$lib/api/chatSourceIndex';
	import { tokenUsageFromMessages } from '$lib/api/chatTokenUsage';
	import type { ChatMessage } from '$lib/api/chatTree';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';
	import { computeMetrics, estimateTokens, type StreamMetrics } from '$lib/api/chatMetrics';
	import { t } from '$lib/i18n/ns/chat-panel';
	import symbol from '../../static/afterglow-symbol.svg?raw';
	import {
		CONVERSATION_ID,
		contextState,
		conversations,
		firstAnswer,
		followUp,
		liveAnswerText,
		liveCitations,
		liveSteps,
		userQuestion,
		workspaces
	} from './fixtures';

	type DisplayMessage = ChatMessage & {
		streaming?: boolean;
		metrics?: StreamMetrics | null;
		activityItems?: RunActivityItem[];
	};

	const baseCaps = { streaming: true, reasoning: true, tool_call: true, web_search: true, web_fetch: true, attachment: true, mcp: true };
	const effortCaps = (values: string[]) => ({ ...baseCaps, reasoning_options: [{ type: 'effort', values }] });
	function row(id: number, model_name: string, display_name: string, provider: string, values: string[] | null, sort_order: number): AvailableModel {
		return {
			id, model_name, display_name, provider, api_provider: provider, provider_id: provider === 'anthropic' ? 1 : 2, provider_type: 'openai',
			provider_sort_order: provider === 'anthropic' ? 0 : 1, sort_order, context_limit: 200000,
			capabilities: values ? effortCaps(values) : { ...baseCaps, reasoning: false }
		} as unknown as AvailableModel;
	}
	const models: AvailableModel[] = [
		row(1, 'claude-sonnet', 'Claude Sonnet', 'anthropic', ['low', 'medium', 'high'], 0),
		row(2, 'claude-opus', 'Claude Opus', 'anthropic', ['low', 'medium', 'high', 'max'], 1),
		row(3, 'claude-haiku', 'Claude Haiku', 'anthropic', null, 2),
		row(4, 'gpt-5', 'GPT-5', 'openai', ['low', 'medium', 'high'], 0),
		row(5, 'gpt-5-mini', 'GPT-5 mini', 'openai', ['low', 'medium', 'high'], 1)
	];
	let selectedModelId = $state(1);
	let modelPickerOpen = $state(false);
	let recentModelIds = $state<number[]>(typeof localStorage === 'undefined' ? [] : readRecentModels(localStorage));
	const selectedModel = $derived(models.find((model) => model.id === selectedModelId) ?? models[0]);
	const modelCaps = $derived(selectedModel.capabilities);
	const composerModels = $derived(quickModels(models, selectedModelId, recentModelIds, () => true));
	function chooseModel(model: AvailableModel) {
		selectedModelId = model.id;
		recentModelIds = rememberRecentModel(typeof localStorage === 'undefined' ? null : localStorage, model.id);
		effort = normalizeEffort(effort, model.capabilities, false);
	}

	let messages = $state<DisplayMessage[]>([userQuestion, firstAnswer, followUp]);
	let streaming = $state(false);
	let agentActivity = $state<{ label: string; startedAt: string } | null>(null);
	let context = $state(contextState(92480));
	let sourcesOpen = $state(false);
	let sourcesMessageId = $state<string | null>(null);
	let sourcesTab = $state<'search' | 'web' | 'documents'>('web');
	// ChatPanel 과 같이 1024px 미만에서는 사이드바를 닫고 시작한다.
	let sidebarOpen = $state(typeof window === 'undefined' || window.matchMedia('(min-width: 1024px)').matches);
	let input = $state('');
	let light = $state(false);
	let effort = $state<string | null>('medium');
	let searchEnabled = $state(true);
	let timers: number[] = [];

	const allSources = $derived(conversationSources(messages));
	const scoped = $derived(sourcesMessageId ? messages.find((message) => message.id === sourcesMessageId) ?? null : null);
	const panelSources = $derived(scoped ? messageSources(scoped) : allSources);
	const tokenUsage = $derived({ ...tokenUsageFromMessages(messages), live: streaming });

	function openMessageSources(messageId: string, tab: 'search' | 'web' | 'documents') {
		if (sourcesOpen && sourcesMessageId === messageId) {
			sourcesOpen = false;
			return;
		}
		sourcesMessageId = messageId;
		sourcesTab = tab;
		sourcesOpen = true;
	}
	function toggleConversationSources() {
		if (sourcesOpen && sourcesMessageId === null) {
			sourcesOpen = false;
			return;
		}
		sourcesMessageId = null;
		sourcesTab = 'web';
		sourcesOpen = true;
	}

	function clearTimers() {
		for (const timer of timers) window.clearTimeout(timer);
		timers = [];
	}

	function replay() {
		clearTimers();
		const startedAt = Date.now();
		const draft: DisplayMessage = {
			id: 'tmp-live', conversation_id: CONVERSATION_ID, role: 'assistant', parent_id: followUp.id, model_name: 'claude-sonnet',
			content: '', created_at: null, streaming: true, activityItems: [], citations: [], token_prompt: 19040, token_completion: 0
		};
		messages = [userQuestion, firstAnswer, followUp, draft];
		streaming = true;
		agentActivity = { label: '요청을 분석하는 중', startedAt: new Date(startedAt).toISOString() };
		const live = () => messages[messages.length - 1];

		liveSteps.forEach((step, index) => {
			timers.push(window.setTimeout(() => {
				const current = live();
				const previous = (current.activityItems ?? []).map((item) => {
					if (item.kind === 'tool' && item.status === 'running') {
						const done = liveSteps.find((candidate) => candidate.item.id === item.id);
						return { ...item, status: 'completed' as const, durationMs: 900 + index * 130, content: [{ type: 'text' as const, text: done?.finish ?? '' }] };
					}
					if (item.kind === 'reasoning') return { ...item, active: false };
					return item;
				});
				current.activityItems = [...previous, step.item];
				agentActivity = { label: step.label, startedAt: new Date(startedAt).toISOString() };
			}, step.at));
		});

		const writeAt = 6200;
		timers.push(window.setTimeout(() => {
			const current = live();
			current.activityItems = (current.activityItems ?? []).map((item) => {
				if (item.kind === 'tool' && item.status === 'running') {
					const done = liveSteps.find((candidate) => candidate.item.id === item.id);
					return { ...item, status: 'completed' as const, durationMs: 940, content: [{ type: 'text' as const, text: done?.finish ?? '' }] };
				}
				return item;
			});
			current.citations = liveCitations;
			agentActivity = { label: '응답을 작성하는 중', startedAt: new Date(startedAt).toISOString() };
			const firstToken = performance.now();
			let position = 0;
			const tickWrite = () => {
				position = Math.min(liveAnswerText.length, position + 5);
				const target = live();
				target.content = liveAnswerText.slice(0, position);
				target.token_completion = estimateTokens(position);
				target.metrics = computeMetrics(estimateTokens(position), firstToken, performance.now(), true);
				if (position < liveAnswerText.length) timers.push(window.setTimeout(tickWrite, 35));
				else finish();
			};
			tickWrite();
		}, writeAt));
	}

	function finish() {
		const current = messages[messages.length - 1];
		current.streaming = false;
		current.id = 'm-ai-2';
		current.created_at = new Date().toISOString();
		current.token_completion = 238;
		current.metrics = current.metrics ? { ...current.metrics, approximate: false, tokens: 238 } : null;
		streaming = false;
		agentActivity = null;
		context = contextState(93720);
	}

	function stop() {
		clearTimers();
		finish();
	}

	function toggleTheme() {
		light = !light;
		document.documentElement.classList.toggle('light', light);
	}

	onMount(() => {
		// 목업은 항상 "읽지 않은 응답이 있는 대화"로 시작한다.
		localStorage.setItem(`afterglow.chat.lastSeen.${CONVERSATION_ID}`, userQuestion.id);
		replay();
		return clearTimers;
	});
</script>

<div class="mockup-root">
	<header class="console-header" aria-label="Afterglow">
		<div class="brand">
			<span class="symbol" aria-hidden="true">{@html symbol}</span>
			<span>Afterglow</span>
			<span class="crumb">/ Lumen</span>
		</div>
		<div class="header-right">
			<span class="mockup-tag">목업 · 가상 데이터</span>
			<button type="button" class="icon-btn" onclick={replay} title="스트리밍 다시 재생" aria-label="스트리밍 다시 재생">
				<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4v6h6M20 20v-6h-6" stroke-linecap="round" stroke-linejoin="round" /><path d="M20 10a8 8 0 0 0-14.9-3M4 14a8 8 0 0 0 14.9 3" stroke-linecap="round" /></svg>
			</button>
			<button type="button" class="icon-btn" onclick={toggleTheme} title={light ? '다크 테마' : '라이트 테마'} aria-label={light ? '다크 테마' : '라이트 테마'}>
				{#if light}
					<svg class="size-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" /></svg>
				{:else}
					<svg class="size-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364-6.364l-.707.707M6.343 17.657l-.707.707M17.657 17.657l-.707-.707M6.343 6.343l-.707-.707M12 7a5 5 0 110 10A5 5 0 0112 7z" /></svg>
				{/if}
			</button>
		</div>
	</header>

	<div class="chat-shell" class:sidebar-closed={!sidebarOpen}>
		<ChatSidebar
			{conversations}
			{workspaces}
			activeConvId={CONVERSATION_ID}
			open={sidebarOpen}
			busy={streaming}
			runningConversationIds={streaming ? new Set([CONVERSATION_ID]) : new Set()}
			onSelect={() => {}}
			onNew={() => {}}
			onDelete={() => {}}
			onAssign={() => {}}
			onAgents={() => {}}
			onWorkspaces={() => {}}
			onOpenWorkspace={() => {}}
			onToggle={() => (sidebarOpen = !sidebarOpen)}
			onNewInWorkspace={() => {}}
			onDeleteWorkspace={() => {}}
			onSearch={async () => []}
			onSettings={() => {}}
		/>
		<nav class="sidebar-rail" aria-label={t('panel.navigation.label')}>
			<button type="button" class="rail-action" onclick={() => (sidebarOpen = true)} title={t('panel.navigation.openSidebar')} aria-label={t('panel.navigation.openSidebar')}>
				<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3.5" y="4" width="17" height="16" rx="2.5" /><path d="M10 4v16" /></svg>
			</button>
		</nav>

		<section class="main">
			<header class="head">
				<div class="head-center">
					<div class="head-controls">
						<AgentPicker agents={[]} activeAgent={null} disabled={streaming} onBind={() => {}} onUnbind={() => {}} onManage={() => {}} onHub={() => {}} />
					</div>
				</div>
				<div class="head-right">
					<button type="button" class="sources-btn" onclick={toggleConversationSources} aria-haspopup="dialog" aria-expanded={sourcesOpen && sourcesMessageId === null} aria-controls="chat-sources-panel" title={t('panel.sources.show')}>
						<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1" stroke-linecap="round" stroke-linejoin="round" /></svg>
						{t('panel.sources.count', { count: sourceCount(allSources) })}
					</button>
				</div>
			</header>

			<div class="chat-workspace">
				<ChatWindow
					activePath={messages}
					{models}
					busy={streaming}
					{agentActivity}
					conversationKey={CONVERSATION_ID}
					onCopy={() => {}}
					onRegenerate={() => {}}
					onRetry={() => {}}
					onFork={() => {}}
					onSwitchVersion={() => {}}
					onOpenSources={openMessageSources}
					sourcesMessageId={sourcesOpen ? sourcesMessageId : null}
				/>
				<div class="composer-anchor">
					<ChatInput
						bind:value={input}
						bind:effort
						bind:searchEnabled
						{streaming}
						{modelCaps}
						modelLabel={selectedModel.display_name}
						quickModels={composerModels}
						{selectedModelId}
						onSelectModel={chooseModel}
						onMoreModels={() => (modelPickerOpen = true)}
						contextState={context}
						hasContextScope
						{tokenUsage}
						availableTools={[{ id: 1, name: 'Afterglow 클라우드' }, { id: 2, name: '코드 인터프리터' }]}
						availableMcp={[{ id: 3, name: 'docs' }]}
						onSend={replay}
						onStop={stop}
					/>
				</div>
			</div>
		</section>
	</div>
</div>

<ModelPickerOverlay
	open={modelPickerOpen}
	{models}
	value={selectedModelId}
	onSelect={chooseModel}
	onClose={() => (modelPickerOpen = false)}
/>

<ChatSourcesPanel
	open={sourcesOpen}
	sources={panelSources}
	scope={scoped ? 'message' : 'conversation'}
	tab={sourcesTab}
	onTabChange={(tab) => (sourcesTab = tab)}
	onShowConversation={() => (sourcesMessageId = null)}
	onClose={() => {
		sourcesOpen = false;
		sourcesMessageId = null;
	}}
/>

<style>
	:global(:root) {
		--app-sidebar-offset: 0rem;
	}
	:global(body) {
		margin: 0;
		background: var(--color-surface-canvas);
	}
	.mockup-root {
		display: flex;
		flex-direction: column;
		height: 100dvh;
	}
	/* 앱 레이아웃 헤더(+layout.svelte console-header)와 같은 높이·선·간격 */
	.console-header {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		flex: 0 0 var(--app-header-height);
		padding: 0 1.5rem;
		border-bottom: 1px solid var(--color-line);
		background: var(--color-surface-base);
	}
	.brand {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		font-size: 15px;
		font-weight: 600;
		letter-spacing: -0.01em;
		color: var(--color-ink-0);
	}
	.symbol :global(svg) {
		display: block;
		width: 24px;
		height: 24px;
	}
	.crumb {
		font-weight: 500;
		color: var(--color-ink-2);
	}
	.header-right {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		margin-left: auto;
	}
	.mockup-tag {
		padding: 0.1rem 0.55rem;
		border: 1px solid var(--color-line);
		border-radius: 999px;
		color: var(--color-ink-2);
		font-size: 0.6875rem;
	}
	.icon-btn {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 2rem;
		height: 2rem;
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
	}
	.icon-btn:hover {
		background: var(--color-surface-sunken);
		color: var(--color-ink-0);
	}
	.icon-btn:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	/* 이하 ChatPanel.svelte 의 shell/header 규칙 사본 */
	.chat-shell {
		display: flex;
		flex: 1;
		min-height: 0;
		width: 100%;
		overflow: hidden;
		background: var(--color-surface-base);
		position: relative;
	}
	.sidebar-rail {
		display: none;
	}
	/* ChatPanel 과 같다: 레일은 데스크톱에서만, 모바일 헤더는 능력 배지를 숨긴다. */
	@media (min-width: 1024px) {
		.chat-shell.sidebar-closed .sidebar-rail {
			display: flex;
			flex: 0 0 3.25rem;
			flex-direction: column;
			align-items: center;
			padding-top: 0.7rem;
			border-right: 1px solid var(--color-line);
			background: var(--color-surface-sunken);
		}
	}
	.rail-action {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 2.35rem;
		height: 2.35rem;
		border: 1px solid transparent;
		border-radius: 0.6rem;
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
	}
	.main {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
		min-height: 0;
	}
	.head {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 0.55rem 1rem;
		min-block-size: 3.75rem;
		padding: 0.7rem 1rem;
		border-bottom: 1px solid var(--color-line);
		background: var(--color-surface-base);
	}
	.head-center {
		display: flex;
		min-width: 0;
	}
	.head-controls {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		min-width: 0;
	}
	.head-right {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		justify-content: flex-end;
	}
	.sources-btn {
		display: inline-flex;
		min-height: 2.75rem;
		align-items: center;
		gap: 0.3rem;
		padding: 0.3rem 0.6rem;
		border-radius: 0.5rem;
		border: 1px solid var(--color-line);
		background: var(--color-surface-raised);
		color: var(--color-ink-2);
		font-size: 0.72rem;
		font-weight: 600;
		cursor: pointer;
		white-space: nowrap;
	}
	.sources-btn:hover,
	.sources-btn[aria-expanded='true'] {
		border-color: var(--color-accent);
		color: var(--color-ink-0);
	}
	.chat-workspace {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-height: 0;
		min-width: 0;
	}
	.chat-workspace :global(.window) {
		width: 100%;
	}
	.chat-workspace :global(.composer) {
		width: min(100%, var(--app-content-max-width));
		margin-inline: auto;
	}
	@media (max-width: 767px) {
		.mockup-tag {
			display: none;
		}
	}
</style>
