<script lang="ts" module>
	export interface Notice {
		/** What "1 week" mutes. */
		kind: string;
		/** What closing hides until the next sign-in. A notice with several keys shows while any is open. */
		keys: string[];
		tone: 'info' | 'warning';
		lines: string[];
		actions?: { label: string; ariaLabel?: string; onclick: () => void }[];
		/** Announced at once, listed first and never muted for a week. */
		urgent?: boolean;
		/** data-tour anchor. */
		tour?: string;
	}
</script>

<script lang="ts">
	import Button from './Button.svelte';
	import { t } from '$lib/i18n/ns/common';
	import { auth } from '$lib/stores/auth';
	import { closeNotice, noticeHidden, snoozeNotice } from '$lib/utils/noticeDismissals.svelte';

	let { notices, limit = 1, ondismiss }: { notices: Notice[]; limit?: number; ondismiss?: () => void } = $props();
	let expanded = $state(false);
	const open = $derived(notices
		.filter((notice) => notice.keys.some((key) => !noticeHidden($auth, notice.kind, key)))
		.sort((a, b) => Number(!!b.urgent) - Number(!!a.urgent)));
	// One notice at a time keeps the toolbar free; two urgent ones are both shown.
	const visible = $derived(Math.max(limit, Math.min(2, open.filter((notice) => notice.urgent).length)));
	const shown = $derived(expanded ? open : open.slice(0, visible));

	function close(notice: Notice) {
		closeNotice($auth, notice.keys);
		ondismiss?.();
	}

	function snooze(notice: Notice) {
		snoozeNotice($auth, notice.kind);
		ondismiss?.();
	}

	/** Joins the column of the global toasts so that the two never cover each other. */
	function toToastColumn(node: HTMLElement) {
		document.getElementById('toast-notices')?.appendChild(node);
		return { destroy: () => node.remove() };
	}
</script>

<div class="contents">
	<div use:toToastColumn class="notice-toasts" class:urgent={open.some((notice) => notice.urgent)} role="region" aria-label={t('notices.region')} aria-live="polite" hidden={!open.length}>
		{#each shown as notice (notice.kind + notice.keys.join())}
			<div class="notice notice-{notice.tone}" role={notice.urgent ? 'alert' : undefined} data-tour={notice.tour}>
				<span class="notice-icon" aria-hidden="true">{notice.tone === 'warning' ? '⚠' : 'ℹ'}</span>
				<div class="min-w-0 flex-1">
					{#each notice.lines as line (line)}<p class="break-words">{line}</p>{/each}
					<div class="mt-1.5 flex flex-wrap items-center gap-1.5">
						{#each notice.actions ?? [] as action (action.label)}
							<Button variant="secondary" size="sm" ariaLabel={action.ariaLabel} onclick={action.onclick}>{action.label}</Button>
						{/each}
						{#if !notice.urgent}<Button variant="link" size="sm" onclick={() => snooze(notice)}>{t('notices.snooze')}</Button>{/if}
					</div>
				</div>
				<button type="button" class="notice-close" aria-label={t('toast.dismiss')} onclick={() => close(notice)}>×</button>
			</div>
		{/each}
		{#if open.length > visible}
			<div class="self-end">
				<Button variant="secondary" size="sm" onclick={() => (expanded = !expanded)}>{expanded ? t('notices.fewer') : t('notices.more', { count: open.length - visible })}</Button>
			</div>
		{/if}
	</div>
</div>

<style>
	.notice-toasts {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		max-height: 60dvh;
		overflow-y: auto;
		pointer-events: auto;
	}
	.notice-toasts[hidden] { display: none; }
	.notice-toasts.urgent { order: -1; }
	/* A running tutorial must be able to reach what it points at. */
	:global(body.driver-active) .notice-toasts { display: none; }
	.notice {
		display: flex;
		flex: none;
		align-items: flex-start;
		gap: 0.625rem;
		padding: 0.625rem 0.75rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-lg);
		background: var(--color-surface-raised);
		box-shadow: var(--shadow-overlay-compact);
		color: var(--color-ink-0);
		font-size: var(--type-support);
	}
	.notice-info { border-color: color-mix(in oklab, var(--color-state-info) 45%, var(--color-line)); }
	.notice-warning { border-color: color-mix(in oklab, var(--color-state-warning) 55%, var(--color-line)); }
	.notice-info .notice-icon { color: var(--color-state-info); }
	.notice-warning .notice-icon { color: var(--color-state-warning); }
	.notice-icon { flex: none; font-weight: 700; }
	.notice-close { flex: none; min-width: 1.75rem; min-height: 1.75rem; color: var(--color-ink-2); font-size: 1.125rem; line-height: 1; }
	.notice-close:hover { color: var(--color-ink-0); }
	@media (max-width: 767px), (pointer: coarse) {
		.notice-close { min-width: var(--control-touch-height); min-height: var(--control-touch-height); }
	}
</style>
