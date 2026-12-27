<script lang="ts">
	import type { Snippet } from 'svelte';
	import { dialogFocus } from '$lib/utils/dialogFocus';
	import { t } from '$lib/i18n/ns/common';
	import { untrack } from 'svelte';
	import { sidebarExpanded } from '$lib/stores/sidebar';
	import { closeOnPagePress, createInsetPanel, type InsetPlan } from '$lib/utils/insetPanel';

	interface Props {
		open: boolean;
		title: string;
		subtitle?: string;
		onClose?: () => void;
		dismissible?: boolean;
		children: Snippet;
		footer?: Snippet;
	}

	let { open = $bindable(false), title, subtitle, onClose, dismissible = true, children, footer }: Props = $props();
	const componentId = $props.id();
	const titleId = `${componentId}-title`;

	function close() {
		if (!dismissible) return;
		open = false;
		onClose?.();
	}

	let viewportWidth = $state(typeof window === 'undefined' ? 0 : window.innerWidth);
	let frameEl = $state<HTMLElement | null>(null);
	let paneEl = $state<HTMLElement | null>(null);
	let plan = $state<InsetPlan>({ inset: false, width: 0, fold: false });
	const insetPane = createInsetPanel();

	$effect(() => {
		if (!open) {
			untrack(() => insetPane.release());
			return;
		}
		const viewport = viewportWidth;
		void $sidebarExpanded;
		untrack(() => {
			const next = insetPane.plan(viewport, null);
			if (next.inset !== plan.inset || next.width !== plan.width || next.fold !== plan.fold) plan = next;
		});
	});
	$effect(() => {
		const pane = paneEl;
		if (!pane || !plan.inset) {
			insetPane.reserve(0);
			return;
		}
		const measure = () => insetPane.reserve(pane.offsetWidth);
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(pane);
		return () => observer.disconnect();
	});
	$effect(() => {
		if (frameEl && plan.inset) return closeOnPagePress(frameEl, close);
	});
	$effect(() => () => insetPane.release());
	/** A pushing pane is not modal: focus still moves into it and returns to its opener. */
	$effect(() => {
		if (!paneEl || !plan.inset) return;
		const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		const pane = paneEl;
		queueMicrotask(() => { if (!pane.contains(document.activeElement)) pane.querySelector<HTMLElement>('[data-slide-over-close]')?.focus({ preventScroll: true }); });
		return () => queueMicrotask(() => {
			if (opener?.isConnected && !opener.inert && (document.activeElement === document.body || pane.contains(document.activeElement))) opener.focus({ preventScroll: true });
		});
	});
</script>

<svelte:window onresize={() => { viewportWidth = window.innerWidth; }} />

{#if open}
	<div
		bind:this={frameEl}
		use:dialogFocus={{ enabled: open && !plan.inset, onEscape: close }}
		class={plan.inset ? 'app-panel-frame app-panel-inset fixed z-[var(--z-panel)] flex justify-end' : 'fixed inset-0 z-[var(--z-modal)] flex justify-end'}
		style:width={plan.inset ? `${plan.width}px` : undefined}
		onkeydown={(event) => { if (plan.inset && event.key === 'Escape' && !event.defaultPrevented) close(); }}
		role="dialog"
		aria-modal={plan.inset ? undefined : 'true'}
		aria-labelledby={titleId}
		tabindex="-1"
	>
		{#if !plan.inset}
			<button
				type="button"
				class="material-scrim motion-fade absolute inset-0 cursor-default bg-surface-scrim"
				onclick={close}
				aria-label={t('dialog.close')}
				tabindex={dismissible ? 0 : -1}
				disabled={!dismissible}
				aria-hidden={!dismissible}
			></button>
		{/if}
		<aside bind:this={paneEl} class="motion-slide-left relative z-[1] flex h-full w-full min-w-0 max-w-3xl flex-col border-line bg-surface-raised {plan.inset ? 'overflow-hidden rounded-xl border' : 'border-l shadow-xl'}">
			<header class="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
				<div class="min-w-0">
					<h2 id={titleId} class="break-words text-lg font-semibold text-ink-0">{title}</h2>
					{#if subtitle}<p class="mt-1 break-all text-sm text-ink-2">{subtitle}</p>{/if}
				</div>
				<button type="button" data-slide-over-close class="min-h-11 min-w-11 rounded-md text-ink-2 hover:bg-surface-sunken" onclick={close} disabled={!dismissible} aria-label={t('dialog.close')}>
					<svg viewBox="0 0 24 24" class="mx-auto h-5 w-5" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
				</button>
			</header>
			<div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{@render children()}</div>
			{#if footer}<footer class="flex flex-wrap justify-end gap-2 border-t border-line px-5 py-3">{@render footer()}</footer>{/if}
		</aside>
	</div>
{/if}
