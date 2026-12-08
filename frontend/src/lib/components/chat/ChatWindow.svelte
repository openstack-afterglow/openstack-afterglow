<script lang="ts">
	import { tick } from 'svelte';
	import { t } from '$lib/i18n/ns/chat-panel';
	import ChatMessage from './ChatMessage.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { type AvailableModel, type ChatMessage as ChatMsg } from '$lib/api/chatTree';
	import { projectMessagesForDisplay } from '$lib/api/chatTree';
	import { formatMetrics, type StreamMetrics } from '$lib/api/chatMetrics';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { toolActivityFromCanonicalParts, type ToolActivityItem } from '$lib/api/chatToolActivity';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';

	type DisplayMessage = ChatMsg & {
		streaming?: boolean;
		metrics?: StreamMetrics | null;
		toolItems?: ToolActivityItem[];
		reasoning?: string | null;
		activityItems?: RunActivityItem[];
	};

	type AgentActivity = {
		label: string;
		startedAt: string;
	};
	type StarterPrompt = {
		label: string;
		prompt: string;
	};

	interface Props {
		activePath: DisplayMessage[];
		models: AvailableModel[];
		busy?: boolean;
		loading?: boolean;
		modelLocked?: boolean;
		/** 메시지 id → 생성 속도 계측(런타임, 미저장). 낙관적 draft 는 message.metrics 로 직접 전달. */
		metricsById?: Map<string, StreamMetrics>;
		toolActivity?: string | null;
		agentActivity?: AgentActivity | null;
		manualCompactionActivity?: string | null;
		error?: string | null;
		empty?: boolean;
		starterPrompts?: readonly StarterPrompt[];
		onStarterPrompt?: (prompt: string) => void;
		conversationKey?: string;
		hasBefore?: boolean;
		hasAfter?: boolean;
		loadingHistory?: boolean;
		newHistoryActivity?: boolean;
		onLoadBefore?: () => Promise<void>;
		onLoadAfter?: () => Promise<void>;
		onLoadFirst?: () => Promise<boolean>;
		onLoadLatest?: () => Promise<boolean>;
		onCopy: (text: string) => void;
		onRegenerate: (messageId: string, modelName: string) => void;
		onRetry: (messageId: string) => void;
		onFork: (messageId: string) => void;
		onSwitchVersion: (messageId: string, direction: -1 | 1) => void;
		/** 메시지 하단 출처 스트립 → 우측 출처 패널(해당 답변 범위). */
		onOpenSources?: (messageId: string, tab: 'search' | 'web' | 'documents') => void;
		/** 출처 패널이 보여주는 답변 id(대화 전체면 null). */
		sourcesMessageId?: string | null;
	}
	let {
		activePath,
		models,
		busy = false,
		loading = false,
		modelLocked = false,
		metricsById = new Map<string, StreamMetrics>(),
		toolActivity = null,
		agentActivity = null,
		manualCompactionActivity = null,
		error = null,
		empty = false,
		starterPrompts = [],
		onStarterPrompt,
		conversationKey = '',
		hasBefore = false,
		hasAfter = false,
		loadingHistory = false,
		newHistoryActivity = false,
		onLoadBefore,
		onLoadAfter,
		onLoadFirst,
		onOpenSources,
		sourcesMessageId = null,
		onLoadLatest,
		onCopy,
		onRegenerate,
		onRetry,
		onFork,
		onSwitchVersion
	}: Props = $props();

	let scrollEl = $state<HTMLDivElement | null>(null);
	let followingLatest = $state(true);
	let navigatingHistory = $state(false);
	let activityNow = $state(Date.now());
	let scrollAfterTickPending = false;

	$effect(() => {
		if (!agentActivity) return;
		activityNow = Date.now();
		const interval = window.setInterval(() => (activityNow = Date.now()), 1_000);
		return () => window.clearInterval(interval);
	});

	function activityElapsed(startedAt: string): string {
		const elapsedSeconds = Math.max(0, Math.floor((activityNow - Date.parse(startedAt)) / 1_000));
		const minutes = Math.floor(elapsedSeconds / 60);
		const seconds = elapsedSeconds % 60;
		return minutes ? t('window.elapsedMinutesSeconds', { minutes, seconds }) : t('window.elapsedSeconds', { seconds });
	}

	function restoredToolItems(message: DisplayMessage): ToolActivityItem[] {
		const toolItems = message.tool_items?.length
			? message.tool_items
			: message.toolItems?.length
				? message.toolItems
				: toolActivityFromCanonicalParts(message.parts);
		const skills =
			message.execution?.skills ??
			(message.execution?.skill_ids ?? []).map((id) => ({ id, name: t('window.skillFallback', { id }) }));
		return [
			...toolItems,
			...skills.map((skill) => ({
				id: `skill:${skill.id}`,
				name: skill.name,
				args: null,
				result: t('window.skillApplied'),
				running: false
			}))
		];
	}


	function modelDisplay(name: string | null | undefined): string | null {
		if (!name) return null;
		return models.find((m) => m.model_name === name)?.display_name ?? name;
	}

	const displayedPath = $derived<DisplayMessage[]>(projectMessagesForDisplay(activePath) as DisplayMessage[]);

	// ── 읽지 않은 변경 표시 ──────────────────────────────────────────────
	// 대화별 "마지막으로 본 메시지"를 브라우저에 기억하고, 다시 열거나 탭으로 돌아왔을 때
	// 그 뒤에 도착한 첫 메시지 위에 "새로운" 구분선을 그린다.
	const LAST_SEEN_PREFIX = 'afterglow.chat.lastSeen.';
	let pageVisible = $state(typeof document === 'undefined' ? true : document.visibilityState !== 'hidden');
	let unreadAnchorId = $state<string | null>(null);
	let seenId = $state<string | null>(null);
	let unreadResolvedFor = '';
	let hiddenSeenId: string | null = null;

	function isPersisted(message: DisplayMessage): boolean {
		return !message.streaming && !message.id.startsWith('tmp-');
	}
	function readLastSeen(key: string): string | null {
		try {
			return localStorage.getItem(LAST_SEEN_PREFIX + key);
		} catch {
			return null;
		}
	}
	function writeLastSeen(key: string, id: string) {
		try {
			localStorage.setItem(LAST_SEEN_PREFIX + key, id);
		} catch {
			/* storage 차단 시 세션 안에서만 추적 */
		}
	}
	function firstAfter(id: string | null): string | null {
		if (!id) return null;
		const index = displayedPath.findIndex((message) => message.id === id);
		return index >= 0 && index < displayedPath.length - 1 ? displayedPath[index + 1].id : null;
	}

	$effect(() => {
		const onVisibility = () => {
			const visible = document.visibilityState !== 'hidden';
			if (!visible) hiddenSeenId = seenId;
			else if (hiddenSeenId && hiddenSeenId !== latestPersistedId) unreadAnchorId = firstAfter(hiddenSeenId);
			pageVisible = visible;
		};
		document.addEventListener('visibilitychange', onVisibility);
		return () => document.removeEventListener('visibilitychange', onVisibility);
	});

	const latestPersistedId = $derived(displayedPath.findLast((message) => isPersisted(message))?.id ?? null);

	$effect(() => {
		const key = conversationKey;
		if (!key || loading || displayedPath.length === 0 || unreadResolvedFor === key) return;
		unreadResolvedFor = key;
		const stored = readLastSeen(key);
		seenId = stored;
		unreadAnchorId = firstAfter(stored);
	});
	$effect(() => {
		if (!conversationKey) {
			unreadResolvedFor = '';
			unreadAnchorId = null;
			seenId = null;
		}
	});
	// 맨 아래를 보고 있고 탭이 보이는 동안 도착한 메시지는 "본 것"으로 기록한다.
	$effect(() => {
		const key = conversationKey;
		const latest = latestPersistedId;
		if (!key || !latest || !followingLatest || !pageVisible || unreadResolvedFor !== key) return;
		seenId = latest;
		writeLastSeen(key, latest);
	});
	/** 스크롤을 올려 읽는 동안 새로 도착한 메시지 수. */
	const unseenCount = $derived.by(() => {
		if (followingLatest || !seenId) return 0;
		const index = displayedPath.findIndex((message) => message.id === seenId);
		return index < 0 ? 0 : displayedPath.slice(index + 1).filter((message) => message.role !== 'user').length;
	});

	// ── 스트리밍 진행 상태 ──────────────────────────────────────────────
	const liveMessage = $derived(displayedPath.findLast((message) => message.streaming) ?? null);
	const liveStatus = $derived.by(() => {
		if (!liveMessage) return null;
		const tools = (liveMessage.activityItems ?? []).filter((item) => item.kind === 'tool');
		const toolTotal = tools.length || (liveMessage.toolItems?.length ?? 0);
		const toolDone = tools.length
			? tools.filter((item) => item.kind === 'tool' && item.status !== 'running').length
			: (liveMessage.toolItems ?? []).filter((item) => !item.running).length;
		const output = typeof liveMessage.token_completion === 'number' ? liveMessage.token_completion : null;
		const metrics = formatMetrics(liveMessage.metrics ?? null);
		return { toolTotal, toolDone, output, metrics, writing: liveMessage.content.length > 0 };
	});
	const tokenFormat = $derived(new Intl.NumberFormat(intlLocale()));

	function scrollToLatest() {
		const el = scrollEl;
		if (!el) return;
		el.scrollTop = el.scrollHeight;
		followingLatest = true;
	}
	function scheduleScrollToLatest() {
		if (scrollAfterTickPending) return;
		scrollAfterTickPending = true;
		void tick().then(() => {
			scrollAfterTickPending = false;
			if (followingLatest) scrollToLatest();
		});
	}

	function viewportAnchor(): { id: string; top: number } | null {
		const container = scrollEl;
		if (!container) return null;
		const viewportTop = container.getBoundingClientRect().top;
		for (const element of container.querySelectorAll<HTMLElement>('[data-history-message-id]')) {
			const rect = element.getBoundingClientRect();
			if (rect.bottom >= viewportTop) return { id: element.dataset.historyMessageId ?? '', top: rect.top };
		}
		return null;
	}

	async function moveHistory(direction: 'before' | 'after') {
		const loader = direction === 'before' ? onLoadBefore : onLoadAfter;
		if (!loader || navigatingHistory || loadingHistory) return;
		const anchor = viewportAnchor();
		navigatingHistory = true;
		try {
			await loader();
			await tick();
			if (!anchor || !scrollEl) return;
			const retained = Array.from(scrollEl.querySelectorAll<HTMLElement>('[data-history-message-id]'))
				.find((element) => element.dataset.historyMessageId === anchor.id);
			if (retained) scrollEl.scrollTop += retained.getBoundingClientRect().top - anchor.top;
		} finally {
			navigatingHistory = false;
		}
	}

	async function jumpHistory(anchor: 'first' | 'latest') {
		const loader = anchor === 'first' ? onLoadFirst : onLoadLatest;
		if (!loader || navigatingHistory || loadingHistory) return;
		navigatingHistory = true;
		try {
			const loaded = await loader();
			await tick();
			if (!loaded || !scrollEl) return;
			if (anchor === 'latest') scrollToLatest();
			else {
				scrollEl.scrollTop = 0;
				followingLatest = !hasAfter;
			}
		} finally {
			navigatingHistory = false;
		}
	}

	function onScroll() {
		const el = scrollEl;
		if (!el) return;
		followingLatest = el.scrollHeight - el.clientHeight - el.scrollTop <= 64;
	}
	$effect(() => {
		void conversationKey;
		followingLatest = true;
		scheduleScrollToLatest();
	});

	// Incoming stream deltas must not steal the reader's position after they scroll away.
	$effect(() => {
		void displayedPath.length;
		const last = displayedPath[displayedPath.length - 1];
		if (last) {
			void last.content;
			void last.toolItems;
		}
		if (followingLatest) scheduleScrollToLatest();
	});

	$effect(() => {
		void manualCompactionActivity;
		if (followingLatest) scheduleScrollToLatest();
	});
</script>

<div class="window">
	{#if loading}
		<div class="load-bar" role="status" aria-label={t('window.loading')}><span></span></div>
	{/if}
	<div class="scroll" bind:this={scrollEl} onscroll={onScroll}>
		{#if empty}
			<div class="welcome">
				<div class="welcome-mark">
					<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M21 11.5a8.38 8.38 0 0 1-8.5 8.5 8.5 8.5 0 0 1-3.8-.9L3 21l1.9-5.7A8.5 8.5 0 0 1 12.5 3 8.38 8.38 0 0 1 21 11.5z" stroke-linecap="round" stroke-linejoin="round" /></svg>
				</div>
				<h2>{t('window.welcomeTitle')}</h2>
				<p>{t('window.welcomeDescription')}</p>
				{#if starterPrompts.length}
					<div class="starter-prompts" aria-label={t('window.starterSuggestions')}>
						{#each starterPrompts as starter (starter.label)}
							<Button variant="outline" size="xs" onclick={() => onStarterPrompt?.(starter.prompt)}>
								{starter.label}
							</Button>
						{/each}
					</div>
				{/if}
			</div>
		{:else}
			<div class="stream">
				{#if onLoadFirst && onLoadLatest}
					<nav class="history-nav" aria-label={t('window.historyNavigation')}>
						<Button variant="ghost" size="xs" onclick={() => jumpHistory('first')} disabled={!hasBefore || navigatingHistory || loadingHistory}>{t('window.first')}</Button>
						<Button variant="ghost" size="xs" onclick={() => moveHistory('before')} disabled={!hasBefore || navigatingHistory || loadingHistory}>{t('window.previous')}</Button>
						<Button variant="ghost" size="xs" onclick={() => moveHistory('after')} disabled={!hasAfter || navigatingHistory || loadingHistory}>{t('window.next')}</Button>
						<Button variant="ghost" size="xs" onclick={() => jumpHistory('latest')} disabled={!hasAfter || navigatingHistory || loadingHistory}>{t('window.latest')}</Button>
					</nav>
				{/if}
				{#if loadingHistory}
					<div class="history-loading" role="status">{t('window.historyLoading')}</div>
				{/if}
				{#if newHistoryActivity}
					<div class="history-activity" role="status">
						<span>{t('window.newResponse')}</span>
						<Button variant="accent" size="xs" onclick={() => jumpHistory('latest')}>{t('window.viewLatestResponse')}</Button>
					</div>
				{/if}
				{#each displayedPath as msg (msg.id)}
					{#if msg.id === unreadAnchorId}
						<div class="unread-divider" role="separator" aria-label={t('window.unreadDivider')}>
							<span>{t('window.unreadDivider')}</span>
						</div>
					{/if}
					<div data-history-message-id={msg.id}>
						<ChatMessage
							message={msg}
							{models}
							{busy}
							{modelLocked}
							metrics={msg.metrics ?? metricsById.get(msg.id) ?? null}
							toolItems={restoredToolItems(msg)}
							reasoning={msg.reasoning ?? ''}
							activityItems={msg.activityItems ?? msg.execution?.activity ?? []}
							hasPreviousVersion={msg.branch?.previous_id !== null && msg.branch?.previous_id !== undefined}
							hasNextVersion={msg.branch?.next_id !== null && msg.branch?.next_id !== undefined}
							modelDisplayName={modelDisplay(msg.model_name)}
							sourcesExpanded={sourcesMessageId === msg.id}
							onOpenSources={onOpenSources ? (tab) => onOpenSources(msg.id, tab) : undefined}
							{onCopy}
							onRegenerate={(model) => onRegenerate(msg.id, model)}
							onRetry={() => onRetry(msg.id)}
							onFork={() => onFork(msg.id)}
							onPrevVersion={() => onSwitchVersion(msg.id, -1)}
							onNextVersion={() => onSwitchVersion(msg.id, 1)}
						/>
					</div>
				{/each}
				{#if manualCompactionActivity}
					<div class="context-activity" role="status" aria-live="polite" aria-atomic="true">
						<span class="spinner"></span>
						<span>{manualCompactionActivity}</span>
					</div>
				{:else if agentActivity}
					<div class="agent-activity" role="status" aria-live="polite" aria-atomic="true">
						<span class="spinner"></span>
						<span>{agentActivity.label}</span>
						<span class="activity-elapsed" aria-hidden="true">· {activityElapsed(agentActivity.startedAt)}</span>
						{#if liveStatus}
							<span class="live-facts" aria-hidden="true">
								{#if liveStatus.toolTotal > 0}<span>{t('window.liveTools', { done: liveStatus.toolDone, total: liveStatus.toolTotal })}</span>{/if}
								{#if liveStatus.output !== null}<span>{t('window.liveOutputTokens', { tokens: tokenFormat.format(liveStatus.output) })}</span>{/if}
								{#if liveStatus.metrics}<span>{liveStatus.metrics}</span>{/if}
							</span>
						{/if}
					</div>
				{:else if toolActivity}
					<div class="tool-activity" role="status" aria-live="polite">
						<span class="spinner"></span>
						{t('window.toolInProgress', { tool: toolActivity })}
					</div>
				{/if}
			</div>
		{/if}
	</div>

	{#if !empty && !followingLatest}
		<div class="latest-control">
			<Button variant="accent" size="sm" onclick={() => hasAfter ? jumpHistory('latest') : scrollToLatest()}>
				{hasAfter ? t('window.goToLatestHistory') : unseenCount > 0 ? t('window.newMessages', { count: unseenCount }) : busy ? t('window.followResponse') : t('window.goToLatestMessage')}
			</Button>
		</div>
	{/if}

	{#if error}
		<div class="error-bar" role="alert">{error}</div>
	{/if}
</div>

<style>
	.window {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-height: 0;
		min-width: 0;
		position: relative;
	}
	.load-bar {
		position: absolute;
		top: 0;
		left: 0;
		right: 0;
		height: 2px;
		overflow: hidden;
		background: color-mix(in oklab, var(--color-accent) 20%, transparent);
		z-index: 5;
	}
	.load-bar span {
		display: block;
		width: 40%;
		height: 100%;
		background: var(--color-accent);
		animation: indeterminate 1.1s ease-in-out infinite;
	}
	@keyframes indeterminate {
		0% { transform: translateX(-100%); }
		100% { transform: translateX(300%); }
	}
	.scroll {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		padding: 1.5rem 1rem;
	}
	.stream {
		display: flex;
		flex-direction: column;
		gap: 1.25rem;
		max-width: 52rem;
		margin: 0 auto;
	}
	.history-nav {
		position: sticky;
		top: 0;
		z-index: 2;
		align-self: center;
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.25rem;
		padding: 0.25rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-md);
		background: var(--color-surface-raised);
	}
	.history-loading {
		align-self: center;
		color: var(--color-ink-2);
		font-size: 0.75rem;
		padding: 0.25rem 0.5rem;
	}
	.history-activity {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: center;
		gap: 0.5rem;
		padding: 0.75rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-md);
		background: var(--color-surface-sunken);
		color: var(--color-ink-1);
		font-size: 0.8rem;
	}
	.latest-control {
		position: absolute;
		left: 50%;
		bottom: 1.25rem;
		transform: translateX(-50%);
		z-index: 2;
	}
	.welcome {
		height: 100%;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		text-align: center;
		gap: 0.4rem;
	}
	.welcome-mark {
		width: 3.5rem;
		height: 3.5rem;
		display: flex;
		align-items: center;
		justify-content: center;
		border-radius: 1rem;
		margin-bottom: 0.6rem;
		color: var(--color-accent);
		background: var(--color-surface-sunken);
		border: 1px solid var(--color-line);
	}
	.welcome h2 {
		margin: 0;
		font-size: 1.15rem;
		font-weight: 650;
		color: var(--color-ink-0);
	}
	.welcome p {
		margin: 0;
		font-size: 0.85rem;
		color: var(--color-ink-2);
	}
	.starter-prompts {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.5rem;
		max-width: 34rem;
		margin-top: 0.85rem;
	}
	.tool-activity,
	.agent-activity,
	.context-activity {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
		font-size: 0.78rem;
		color: var(--color-ink-2);
	}
	.agent-activity,
	.context-activity {
		margin-top: 0.5rem;
		font-size: 0.8125rem;
	}
	.context-activity {
		color: var(--color-accent);
	}
	.unread-divider {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin: 0.5rem 0;
		color: var(--color-warm-text);
		font-size: 0.75rem;
		font-weight: 600;
	}
	.unread-divider::before,
	.unread-divider::after {
		content: '';
		flex: 1 1 auto;
		block-size: 1px;
		background: color-mix(in oklab, var(--color-warm) 55%, transparent);
	}
	.live-facts {
		display: inline-flex;
		flex-wrap: wrap;
		gap: 0 0.5rem;
		color: var(--color-ink-2);
		font-size: 0.75rem;
		font-variant-numeric: tabular-nums;
	}
	.live-facts > span::before {
		content: '·';
		margin-inline-end: 0.5rem;
	}
	.activity-elapsed {
		color: var(--color-ink-2);
		font-variant-numeric: tabular-nums;
	}
	.spinner {
		width: 0.8rem;
		height: 0.8rem;
		border-radius: 50%;
		border: 2px solid var(--color-line-2);
		border-top-color: var(--color-accent);
		animation: spin 0.8s linear infinite;
	}
	@keyframes spin {
		to { transform: rotate(360deg); }
	}
	.error-bar {
		margin: 0 1rem 0.75rem;
		padding: 0.55rem 0.8rem;
		border-radius: 0.5rem;
		font-size: 0.8rem;
		color: var(--color-state-danger);
		background: color-mix(in oklab, var(--color-state-danger) 12%, transparent);
		border: 1px solid color-mix(in oklab, var(--color-state-danger) 35%, transparent);
	}
</style>
