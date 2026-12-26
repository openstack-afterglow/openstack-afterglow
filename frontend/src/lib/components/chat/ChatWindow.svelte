<script lang="ts">
	import { tick } from 'svelte';
	import { t } from '$lib/i18n/ns/chat-panel';
	import ChatMessage from './ChatMessage.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { messageEntrance, type MessageEntrance } from './messageMotion';
	import { visibleActivityItems } from './chatActivityPresentation';
	import { type AvailableModel, type ChatMessage as ChatMsg } from '$lib/api/chatTree';
	import { projectMessagesForDisplay } from '$lib/api/chatTree';
	import { resolveCatalogModel } from '$lib/api/modelCatalog';
	import { formatMetrics, type StreamMetrics } from '$lib/api/chatMetrics';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { toolActivityFromCanonicalParts, type ToolActivityItem } from '$lib/api/chatToolActivity';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';
	import type { ChatPart } from '$lib/api/chatContracts';
	import ExecutionTimeline from './ExecutionTimeline.svelte';
	import type { ChatToolApproval as ApprovalRequest, PendingChatToolApproval } from './ChatToolApproval.svelte';

	type DisplayMessage = ChatMsg & {
		streaming?: boolean;
		metrics?: StreamMetrics | null;
		toolItems?: ToolActivityItem[];
		reasoning?: string | null;
		activityItems?: RunActivityItem[];
		sessionEntrance?: MessageEntrance;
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
		actionsDisabled?: boolean;
		/** Disables only billed retry/regenerate, e.g. in the pool-less Personal domain. */
		runActionsDisabled?: boolean;
		loading?: boolean;
		modelLocked?: boolean;
		/** 메시지 id → TTFT/생성 속도 계측(런타임, 미저장). draft는 message.metrics로 전달. */
		metricsById?: Map<string, StreamMetrics>;
		toolActivity?: string | null;
		agentActivity?: AgentActivity | null;
		manualCompactionActivity?: string | null;
		approvalBusy?: boolean;
		pendingApprovals?: readonly PendingChatToolApproval[];
		onApprovalDecision?: (runId: string, callId: string, decision: 'approve' | 'deny') => void;
		error?: string | null;
		/** Follow-up for the shown error, such as the limits behind a refused message. */
		errorLink?: { href: string; label: string } | null;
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
		onLoadLatest?: () => Promise<boolean>;
		unpositionedTemporaryRuns?: {
			run_id: string; run_kind: string; order_unknown: boolean; input_parts: ChatPart[]; message: DisplayMessage;
		}[];
		hasMoreTemporaryRuns?: boolean;
		loadingTemporaryRuns?: boolean;
		onLoadTemporaryRuns?: () => Promise<void>;
		onCopy: (text: string) => void;
		onRegenerate: (messageId: string, model: AvailableModel | null) => void;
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
		actionsDisabled = false,
		runActionsDisabled = false,
		loading = false,
		modelLocked = false,
		metricsById = new Map<string, StreamMetrics>(),
		toolActivity = null,
		agentActivity = null,
		manualCompactionActivity = null,
		approvalBusy = false,
		pendingApprovals = [],
		onApprovalDecision,
		error = null,
		errorLink = null,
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
		onOpenSources,
		sourcesMessageId = null,
		onLoadLatest,
		unpositionedTemporaryRuns = [],
		hasMoreTemporaryRuns = false,
		loadingTemporaryRuns = false,
		onLoadTemporaryRuns,
		onCopy,
		onRegenerate,
		onRetry,
		onFork,
		onSwitchVersion
	}: Props = $props();
	const noApprovals: readonly ApprovalRequest[] = [];
	const approvalsByRun = $derived.by(() => {
		const grouped = new Map<string, ApprovalRequest[]>();
		for (const approval of pendingApprovals) {
			const approvals = grouped.get(approval.runId);
			if (approvals) approvals.push(approval);
			else grouped.set(approval.runId, [approval]);
		}
		return grouped;
	});
	function approvalsForRun(runId: string | undefined): readonly ApprovalRequest[] {
		return runId ? approvalsByRun.get(runId) ?? noApprovals : noApprovals;
	}
	let unpositionedOpen = $state(false);
	const unpositionedApprovalId = $derived.by(() => {
		const ids = unpositionedTemporaryRuns.flatMap((run) => approvalsForRun(run.run_id).map((approval) => [run.run_id, approval.callId]));
		return ids.length ? JSON.stringify(ids) : null;
	});
	$effect(() => { if (unpositionedApprovalId) unpositionedOpen = true; });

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
			...toolItems.map((item) => !message.streaming && item.running ? { ...item, running: false, status: 'unknown' as const } : item),
			...skills.map((skill) => ({
				id: `skill:${skill.id}`,
				name: skill.name,
				args: null,
				result: t('window.skillApplied'),
				running: false
			}))
		];
	}


	function modelDisplay(message: DisplayMessage): string | null {
		return resolveCatalogModel(models, null, message.model_name)?.display_name
			?? resolveCatalogModel(models, message.execution?.model_row_id)?.display_name
			?? message.model_name
			?? null;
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

	// Keep the same node from the local draft through admission and stored readback.
	const runPresentationKeys = new Map<string, MessageEntrance | string>();
	let presentationScope: string | undefined;
	function messageKey(message: DisplayMessage): MessageEntrance | string {
		if (presentationScope !== conversationKey) {
			runPresentationKeys.clear();
			presentationScope = conversationKey;
		}
		const runId = message.role === 'assistant' ? message.execution?.run_id : null;
		if (!runId) return message.sessionEntrance ?? message.id;
		if (message.sessionEntrance) runPresentationKeys.set(runId, message.sessionEntrance);
		return runPresentationKeys.get(runId) ?? `run:${runId}`;
	}
	$effect(() => {
		if (busy || loadingHistory) return;
		const retainedRuns = new Set(activePath.flatMap((message) => message.execution?.run_id ?? []));
		for (const runId of runPresentationKeys.keys()) {
			if (!retainedRuns.has(runId)) runPresentationKeys.delete(runId);
		}
	});
	function messageHasProgress(message: DisplayMessage): boolean {
		if (!message.streaming) return false;
		const activity = message.activityItems ?? message.execution?.activity ?? [];
		const visible = visibleActivityItems(activity, true);
		return Boolean(message.content.length || visible.length || approvalsForRun(message.execution?.run_id).length ||
			(!visible.length && (message.reasoning || restoredToolItems(message).some((item) => item.running))));
	}
	const replyHasProgress = $derived(displayedPath.some(messageHasProgress) ||
		unpositionedTemporaryRuns.some((run) => messageHasProgress(run.message)));
	const externalProgress = $derived(!replyHasProgress && Boolean(manualCompactionActivity || agentActivity || toolActivity));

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
		followingLatest = false;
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

	async function loadLatest() {
		if (!onLoadLatest || navigatingHistory || loadingHistory) return;
		navigatingHistory = true;
		try {
			const loaded = await onLoadLatest();
			await tick();
			if (loaded) scrollToLatest();
		} finally {
			navigatingHistory = false;
		}
	}

	function onScroll() {
		const el = scrollEl;
		if (!el) return;
		const remaining = el.scrollHeight - el.clientHeight - el.scrollTop;
		followingLatest = !hasAfter && remaining <= 64;
		if (navigatingHistory || loadingHistory) return;
		if (hasBefore && el.scrollTop <= 64) void moveHistory('before');
		else if (hasAfter && remaining <= 64) void moveHistory('after');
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
	{#if loading && !empty}
		<div class="load-bar"><LoadingState variant="inline" label={t('window.loading')} /></div>
	{/if}
	<div class="scroll" class:initial-loading={empty && (loading || loadingHistory)} bind:this={scrollEl} onscroll={onScroll}>
		{#if empty && (loading || loadingHistory)}
			<LoadingState variant="surface" label={t('window.loading')} />
		{:else if empty}
			<div class="welcome">
				<h2>{t('window.welcomeTitle')}</h2>
				<p>{t('window.welcomeDescription')}</p>
				{#if starterPrompts.length}
					<div class="starter-prompts" data-bottom-bar aria-label={t('window.starterSuggestions')}>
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
				{#if loadingHistory}
					<div class="history-loading"><LoadingState variant="inline" label={t('window.historyLoading')} /></div>
				{/if}
				{#if newHistoryActivity}
					<div class="history-activity motion-enter" role="status">
						<span>{t('window.newResponse')}</span>
						<Button variant="accent" size="xs" onclick={loadLatest}>{t('window.viewLatestResponse')}</Button>
					</div>
				{/if}
				{#each displayedPath as msg (messageKey(msg))}
					{#if msg.id === unreadAnchorId}
						<div class="unread-divider" role="separator" aria-label={t('window.unreadDivider')}>
							<span>{t('window.unreadDivider')}</span>
						</div>
					{/if}
					<div data-history-message-id={msg.id} use:messageEntrance={{ ticket: msg.sessionEntrance, suppressed: loading || loadingHistory || navigatingHistory }}>
						<ChatMessage
							message={msg}
							{models}
							busy={busy || actionsDisabled}
							runDisabled={runActionsDisabled}
							{modelLocked}
							metrics={msg.metrics ?? metricsById.get(msg.id) ?? null}
							toolItems={restoredToolItems(msg)}
							reasoning={msg.reasoning ?? ''}
							activityItems={msg.activityItems ?? msg.execution?.activity ?? []}
							progressElsewhere={externalProgress}
							liveMotion={Boolean(msg.sessionEntrance)}
							{approvalBusy}
							pendingApprovals={approvalsForRun(msg.execution?.run_id)}
							onApprovalDecision={onApprovalDecision && msg.execution?.run_id ? (callId, decision) => onApprovalDecision?.(msg.execution!.run_id!, callId, decision) : undefined}
							hasPreviousVersion={msg.branch?.previous_id !== null && msg.branch?.previous_id !== undefined}
							hasNextVersion={msg.branch?.next_id !== null && msg.branch?.next_id !== undefined}
							modelDisplayName={modelDisplay(msg)}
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
				{#if unpositionedTemporaryRuns.length}
					<details class="min-w-0 space-y-3 rounded-lg border border-line p-3" data-temporary-unpositioned bind:open={unpositionedOpen}>
						<summary class="flex min-h-11 cursor-pointer items-center text-sm text-ink-2">{t('window.detachedTemporaryHistory', { count: unpositionedTemporaryRuns.length })}</summary>
						{#each unpositionedTemporaryRuns as run (run.run_id)}
							<section class="min-w-0 space-y-2 border-t border-line py-3" data-temporary-run-id={run.run_id}>
								<p class="break-all text-xs text-ink-2"><code>{run.run_id}</code> · <code>{run.run_kind}</code> · <code>{run.message.execution?.status ?? '—'}</code></p>
								{#if run.order_unknown}<p class="text-sm text-ink-2">{t('window.temporaryOrderUnknown')}</p>{/if}
								{#if run.input_parts.length}
									<details>
										<summary class="flex min-h-11 cursor-pointer items-center text-xs text-ink-2">{t('toolCall.input')}</summary>
										<div class="max-h-64 overflow-auto whitespace-pre-wrap break-all font-mono text-xs" role="textbox" tabindex="0" aria-readonly="true" aria-multiline="true" aria-label={t('toolCall.input')}>{JSON.stringify(run.input_parts, null, 2)}</div>
									</details>
								{/if}
								<ExecutionTimeline
									items={run.message.activityItems ?? run.message.execution?.activity ?? []}
									startedAt={run.message.execution?.started_at}
									active={Boolean(run.message.streaming)} animate={false}
									{models}
									{approvalBusy} pendingApprovals={approvalsForRun(run.run_id)}
									onApprovalDecision={onApprovalDecision ? (callId, decision) => onApprovalDecision?.(run.run_id, callId, decision) : undefined}
								/>
								{#if run.message.content}<p class="whitespace-pre-wrap break-words text-sm text-ink-1">{run.message.content}</p>{/if}
							</section>
						{/each}
					</details>
				{/if}
				{#if hasMoreTemporaryRuns && onLoadTemporaryRuns}
					<div class="history-activity">
						<Button variant="outline" size="sm" disabled={busy || loadingTemporaryRuns} onclick={() => void onLoadTemporaryRuns?.()}>{loadingTemporaryRuns ? t('window.historyLoading') : t('window.moreTemporaryHistory')}</Button>
					</div>
				{/if}
				{#if externalProgress && manualCompactionActivity}
					<div class="context-activity" role="status" aria-live="polite" aria-atomic="true">
						<LoadingState variant="inline" label="" aria-hidden="true" />
						<span>{manualCompactionActivity}</span>
					</div>
				{:else if externalProgress && agentActivity}
					<div class="agent-activity" role="status" aria-live="polite" aria-atomic="true">
						<LoadingState variant="inline" label="" aria-hidden="true" />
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
				{:else if externalProgress && toolActivity}
					<div class="tool-activity" role="status" aria-live="polite">
						<LoadingState variant="inline" label="" aria-hidden="true" />
						{t('window.toolInProgress', { tool: toolActivity })}
					</div>
				{/if}
			</div>
		{/if}
	</div>

	{#if !empty && !followingLatest}
		<div class="latest-control motion-enter">
			<Button variant="accent" size="sm" onclick={() => hasAfter ? loadLatest() : scrollToLatest()}>
				{hasAfter ? t('window.goToLatestHistory') : unseenCount > 0 ? t('window.newMessages', { count: unseenCount }) : busy ? t('window.followResponse') : t('window.goToLatestMessage')}
			</Button>
		</div>
	{/if}

	{#if error}
		<div class="error-bar" role="alert">{error}{#if errorLink}{' '}<Button href={errorLink.href} variant="link" size="sm">{errorLink.label}</Button>{/if}</div>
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
		container-type: inline-size;
	}
	.load-bar {
		position: absolute;
		top: 0;
		left: 0;
		right: 0;
		padding: 0.25rem 0.5rem;
		font-size: 0.75rem;
		color: var(--color-ink-2);
		background: var(--color-surface-base);
		z-index: 5;
	}
	.scroll {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		scrollbar-gutter: stable both-edges;
		padding: 1.5rem 0;
	}
	.initial-loading { display: flex; padding: 0; }
	.stream {
		display: flex;
		flex-direction: column;
		gap: 1.25rem;
		/* Use workspace width, before the symmetric scrollbar gutter is deducted. */
		inline-size: min(100%, calc(min(100cqi, var(--app-content-max-width)) - 2rem));
		margin: 0 auto;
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
	.error-bar {
		width: min(calc(100% - 2rem), calc(var(--app-content-max-width) - 2rem));
		margin: 0 auto 0.75rem;
		overflow-wrap: anywhere;
		font-size: 0.8rem;
		color: var(--color-state-danger-text);
	}
</style>
