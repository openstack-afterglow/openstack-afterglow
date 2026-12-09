<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-studio';
	import { t as panelText } from '$lib/i18n/ns/chat-panel';
	import { intlLocale } from '$lib/i18n/runtime.svelte';
	import { tick, untrack } from 'svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { activityIsRunning, visibleActivityItems } from './chatActivityPresentation';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';
	import type { ToolActivityItem } from '$lib/api/chatToolActivity';
	import { taskLabelForContext, taskLabelForStage } from '$lib/api/chatTaskLabels';
	import ToolCategoryGroup from './ToolCategoryGroup.svelte';
	import ThinkingBlock from './ThinkingBlock.svelte';
	import ChildTaskActivity from './ChildTaskActivity.svelte';
	import ChatToolApproval, { type ChatToolApproval as ApprovalRequest } from './ChatToolApproval.svelte';
	import { prefersReducedMotion } from '$lib/utils/motion';
	interface Props {
		items: RunActivityItem[];
		startedAt?: string | null;
		active?: boolean;
		animate?: boolean;
		approvalBusy?: boolean;
		pendingApprovals?: readonly ApprovalRequest[];
		onApprovalDecision?: (callId: string, decision: 'approve' | 'deny') => void;
		models?: readonly { id: number; display_name: string; model_name: string }[];
	}
	let { items, startedAt = null, active = false, animate = active, approvalBusy = false, pendingApprovals = [], onApprovalDecision, models = [] }: Props = $props();
	const motionEnabled = $derived(animate && !prefersReducedMotion());

	type TimelineEntry =
		| { kind: 'item'; item: Exclude<RunActivityItem, { kind: 'tool' }> }
		| { kind: 'tool-group'; id: string; category: string; items: Extract<RunActivityItem, { kind: 'tool' }>[] };
	let open = $state(false);
	const initialIds = untrack(() => new Set(items.map((item) => item.id)));
	const initialDone = untrack(() => new Set(items.filter((item) => !activityIsRunning(item, items, active)).map((item) => item.id)));
	let wasActive = false;
	let now = $state(Date.now());
	$effect(() => {
		if (active !== wasActive) open = !terminalId && (active || actionableApprovals.length > 0);
		wasActive = active;
	});
	$effect(() => {
		if (!active) return;
		now = Date.now();
		const timer = window.setInterval(() => { now = Date.now(); }, 1_000);
		return () => window.clearInterval(timer);
	});
	const terminalId = $derived(items.findLast((item) => item.kind === 'terminal')?.id ?? null);
	let observedTerminalId = untrack(() => items.findLast((item) => item.kind === 'terminal')?.id ?? null);
	$effect(() => {
		if (terminalId && terminalId !== observedTerminalId) open = false;
		observedTerminalId = terminalId;
	});
	const finishedAt = $derived(items.find((item) => item.kind === 'terminal')?.createdAt);
	const elapsed = $derived(startedAt && (active || finishedAt)
		? Math.max(0, Math.floor(((finishedAt ? Date.parse(finishedAt) : now) - Date.parse(startedAt)) / 1_000))
		: null);
	const summary = $derived(elapsed !== null && Number.isFinite(elapsed)
		? t(active ? 'executionTimeline.workingSeconds' : 'executionTimeline.workedSeconds', {
				seconds: new Intl.NumberFormat(intlLocale()).format(elapsed)
			})
		: t(active ? 'executionTimeline.inProgress' : 'executionTimeline.history'));
	const actionableApprovals = $derived(items.some((item) => item.kind === 'terminal') ? [] : pendingApprovals.filter(
		(approval) => !items.some((item) => item.kind === 'approval' && item.callId === approval.callId && item.decision !== null)
	));
	const pendingApprovalId = $derived(actionableApprovals.length ? JSON.stringify(actionableApprovals.map((approval) => approval.callId)) : null);
	const unmatchedApprovals = $derived(actionableApprovals.filter(
		(approval) => !items.some((item) => item.kind === 'approval' && item.callId === approval.callId)
	));
	$effect(() => { if (pendingApprovalId) open = true; });

	const taskItems = $derived(visibleActivityItems(items, active));

	function stageLabel(item: Extract<RunActivityItem, { kind: 'stage' }>): string {
		return taskLabelForStage(item.stage, item.toolName) ?? t('executionTimeline.preparing');
	}

	function contextLabel(item: Extract<RunActivityItem, { kind: 'context' }>): string {
		// A historical transition is not proof that compaction is still running.
		return taskLabelForContext(item.phase, item.cause, isLive(item));
	}

	function observedTime(value: string | null): string {
		if (value === null) return '—';
		const date = new Date(value);
		return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'medium' }).format(date);
	}

	function isLive(item: RunActivityItem): boolean {
		return activityIsRunning(item, items, active);
	}

	function modelDisplayName(modelRowId: number): string {
		const model = models.find((candidate) => candidate.id === modelRowId);
		return model?.display_name ?? `#${modelRowId}`;
	}

	function toolItem(item: Extract<RunActivityItem, { kind: 'tool' }>): ToolActivityItem {
		return {
			id: item.callId,
			name: item.name,
			args: JSON.stringify(item.arguments),
			result: item.content
				.filter((part) => part.type !== 'file')
				.map((part) => part.type === 'text' ? part.text : JSON.stringify(part, null, 2))
				.join('\n') || null,
			running: active && item.status === 'running',
			status: item.status === 'running' ? (active ? undefined : 'unknown') : item.status,
			errorCode: item.errorCode,
			durationMs: item.durationMs,
			progress: item.progress,
			files: item.content.flatMap((part) =>
				part.type === 'file'
					? [{
							assetId: part.asset_id,
							name: part.name,
							mimeType: part.mime_type,
							sizeBytes: part.size_bytes
						}]
					: []
			)
		};
	}

	function timelineEntries(items: RunActivityItem[]): TimelineEntry[] {
		const entries: TimelineEntry[] = [];
		for (const item of items) {
			if (item.kind !== 'tool') {
				entries.push({ kind: 'item', item });
				continue;
			}
			const last = entries[entries.length - 1];
			if (last?.kind === 'tool-group' && last.category === item.category) {
				last.items.push(item);
				continue;
			}
			entries.push({
				kind: 'tool-group',
				id: `tool-group:${item.seq}:${item.category}`,
				category: item.category,
				items: [item]
			});
		}
		return entries;
	}

	const entries = $derived(timelineEntries(taskItems));

	// 펼친 목록은 약 10줄 높이로 제한하고 나머지는 스크롤한다. 진행 중에는 사용자가 위로 올리지 않은 한 최신 줄을 따라간다.
	let list = $state<HTMLOListElement | null>(null);
	let followTail = true;
	function onListScroll() {
		if (list) followTail = list.scrollHeight - list.scrollTop - list.clientHeight < 24;
	}
	$effect(() => {
		void entries.length;
		if (!active || !open || !followTail) return;
		void tick().then(() => {
			if (list && followTail) list.scrollTop = list.scrollHeight;
		});
	});
</script>

{#if entries.length || actionableApprovals.length}
	<details class="execution-timeline" bind:open>
		<summary aria-label={summary} aria-expanded={open}>
			<span class="summary-title" aria-live="off">{summary}</span>
			<span class="sr-only" aria-live="polite" aria-atomic="true">{active ? t('executionTimeline.inProgress') : t('executionTimeline.history')}</span>
			<svg class="summary-chevron" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
				<path d="M6 9l6 6 6-6" stroke-linecap="round" stroke-linejoin="round" />
			</svg>
		</summary>
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<ol role="list" aria-label={t('executionTimeline.history')} bind:this={list} onscroll={onListScroll} tabindex="0" class="focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--color-accent)]">
			{#each entries as entry (entry.kind === 'tool-group' ? entry.id : entry.item.id)}
				<li class:motion-enter={motionEnabled && active && !(entry.kind === 'tool-group' ? initialIds.has(entry.items[0].id) : initialIds.has(entry.item.id))} class:live={entry.kind === 'tool-group' ? entry.items.some((item) => isLive(item)) : isLive(entry.item)}>
					{#if entry.kind === 'item' && !isLive(entry.item) && (entry.item.kind === 'context' || entry.item.kind === 'stage')}
						<svg class="timeline-check" class:motion-pop={motionEnabled && active && !initialDone.has(entry.item.id)} viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m3 8 3 3 7-7" /></svg>
					{:else}
						<span class="timeline-dot" aria-hidden="true"></span>
					{/if}
					<div class="timeline-entry">
						{#if entry.kind === 'tool-group'}
							<ToolCategoryGroup
								category={entry.category}
								source={entry.items[0].source}
								items={entry.items.map(toolItem)}
								animate={motionEnabled}
							/>
						{:else if entry.item.kind === 'context'}
							<details class="min-w-0 break-words text-xs">
								<summary class="stage-label min-h-11">{#if isLive(entry.item)}<LoadingState variant="inline" label="" aria-hidden="true" /> {/if}{contextLabel(entry.item)}</summary>
								<dl class="grid min-w-0 gap-1 break-all md:grid-cols-[max-content_minmax(0,1fr)]">
									<dt>phase</dt><dd>{entry.item.phase}</dd>
									<dt>cause</dt><dd>{entry.item.cause ?? '—'}</dd>
									<dt>before_tokens</dt><dd>{entry.item.beforeTokens ?? '—'}</dd>
									<dt>after_tokens</dt><dd>{entry.item.afterTokens ?? '—'}</dd>
									<dt>created_at</dt><dd>{observedTime(entry.item.createdAt)}</dd>
								</dl>
							</details>
						{:else if entry.item.kind === 'stage'}
							<p class="stage-label">{#if isLive(entry.item)}<LoadingState variant="inline" label="" aria-hidden="true" /> {/if}{stageLabel(entry.item)}</p>
						{:else if entry.item.kind === 'model_fallback'}
							<p class="stage-label" data-model-fallback>
								{t('executionTimeline.modelFallback', {
									from: modelDisplayName(entry.item.from_model_row_id),
									to: modelDisplayName(entry.item.to_model_row_id),
									reason: entry.item.reason_code
								})}
							</p>
						{:else if entry.item.kind === 'child'}
							<ChildTaskActivity item={entry.item} />
						{:else if entry.item.kind === 'terminal'}
							<p class="stage-label" data-run-outcome={entry.item.status}>
								{panelText(entry.item.status === 'completed' ? 'toolCall.completed' : entry.item.status === 'failed' ? 'toolCall.failed' : 'childTask.canceled')}
								{#if entry.item.message} · {entry.item.message}{/if}
								{#if entry.item.errorCode}<code>{entry.item.errorCode}</code>{/if}
							</p>
						{:else if entry.item.kind === 'approval'}
							{@const callId = entry.item.callId}
							{@const pending = actionableApprovals.find((approval) => approval.callId === callId)}
							{#if pending && onApprovalDecision}
								<ChatToolApproval
									approval={pending}
									busy={approvalBusy}
									onDecision={onApprovalDecision}
								/>
							{:else}
							<details class="min-w-0 break-words text-xs">
								<summary class="min-h-11">
									{panelText(entry.item.decision === 'approve' ? 'approval.approve' : entry.item.decision === 'deny' ? 'approval.deny' : 'approval.required')} · {entry.item.name ?? entry.item.callId}
								</summary>
								<dl class="grid min-w-0 gap-1 break-all md:grid-cols-[max-content_minmax(0,1fr)]">
									<dt>call_id</dt><dd>{entry.item.callId}</dd>
									<dt>effect</dt><dd>{entry.item.effect === 'external_mutation' ? panelText('approval.externalMutation') : entry.item.effect === 'read' ? panelText('childTask.read') : entry.item.effect ? panelText('approval.execution') : '—'}</dd>
									<dt>destination</dt><dd>{entry.item.destination ?? '—'}</dd>
									<dt>expires_at</dt><dd>{observedTime(entry.item.expiresAt)}</dd>
									<dt>decided_at</dt><dd>{observedTime(entry.item.decidedAt)}</dd>
								</dl>
								<div class="max-h-64 overflow-auto whitespace-pre-wrap break-all p-2 font-mono" role="textbox" aria-readonly="true" aria-multiline="true" tabindex="0" aria-label={panelText('approval.arguments')}>{JSON.stringify(entry.item.arguments, null, 2)}</div>
								{#each entry.item.preview as part}
									{#if part.type === 'text'}<p>{part.text}</p>
									{:else}<div class="max-h-64 overflow-auto whitespace-pre-wrap break-all p-2 font-mono" role="textbox" aria-readonly="true" aria-multiline="true" aria-label={panelText('toolCall.result')} tabindex="0">{JSON.stringify(part, null, 2)}</div>{/if}
								{/each}
							</details>
							{/if}
						{:else}
							<ThinkingBlock text={entry.item.text} active={active && entry.item.active} animate={motionEnabled} />
						{/if}
					</div>
				</li>
			{/each}
		</ol>
		{#if onApprovalDecision}
			{#each unmatchedApprovals as approval (approval.callId)}
				<div class="px-3 pb-3"><ChatToolApproval {approval} busy={approvalBusy} onDecision={onApprovalDecision} /></div>
			{/each}
		{/if}
	</details>
{/if}

<style>
	.execution-timeline {
		margin: 0 0 0.75rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-lg);
		background: transparent;
	}
	:global(:root.light) .execution-timeline {
		border-color: var(--color-line-2);
		background: var(--color-surface-sunken);
	}
	:global(:root.light) .execution-timeline:not([open]),
	.execution-timeline:not([open]) {
		border-color: transparent;
		background: transparent;
	}
	summary {
		display: flex;
		align-items: center;
		gap: 0.45rem;
		padding: 0.5rem 0.65rem;
		min-height: var(--control-touch-height);
		overflow-wrap: anywhere;
		cursor: pointer;
		list-style: none;
		color: var(--color-ink-2);
		font-size: var(--type-support);
	}
	summary::-webkit-details-marker {
		display: none;
	}
	.timeline-dot {
		flex: 0 0 auto;
		width: 0.45rem;
		height: 0.45rem;
		border-radius: 50%;
		background: var(--color-state-info);
	}
	.summary-title {
		font-weight: 650;
		color: var(--color-ink-1);
	}
	.summary-chevron {
		flex-shrink: 0;
		color: var(--color-ink-2);
		transition: transform var(--motion-duration-fast) var(--motion-ease-standard);
	}
	details[open] > summary .summary-chevron {
		transform: rotate(180deg);
	}
	ol {
		margin: 0;
		padding: 0 0.65rem 0.65rem 1.35rem;
		list-style: none;
		/* 약 10줄(줄당 약 1.8rem)만 보이고 더 긴 기록은 이 영역 안에서 스크롤한다. */
		max-height: min(18rem, 50vh);
		overflow-y: auto;
		overscroll-behavior: contain;
	}
	li {
		position: relative;
		min-height: 1.8rem;
		padding: 0.12rem 0 0.42rem 0.7rem;
		border-left: 1px solid var(--color-line);
	}
	li:last-child {
		padding-bottom: 0;
	}
	.timeline-dot {
		/* Mark position is layout-owned; only the check glyph pops in place. */
		position: absolute;
		left: -0.26rem;
		top: 0.47rem;
		width: 0.44rem;
		height: 0.44rem;
		border: 2px solid var(--color-surface-sunken);
	}
	.timeline-check {
		position: absolute;
		left: -0.4rem;
		top: 0.4rem;
		color: var(--color-state-success);
		background: var(--color-surface-sunken);
	}
	li.live .timeline-dot {
		background: var(--color-accent);
		box-shadow: 0 0 0 3px color-mix(in oklab, var(--color-accent) 20%, transparent);
	}
	li.live .stage-label { color: var(--color-ink-0); font-weight: 600; }
	.stage-label {
		margin: 0.27rem 0;
		display: flex;
		align-items: center;
		gap: 0.35rem;
		color: var(--color-ink-2);
		font-size: 0.76rem;
	}
	.timeline-entry :global(.thinking-block),
	.timeline-entry :global(.tool-card) {
		margin: 0;
	}
	@media (prefers-reduced-motion: reduce) {
		.summary-chevron {
			transition: none;
		}
	}
</style>
