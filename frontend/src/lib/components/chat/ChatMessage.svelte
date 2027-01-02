<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-panel';
	import { t as studioText } from '$lib/i18n/ns/chat-studio';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import MarkdownMessage from './MarkdownMessage.svelte';
	import ModelSelector from './ModelSelector.svelte';
	import ToolCallCard from './ToolCallCard.svelte';
	import ThinkingBlock from './ThinkingBlock.svelte';
	import ExecutionTimeline from './ExecutionTimeline.svelte';
	import ChatBubble from '$lib/components/ui/ChatBubble.svelte';
	import type { ChatToolApproval as ApprovalRequest } from './ChatToolApproval.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { imageGenerationStates, visibleActivityItems } from './chatActivityPresentation';
	import ChatImageProgress from './ChatImageProgress.svelte';
	import type { AvailableModel, ChatMessage } from '$lib/api/chatTree';
	import { resolveCatalogModel } from '$lib/api/modelCatalog';
	import { formatMetrics, type StreamMetrics } from '$lib/api/chatMetrics';
	import {
		parseAssistantToolCalls,
		toolNameFromResultMeta,
		type ToolActivityItem
	} from '$lib/api/chatToolActivity';
	import { aggregateCitations, copyMarkdownWithCitations } from '$lib/api/chatCitations';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';
	import { hasAnySource, messageSources } from '$lib/api/chatSourceIndex';
	import ChatSourceStrip from './ChatSourceStrip.svelte';
	import { auth, projectSwitching } from '$lib/stores/auth';
	import GeneratedImagePreview from './GeneratedImagePreview.svelte';
	import { imageAssetExtension } from './imageStudioOptions';
	import { batchDelay } from '$lib/imageEffect/config';

	interface Props {
		message: ChatMessage & { streaming?: boolean };
		models: AvailableModel[];
		/** 브라우저 TTFT 및 생성 속도 계측. 없으면 미표시. */
		metrics?: StreamMetrics | null;
		/** 라이브 스트리밍 중 누적된 도구 실행 아이템(draft 전용). */
		toolItems?: ToolActivityItem[];
		/** 추론(thinking) 텍스트 — 있으면 접이식 블록 노출(라이브, 미저장). */
		reasoning?: string;
		/** Durable run journal에서 복원한 순차 실행 과정(draft 전용). */
		activityItems?: RunActivityItem[];
		/** A window-level activity already communicates progress for this reply. */
		progressElsewhere?: boolean;
		liveMotion?: boolean;
		approvalBusy?: boolean;
		pendingApprovals?: readonly ApprovalRequest[];
		onApprovalDecision?: (callId: string, decision: 'approve' | 'deny') => void;
		/** Server-projected adjacent sibling availability for branch navigation. */
		hasPreviousVersion?: boolean;
		hasNextVersion?: boolean;
		/** 스트리밍 중 여부(액션 숨김) */
		busy?: boolean;
		/** Retry and regenerate start billed runs; browsing versions and forking do not. */
		runDisabled?: boolean;
		/** 에이전트 바인딩 중 — 모델 선택 대신 단순 재생성만 */
		modelLocked?: boolean;
		modelDisplayName?: string | null;
		/** 출처 패널이 지금 이 답변을 보여주는 중인지. */
		sourcesExpanded?: boolean;
		/** 하단 출처 스트립 → 우측 출처 패널(이 답변 범위)을 연다. */
		onOpenSources?: (tab: 'search' | 'web' | 'documents') => void;
		onCopy: (text: string) => void;
		onRegenerate: (model: AvailableModel | null) => void;
		onRetry: () => void;
		onFork: () => void;
		onPrevVersion: () => void;
		onNextVersion: () => void;
	}
	let {
		message,
		models,
		metrics = null,
		toolItems = [],
		reasoning = '',
		activityItems = [],
		progressElsewhere = false,
		liveMotion = false,
		approvalBusy = false,
		pendingApprovals = [],
		onApprovalDecision,
		hasPreviousVersion = false,
		hasNextVersion = false,
		busy = false,
		runDisabled = false,
		modelLocked = false,
		modelDisplayName = null,
		sourcesExpanded = false,
		onOpenSources,
		onCopy,
		onRegenerate,
		onRetry,
		onFork,
		onPrevVersion,
		onNextVersion
	}: Props = $props();

	const isUser = $derived(message.role === 'user');
	const isTool = $derived(message.role === 'tool');
	const streaming = $derived(Boolean(message.streaming));
	// 추론은 본문 토큰이 시작되면 끝난다 — 스트리밍 중이라도 content 가 있으면 "추론 중"이 아니다.
	const retryable = $derived(isUser && message.execution?.retryable === true);
	const reasoningActive = $derived(streaming && message.content.length === 0);
	const metricsText = $derived(formatMetrics(metrics));
	const timeFormatter = $derived(new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 2 }));
	const ttftValue = $derived(metrics?.ttftSeconds == null ? null : timeFormatter.format(metrics.ttftSeconds));
	const ttftText = $derived(ttftValue === null ? '' : t('message.ttft', { seconds: ttftValue }));
	const ttftExplanation = $derived(ttftValue === null ? '' : t('message.ttftExplanation', { seconds: ttftValue }));
	const visibleActivity = $derived(visibleActivityItems(activityItems, streaming));
	const imageProgress = $derived(message.execution?.activity_status === 'unavailable' ? [] : imageGenerationStates(activityItems, streaming));
	const imageScope = $derived(!$projectSwitching && $auth.token && $auth.projectId ? { token: $auth.token, projectId: $auth.projectId } : null);
	const imageScopeKey = $derived(JSON.stringify([$auth.userId, $auth.projectId]));
	const generatedImages = $derived.by(() => {
		const images = new Map<string, { asset_id: string; mime_type: string; alt: string; width?: number; height?: number }>();
		if (isUser) return images;
		function collect(raw: unknown, allowFile: boolean) {
			if (!raw || typeof raw !== 'object') return;
			const part = raw as Record<string, unknown>;
			if (part.type === 'tool_result') {
				if (part.name === 'generate_image' && part.is_error === false && Array.isArray(part.content)) {
					for (const entry of part.content) addImage(entry, true);
				}
			} else addImage(part, allowFile);
		}
		function addImage(raw: unknown, allowFile: boolean) {
			if (!raw || typeof raw !== 'object') return;
			const part = raw as Record<string, unknown>;
			if ((part.type !== 'image' && !(allowFile && part.type === 'file')) ||
				typeof part.asset_id !== 'string' || typeof part.mime_type !== 'string' ||
				!imageAssetExtension(part.mime_type)) return;
			const alt = typeof part.alt_text === 'string' && part.alt_text ? part.alt_text : '';
			const size = typeof part.width === 'number' && typeof part.height === 'number' && part.width > 0 && part.height > 0
				? { width: part.width, height: part.height } : {};
			images.set(part.asset_id, { asset_id: part.asset_id, mime_type: part.mime_type, alt, ...size });
		}
		if (Array.isArray(message.parts)) {
			const fromImageTool = isTool && toolNameFromResultMeta(message.tool_calls) === 'generate_image';
			for (const part of message.parts) collect(part, fromImageTool);
		}
		for (const item of activityItems) {
			if (item.kind === 'tool' && item.name === 'generate_image' && item.status === 'completed') {
				for (const part of item.content) addImage(part, true);
			}
		}
		return images;
	});
	/** Images produced by a tool call in this followed run (they arrive from the waiting dots). */
	const activityAssets = $derived(new Set(activityItems.flatMap((item) =>
		item.kind === 'tool' && item.name === 'generate_image' && item.status === 'completed'
			? item.content.flatMap((part) => ('asset_id' in part && typeof part.asset_id === 'string' ? [part.asset_id] : []))
			: [])));
	const hasProgress = $derived(
		progressElsewhere || visibleActivity.length > 0 || pendingApprovals.length > 0 ||
		(!visibleActivity.length && (Boolean(reasoning && reasoningActive) || toolItems.some((item) => item.running)))
	);
	// 저장된 assistant 호출 스텝(재로딩) → 호출 카드(인자). role=tool → 결과 카드.
	const invocationItems = $derived(
		!isUser && !isTool ? parseAssistantToolCalls(message.tool_calls)
			.filter((item) => !toolItems.some((restored) => item.id ? restored.id === item.id : restored.name === item.name))
			.map((item) => !streaming && item.running ? { ...item, running: false, status: 'unknown' as const } : item) : []
	);
	const citations = $derived(!isUser && !isTool ? aggregateCitations([message]) : []);
	// 답변 근거(인용 출처 + 검색어 + 열람 페이지). 하단 스트립과 우측 패널이 같은 계산을 쓴다.
	const sources = $derived(
		!isUser && !isTool ? messageSources({ ...message, activityItems, toolItems }) : null
	);
	const showSourceStrip = $derived(sources !== null && hasAnySource(sources) && Boolean(onOpenSources));
	const toolResultItem = $derived<ToolActivityItem | null>(
		isTool
			? {
					id: null,
					name: toolNameFromResultMeta(message.tool_calls) ?? t('message.tool'),
					args: null,
					result: message.content,
					running: false
				}
			: null
	);
	function formatMessageTime(value: string | null): string | null {
		if (!value) return null;
		const date = new Date(value);
		if (Number.isNaN(date.getTime())) return null;
		return new Intl.DateTimeFormat(intlLocale(), {
			hour: '2-digit',
			minute: '2-digit',
			hour12: false
		}).format(date);
	}

	const displayTime = $derived(formatMessageTime(message.created_at));
	let copied = $state(false);

	function copy() {
		onCopy(isUser ? message.content : copyMarkdownWithCitations(message.content, citations));
		copied = true;
		setTimeout(() => (copied = false), 1400);
	}
</script>

{#snippet generatedImageParts()}
	{#if imageScope}
		{#key imageScopeKey}
			{#each [...generatedImages.values()] as asset, index (asset.asset_id)}
				<GeneratedImagePreview {asset} scope={imageScope} alt={asset.alt || studioText('imageStudio.generatedImage')} detail
					live={streaming && activityAssets.has(asset.asset_id)} delay={batchDelay(index)} />
			{/each}
		{/key}
	{/if}
{/snippet}

{#snippet footer()}
	<div class="message-footer">
		<div class="actions" class:retryable>
			{#if hasPreviousVersion || hasNextVersion}
				<div class="versions">
					<button type="button" class="ver-arrow" disabled={!hasPreviousVersion || busy} onclick={onPrevVersion} aria-label={t('message.previousVersion')} title={t('message.previousVersion')}>
						<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M15 18l-6-6 6-6" stroke-linecap="round" stroke-linejoin="round" /></svg>
					</button>
					<span class="ver-count">{t('message.version')}</span>
					<button type="button" class="ver-arrow" disabled={!hasNextVersion || busy} onclick={onNextVersion} aria-label={t('message.nextVersion')} title={t('message.nextVersion')}>
						<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round" /></svg>
					</button>
				</div>
			{/if}

			<button type="button" class="act" onclick={copy} title={t('message.copy')} aria-label={t('message.copy')}>
				{#if copied}
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>
				{:else}
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V5a2 2 0 0 1 2-2h10" /></svg>
				{/if}
			</button>

			{#if retryable}
				<span class="retry-note" role="status">{t('message.generationFailed')}</span>
				<button type="button" class="act retry" disabled={busy || runDisabled} onclick={onRetry} title={t('message.resend')} aria-label={t('message.resend')}>
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 4v6h6M20 20v-6h-6" stroke-linecap="round" stroke-linejoin="round" /><path d="M20 10a8 8 0 0 0-14.9-3M4 14a8 8 0 0 0 14.9 3" stroke-linecap="round" /></svg>
				</button>
			{/if}

			{#if !isUser}
				{#if modelLocked}
					<button type="button" class="act" disabled={busy || runDisabled} onclick={() => onRegenerate(null)} title={t('message.regenerate')} aria-label={t('message.regenerate')}>
						<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 4v6h6M20 20v-6h-6" stroke-linecap="round" stroke-linejoin="round" /><path d="M20 10a8 8 0 0 0-14.9-3M4 14a8 8 0 0 0 14.9 3" stroke-linecap="round" /></svg>
					</button>
				{:else}
					<ModelSelector {models} value={resolveCatalogModel(models, message.execution?.model_row_id, message.model_name)?.id ?? null}
						compact disabled={busy || runDisabled} onSelect={onRegenerate} align="left" />
				{/if}
				<button type="button" class="act" disabled={busy} onclick={onFork} title={t('message.forkHere')} aria-label={t('message.fork')}>
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="6" cy="6" r="2.5" /><circle cx="6" cy="18" r="2.5" /><circle cx="18" cy="9" r="2.5" /><path d="M6 8.5v3a3 3 0 0 0 3 3h6M18 11.5v.5" stroke-linecap="round" /></svg>
				</button>
			{/if}
		</div>
		{#if !isUser && ttftText}
			<span class="metric-tag" title={ttftExplanation} aria-label={ttftExplanation}>{ttftText}</span>
		{/if}
		{#if !isUser && metricsText}
			<span class="metric-tag" title={t('message.generationSpeed')}>{metricsText}</span>
		{/if}
	</div>
{/snippet}

{#if toolResultItem}
	<ToolCallCard item={toolResultItem} />
	{@render generatedImageParts()}
{:else if isUser}
	<ChatBubble
		align="end"
		label={t('message.me')}
		ariaLabel={t('message.myMessage')}
		timestamp={message.created_at}
		timestampLabel={displayTime}
		footerVisible={!streaming}
		{footer}
	>
		<div class="user-text">{message.content}</div>
		{#if visibleActivity.length}
			<ExecutionTimeline items={activityItems} active={false} animate={false} {models} />
		{/if}
	</ChatBubble>
{:else}
	<article class="chat assistant-turn" aria-label={t('message.assistantResponse')}>
		<header class="assistant-meta">
			<strong>Afterglow</strong>
			{#if modelDisplayName}<span>{modelDisplayName}</span>{/if}
			{#if message.created_at && displayTime}<time datetime={message.created_at}>{displayTime}</time>{/if}
		</header>
		<div class="assistant-body">
			{#if message.execution?.activity_status === 'unavailable'}
				<p class="mb-3 text-[length:var(--type-support)] text-state-warning-text" role="status">{studioText('executionTimeline.unavailable')}</p>
			{/if}
			{#if visibleActivity.length || pendingApprovals.length}
				<ExecutionTimeline items={message.execution?.activity_status === 'unavailable' ? [] : activityItems} startedAt={message.execution?.started_at} active={streaming} animate={liveMotion} {approvalBusy} {pendingApprovals} {onApprovalDecision} {models} />
			{:else if message.execution?.activity_status !== 'unavailable'}
				{#if reasoning}
					<ThinkingBlock text={reasoning} active={reasoningActive} animate={liveMotion} />
				{/if}
				{#if toolItems.length || invocationItems.length}
					<div class="tool-cards">
						{#each toolItems as tool (tool.id ?? tool.name)}
							<ToolCallCard item={tool} animate={liveMotion} />
						{/each}
						{#each invocationItems as tool (tool.id ?? tool.name)}
							<ToolCallCard item={tool} />
						{/each}
					</div>
				{/if}
			{/if}
			<MarkdownMessage content={message.content} {streaming} {citations} />
			{#each imageProgress as image (image.callId)}
				<ChatImageProgress phase={image.phase} ratio={image.ratio} reason={image.reason}
					onRetry={busy || runDisabled || streaming ? undefined : () => onRegenerate(null)} />
			{/each}
			{@render generatedImageParts()}
			{#if streaming && message.content.length === 0 && !hasProgress}
				<LoadingState variant="inline" label={t('message.preparingResponse')} />
			{/if}
			{#if streaming && (metricsText || ttftText)}
				<div class="live-metric" aria-live="off">
					{#if ttftText}<span title={ttftExplanation} aria-label={ttftExplanation}>{ttftText}</span>{/if}
					{#if ttftText && metricsText} · {/if}
					{metricsText}
				</div>
			{/if}
			{#if showSourceStrip && sources && onOpenSources}
				<ChatSourceStrip {sources} expanded={sourcesExpanded} onOpen={onOpenSources} />
			{/if}
		</div>
		{#if !streaming}
			<footer>{@render footer()}</footer>
		{/if}
	</article>
{/if}

<style>
	.assistant-turn {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--chat-message-gap);
		min-inline-size: 0;
	}
	.assistant-meta {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--chat-message-meta-gap);
		font-size: var(--chat-message-meta-size);
		line-height: 1.2;
		color: var(--color-ink-2);
		overflow-wrap: anywhere;
	}
	.assistant-meta strong {
		font-weight: 600;
	}
	.assistant-meta time {
		font-variant-numeric: tabular-nums;
	}
	.assistant-body {
		min-inline-size: 0;
	}
	.message-footer {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.3rem;
		min-width: 0;
		max-width: 100%;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.15rem;
	}
	@media (hover: hover) and (pointer: fine) {
		.actions:not(.retryable) {
			opacity: 0;
		}
		:global(.chat:hover) .actions,
		:global(.chat:focus-within) .actions {
			opacity: 1;
		}
	}
	@media (any-pointer: coarse) {
		.act,
		.ver-arrow {
			min-inline-size: var(--control-touch-height);
			min-block-size: var(--control-touch-height);
		}
		.actions:not(.retryable) {
			opacity: 1;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.act,
		.ver-arrow {
			transition: none;
		}
	}
	.retry-note {
		font-size: 0.7rem;
		color: var(--color-state-danger);
		white-space: nowrap;
	}
	.act.retry {
		color: var(--color-state-danger);
	}
	.versions {
		display: inline-flex;
		align-items: center;
		gap: 0.1rem;
	}
	.act,
	.ver-arrow {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 1.75rem;
		height: 1.75rem;
		border-radius: 0.45rem;
		border: none;
		background: transparent;
		color: var(--color-ink-2);
		cursor: pointer;
		transition: background 0.12s, color 0.12s;
	}
	.act:hover:not(:disabled),
	.ver-arrow:hover:not(:disabled) {
		background: var(--color-surface-sunken);
		color: var(--color-ink-0);
	}
	.act:disabled,
	.ver-arrow:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}
	.ver-count {
		font-size: 0.7rem;
		color: var(--color-ink-2);
		min-width: 1.9rem;
		text-align: center;
		font-variant-numeric: tabular-nums;
	}
	.metric-tag {
		font-size: 0.75rem;
		color: var(--color-ink-2);
		padding-left: 0.3rem;
		font-variant-numeric: tabular-nums;
		white-space: normal;
		overflow-wrap: anywhere;
	}
	.live-metric {
		margin-top: 0.35rem;
		font-size: 0.75rem;
		color: var(--color-ink-2);
		font-variant-numeric: tabular-nums;
	}
	.tool-cards {
		display: flex;
		flex-direction: column;
		gap: 0.4rem;
		margin-bottom: 0.6rem;
	}
</style>
