<script lang="ts">
	import { t } from '$lib/i18n/ns/chat-studio';
	import type { RunActivityItem } from '$lib/api/chatRunReducer';
	import type { ToolActivityItem } from '$lib/api/chatToolActivity';
	import { taskLabelForContext, taskLabelForStage, taskLabelForTool } from '$lib/api/chatTaskLabels';
	import ToolCategoryGroup from './ToolCategoryGroup.svelte';
	import ThinkingBlock from './ThinkingBlock.svelte';

	interface Props {
		items: RunActivityItem[];
		active?: boolean;
	}
	let { items, active = false }: Props = $props();

	type TimelineEntry =
		| { kind: 'item'; item: Exclude<RunActivityItem, { kind: 'tool' }> }
		| { kind: 'tool-group'; id: string; category: string; items: Extract<RunActivityItem, { kind: 'tool' }>[] };
	let open = $state(false);
	// 사용자가 직접 펼치거나 접으면 그 선택을 존중하고, 아니면 진행 중엔 펼치고 끝나면 접는다(Claude/ChatGPT 방식).
	let userToggled = false;
	let wasActive = false;
	$effect(() => {
		if (active && !wasActive) {
			open = true;
			userToggled = false;
		} else if (!active && wasActive && !userToggled) {
			open = false;
		}
		wasActive = active;
	});
	function onSummaryClick() {
		userToggled = true;
	}

	const orderedItems = $derived([...items].sort((left, right) => left.seq - right.seq));
	const taskItems = $derived(
		orderedItems.filter((item) => {
			if (item.kind === 'context') return active || item.phase === 'compacted';
			if (item.kind === 'tool' || item.kind === 'reasoning') return true;
			if (item.kind !== 'stage') return false;
			if (item.stage === 'awaiting_input') return true;
			return (
				item.stage === 'tool_execution' &&
				item.toolName !== null &&
				!orderedItems.some(
					(candidate) =>
						candidate.kind === 'tool' &&
						candidate.name === item.toolName &&
						candidate.seq > item.seq
				)
			);
		})
	);

	function stageLabel(item: Extract<RunActivityItem, { kind: 'stage' }>): string {
		return taskLabelForStage(item.stage, item.toolName) ?? t('executionTimeline.preparing');
	}

	function contextLabel(item: Extract<RunActivityItem, { kind: 'context' }>): string {
		return taskLabelForContext(item.phase, item.cause);
	}

	function isLive(item: RunActivityItem): boolean {
		if (!active) return false;
		return item.kind === 'stage' || (item.kind === 'context' && item.phase === 'compacting') || (item.kind === 'tool' && item.status === 'running');
	}

	function toolItem(item: Extract<RunActivityItem, { kind: 'tool' }>): ToolActivityItem {
		return {
			id: item.callId,
			name: item.name,
			args: JSON.stringify(item.arguments),
			result: item.content
				.filter((part) => part.type === 'text')
				.map((part) => part.text)
				.join('\n') || null,
			running: item.status === 'running',
			status: item.status === 'running' ? undefined : item.status,
			errorCode: item.errorCode,
			durationMs: item.durationMs,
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
	/** 진행 중 요약 줄에 보일 현재 단계 — 마지막 live 항목. */
	const liveLabel = $derived.by(() => {
		if (!active) return null;
		for (let index = orderedItems.length - 1; index >= 0; index--) {
			const item = orderedItems[index];
			if (item.kind === 'tool' && item.status === 'running') return taskLabelForTool(item.name);
			if (item.kind === 'stage') return taskLabelForStage(item.stage, item.toolName);
			if (item.kind === 'reasoning' && item.active) return t('executionTimeline.working');
		}
		return t('executionTimeline.working');
	});
	const elapsedSeconds = $derived.by(() => {
		if (active || orderedItems.length < 2) return null;
		const first = Date.parse(orderedItems[0].createdAt);
		const last = Date.parse(orderedItems[orderedItems.length - 1].createdAt);
		if (!Number.isFinite(first) || !Number.isFinite(last) || last <= first) return null;
		return Math.max(1, Math.round((last - first) / 1000));
	});
</script>

{#if entries.length}
	<details class="execution-timeline" bind:open>
		<summary aria-label={t('executionTimeline.openHistory')} onclick={onSummaryClick}>
			<span class="summary-mark" class:live={active} aria-hidden="true"></span>
			<span class="summary-title">{t('executionTimeline.history')}</span>
			<span class="summary-count">{t('executionTimeline.steps', { count: taskItems.length })}</span>
			{#if liveLabel}
				<span class="summary-live" aria-live="polite">{liveLabel}</span>
			{:else if elapsedSeconds !== null}
				<span class="summary-count">· {t('executionTimeline.elapsed', { seconds: elapsedSeconds })}</span>
			{/if}
			<svg class="summary-chevron" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
				<path d="M6 9l6 6 6-6" stroke-linecap="round" stroke-linejoin="round" />
			</svg>
		</summary>
		<ol aria-label={t('executionTimeline.history')}>
			{#each entries as entry (entry.kind === 'tool-group' ? entry.id : entry.item.id)}
				<li class:live={entry.kind === 'tool-group' ? entry.items.some((item) => isLive(item)) : isLive(entry.item)}>
					<div class="timeline-entry">
						{#if entry.kind === 'tool-group'}
							<ToolCategoryGroup
								category={entry.category}
								items={entry.items.map(toolItem)}
								active={active && entry.items.some((item) => item.status === 'running')}
							/>
						{:else if entry.item.kind === 'context'}
							<p class="stage-label">{contextLabel(entry.item)}</p>
						{:else if entry.item.kind === 'stage'}
							<p class="stage-label">{stageLabel(entry.item)}</p>
						{:else}
							<ThinkingBlock text={entry.item.text} active={entry.item.active} />
						{/if}
					</div>
				</li>
			{/each}
		</ol>
	</details>
{/if}

<style>
	.execution-timeline {
		margin: 0 0 0.75rem;
		border: 1px solid var(--color-line);
		border-radius: 0.65rem;
		background: color-mix(in oklab, var(--color-surface-sunken) 76%, transparent);
	}
	summary {
		display: flex;
		align-items: center;
		gap: 0.45rem;
		padding: 0.55rem 0.65rem;
		cursor: pointer;
		list-style: none;
		color: var(--color-ink-2);
		font-size: 0.75rem;
	}
	summary::-webkit-details-marker {
		display: none;
	}
	.summary-mark {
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
	.summary-count {
		color: var(--color-ink-2);
	}
	.summary-mark.live {
		background: var(--color-warm);
		animation: pulse 1.2s ease-in-out infinite;
	}
	.summary-live {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--color-ink-1);
	}
	@keyframes pulse {
		0%, 100% { opacity: 1; }
		50% { opacity: 0.35; }
	}
	.summary-chevron {
		margin-left: auto;
		color: var(--color-ink-2);
		transition: transform 0.15s ease;
	}
	details[open] .summary-chevron {
		transform: rotate(180deg);
	}
	ol {
		margin: 0;
		padding: 0 0.65rem 0.5rem;
		list-style: none;
		border-top: 1px solid var(--color-line);
	}
	/* 각 항목(그룹·추론·단계)이 자기 점/아이콘을 가지므로 바깥 레일 점은 두지 않는다. */
	li {
		position: relative;
		padding: 0.1rem 0;
	}
	.stage-label {
		display: flex;
		align-items: center;
		gap: 0.45rem;
	}
	.stage-label::before {
		content: '';
		flex: 0 0 auto;
		width: 0.4rem;
		height: 0.4rem;
		border-radius: 50%;
		background: var(--color-state-info);
	}
	li.live .stage-label::before {
		background: var(--color-warm);
		box-shadow: 0 0 0 3px color-mix(in oklab, var(--color-warm) 20%, transparent);
	}
	.stage-label {
		margin: 0.27rem 0;
		color: var(--color-ink-2);
		font-size: 0.76rem;
	}
	.timeline-entry :global(.thinking-block),
	.timeline-entry :global(.tool-card) {
		margin: 0;
	}
	/* 타임라인 안에서는 카드 속 카드를 만들지 않는다 — 그룹/추론은 테두리 없이 줄로 읽힌다. */
	.timeline-entry :global(.tool-category),
	.timeline-entry :global(.think) {
		border: none;
		background: transparent;
	}
	.timeline-entry :global(.tool-category > summary),
	.timeline-entry :global(.think-head) {
		padding-inline: 0;
	}
	.timeline-entry :global(.think) {
		margin: 0;
	}
	.timeline-entry :global(.think-body) {
		border-top: none;
		padding: 0 0 0.35rem 1.4rem;
	}
	.timeline-entry :global(.tool-list) {
		border-top: none;
		padding: 0.15rem 0 0.35rem;
	}
	@media (prefers-reduced-motion: reduce) {
		.summary-chevron {
			transition: none;
		}
		.summary-mark.live {
			animation: none;
		}
	}
</style>
