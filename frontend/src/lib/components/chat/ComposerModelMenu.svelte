<script lang="ts">
	import { tick } from 'svelte';
	import { t } from '$lib/i18n/ns/chat-panel';
	import { effortLabel } from '$lib/api/chatEffort';
	import type { AvailableModel } from '$lib/api/chatTree';
	import type { ModelTier } from '$lib/api/modelTiers';

	/**
	 * 입력창 오른쪽 아래의 모델·추론 강도 메뉴.
	 * 버튼은 "현재 모델 + 강도"를 보여주고, 메뉴는 빠른 모델 목록 → 강도 하위 화면 → 전체 모델 창 순서로 깊어진다.
	 */
	interface Props {
		/** 버튼에 보일 현재 모델 이름. */
		label: string;
		/** 빠른 선택 모델(현재 모델 포함, 최대 4개). */
		models: AvailableModel[];
		selectedId: number | null;
		/** Administrator tiers that currently have a usable model, each with the model it resolves to. */
		tiers?: { tier: ModelTier; primary: AvailableModel }[];
		selectedTier?: ModelTier | null;
		onSelectTier?: (tier: ModelTier) => void;
		effort: string | null;
		effortOptions: string[];
		/** 에이전트가 모델을 고정한 경우 — 강도만 바꿀 수 있다. */
		modelLocked?: boolean;
		/** 응답 생성 중 — 모델 전환은 막고 강도는 다음 요청용으로 바꿀 수 있다. */
		streaming?: boolean;
		isSelectable?: (model: AvailableModel) => boolean;
		onSelectModel: (model: AvailableModel) => void;
		onEffort: (value: string) => void;
		onMoreModels: () => void;
	}
	let {
		label,
		models,
		selectedId,
		tiers = [],
		selectedTier = null,
		onSelectTier,
		effort,
		effortOptions,
		modelLocked = false,
		streaming = false,
		isSelectable = () => true,
		onSelectModel,
		onEffort,
		onMoreModels
	}: Props = $props();

	const uid = $props.id();
	let open = $state(false);
	let view = $state<'main' | 'effort'>('main');
	let trigger = $state<HTMLButtonElement | null>(null);
	let menu = $state<HTMLDivElement | null>(null);

	const showEffort = $derived(effortOptions.length > 0);
	const currentEffort = $derived(effort ?? 'auto');
	const modelDisabled = $derived(modelLocked || streaming);

	function items(): HTMLButtonElement[] {
		return Array.from(menu?.querySelectorAll<HTMLButtonElement>('[role^="menuitem"]:not(:disabled)') ?? []);
	}

	async function focusFirst(preferSelected = true) {
		await tick();
		const list = items();
		(preferSelected ? list.find((item) => item.getAttribute('aria-checked') === 'true') : null)?.focus() ?? list[0]?.focus();
	}

	async function toggle() {
		open = !open;
		view = 'main';
		if (open) await focusFirst();
	}

	function close(restoreFocus = true) {
		open = false;
		view = 'main';
		if (restoreFocus) trigger?.focus();
	}

	async function showView(next: 'main' | 'effort') {
		view = next;
		await focusFirst();
	}

	function pickModel(model: AvailableModel) {
		if (modelDisabled || !isSelectable(model)) return;
		onSelectModel(model);
		close();
	}

	function pickTier(tier: ModelTier) {
		if (modelDisabled) return;
		onSelectTier?.(tier);
		close();
	}

	function pickEffort(value: string) {
		onEffort(value);
		close();
	}

	function more() {
		close(false);
		onMoreModels();
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') {
			event.preventDefault();
			event.stopPropagation();
			if (view === 'effort') void showView('main');
			else close();
			return;
		}
		if (event.key === 'Tab') {
			close(false);
			return;
		}
		if (view === 'main' && /^[1-4]$/.test(event.key)) {
			const model = models[Number(event.key) - 1];
			if (model) {
				event.preventDefault();
				pickModel(model);
			}
			return;
		}
		if (view === 'main' && event.key === 'ArrowRight' && document.activeElement?.getAttribute('data-submenu') === 'effort') {
			event.preventDefault();
			void showView('effort');
			return;
		}
		if (view === 'effort' && event.key === 'ArrowLeft') {
			event.preventDefault();
			void showView('main');
			return;
		}
		if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
		const list = items();
		if (!list.length) return;
		event.preventDefault();
		const current = list.indexOf(document.activeElement as HTMLButtonElement);
		const next =
			event.key === 'Home' ? 0
			: event.key === 'End' ? list.length - 1
			: (current + (event.key === 'ArrowUp' ? -1 : 1) + list.length) % list.length;
		list[next].focus();
	}
</script>

<div class="model-menu">
	<button
		bind:this={trigger}
		type="button"
		class="trigger"
		aria-haspopup="menu"
		aria-expanded={open}
		aria-controls={open ? `${uid}-menu` : undefined}
		title={t('input.modelMenu')}
		onclick={toggle}
	>
		<span class="name">{label}</span>
		{#if showEffort}<span class="effort" class:custom={currentEffort !== 'auto'}>{effortLabel(currentEffort)}</span>{/if}
	</button>

	{#if open}
		<button type="button" class="scrim" tabindex="-1" aria-label={t('input.close')} onclick={() => close()}></button>
		<!-- svelte-ignore a11y_interactive_supports_focus -->
		<div bind:this={menu} id={`${uid}-menu`} class="menu" role="menu" aria-label={t('input.modelMenu')} onkeydown={onKeydown}>
			{#if view === 'main'}
				{#if modelLocked}
					<p class="hint">{t('panel.model.agentControls')}</p>
				{/if}
				{#if tiers.length && onSelectTier}
					{#each tiers as entry (entry.tier)}
						{@const tierSelected = entry.tier === selectedTier}
						<button
							type="button"
							class="item"
							role="menuitemradio"
							aria-checked={tierSelected}
							disabled={!tierSelected && (modelDisabled || !isSelectable(entry.primary))}
							onclick={() => (tierSelected ? close() : pickTier(entry.tier))}
						>
							<span class="item-label">{t(`input.tier.${entry.tier}`)}</span>
							<span class="value">{entry.primary.display_name || entry.primary.model_name}</span>
							{#if tierSelected}
								<svg class="check" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round"></path></svg>
							{/if}
						</button>
					{/each}
					<div class="sep" role="separator"></div>
				{/if}
				{#each models as model, index (model.id)}
					{@const selected = model.id === selectedId && selectedTier === null}
					<button
						type="button"
						class="item"
						role="menuitemradio"
						aria-checked={selected}
						disabled={!selected && (modelDisabled || !isSelectable(model))}
						onclick={() => (selected ? close() : pickModel(model))}
					>
						<span class="item-label">{model.display_name || model.model_name}</span>
						{#if selected}
							<svg class="check" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>
						{:else}
							<kbd class="key" aria-hidden="true">{index + 1}</kbd>
						{/if}
					</button>
				{/each}
				{#if models.length}<div class="sep" role="separator"></div>{/if}
				{#if showEffort}
					<button type="button" class="item" role="menuitem" aria-haspopup="menu" data-submenu="effort" onclick={() => showView('effort')}>
						<span class="item-label">{t('input.reasoningEffort')}</span>
						<span class="value">{effortLabel(currentEffort)}</span>
						<svg class="chev" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round" /></svg>
					</button>
				{/if}
				<button type="button" class="item" role="menuitem" disabled={modelDisabled} onclick={more}>
					<span class="item-label">{t('input.moreModels')}</span>
					<svg class="chev" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 6l6 6-6 6" stroke-linecap="round" stroke-linejoin="round" /></svg>
				</button>
			{:else}
				<button type="button" class="item back" role="menuitem" onclick={() => showView('main')}>
					<svg class="chev" viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 6l-6 6 6 6" stroke-linecap="round" stroke-linejoin="round" /></svg>
					<span class="item-label">{t('input.reasoningEffort')}</span>
				</button>
				<div class="sep" role="separator"></div>
				{#each effortOptions as value (value)}
					{@const selected = value === currentEffort}
					<button type="button" class="item" role="menuitemradio" aria-checked={selected} onclick={() => pickEffort(value)}>
						<span class="item-label">{effortLabel(value)}</span>
						{#if selected}
							<svg class="check" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" aria-hidden="true"><path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" /></svg>
						{/if}
					</button>
				{/each}
			{/if}
		</div>
	{/if}
</div>

<style>
	.model-menu {
		position: relative;
		min-width: 0;
	}
	.trigger {
		display: inline-flex;
		align-items: center;
		gap: 0.4rem;
		max-width: 16rem;
		min-height: 2.1rem;
		padding: 0.3rem 0.6rem;
		border: 1px solid transparent;
		border-radius: 0.55rem;
		background: transparent;
		color: var(--color-ink-1);
		font-size: 0.8rem;
		font-weight: 600;
		cursor: pointer;
		white-space: nowrap;
		transition: background var(--motion-duration-fast) var(--motion-ease-standard), border-color var(--motion-duration-fast) var(--motion-ease-standard);
	}
	.trigger:hover,
	.trigger[aria-expanded='true'] {
		background: var(--color-surface-sunken);
		border-color: var(--color-line);
	}
	.trigger:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
	.name {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.effort {
		flex: 0 0 auto;
		color: var(--color-ink-2);
		font-weight: 500;
	}
	.effort.custom {
		color: var(--color-warm-text);
	}
	.scrim {
		position: fixed;
		inset: 0;
		z-index: 20;
		border: none;
		background: transparent;
	}
	.menu {
		position: absolute;
		bottom: calc(100% + 0.35rem);
		right: 0;
		z-index: 21;
		display: flex;
		flex-direction: column;
		gap: 0.08rem;
		min-width: 14rem;
		max-width: min(20rem, calc(100vw - 2rem));
		padding: 0.3rem;
		border: 1px solid var(--color-line);
		border-radius: 0.75rem;
		background: var(--color-surface-raised);
		box-shadow: 0 12px 32px color-mix(in oklab, var(--color-ink-0) 18%, transparent);
	}
	.hint {
		margin: 0;
		padding: 0.35rem 0.6rem 0.4rem;
		color: var(--color-ink-2);
		font-size: 0.72rem;
		line-height: 1.4;
	}
	.item {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		min-height: 2.1rem;
		padding: 0.35rem 0.6rem;
		border: none;
		border-radius: 0.45rem;
		background: transparent;
		color: var(--color-ink-0);
		font-size: 0.84rem;
		text-align: left;
		cursor: pointer;
	}
	.item:hover:not(:disabled),
	.item:focus-visible {
		outline: none;
		background: var(--color-surface-sunken);
	}
	.item:disabled {
		color: var(--color-ink-3);
		cursor: not-allowed;
		opacity: 0.6;
	}
	.item-label {
		flex: 1 1 auto;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.back .item-label {
		color: var(--color-ink-2);
		font-size: 0.76rem;
		font-weight: 600;
	}
	.value {
		color: var(--color-ink-2);
		font-size: 0.78rem;
	}
	.check {
		flex: 0 0 auto;
		color: var(--color-accent);
	}
	.key {
		flex: 0 0 auto;
		min-width: 1.1rem;
		color: var(--color-ink-2);
		font-family: inherit;
		font-size: 0.74rem;
		text-align: center;
	}
	.chev {
		flex: 0 0 auto;
		color: var(--color-ink-2);
	}
	.sep {
		height: 1px;
		margin: 0.2rem 0.3rem;
		background: var(--color-line);
	}
	:global(:root.light) .menu {
		border-color: var(--color-line-2);
	}
	@media (max-width: 47.9375rem) {
		.trigger {
			max-width: 9.5rem;
			min-height: 2.75rem;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.trigger { transition: none; }
	}
</style>
