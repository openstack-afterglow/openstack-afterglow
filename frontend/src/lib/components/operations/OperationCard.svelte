<script lang="ts">
	import type { Snippet } from 'svelte';
	import { Button } from '$lib/components/ui';
	import { goto } from '$app/navigation';
	import { t } from '$lib/i18n/ns/operations';
	import type { CardTone } from '$lib/operations/view';

	/** The one look of every operation card. It only shows what it is given and never works out a state. */
	interface Props {
		title: string;
		name?: string;
		headline: string;
		tone: CardTone;
		active?: boolean;
		state?: string;
		steps?: { position: number; total: number; done?: boolean } | null;
		positionText?: string;
		/** Only a percentage that the provider reports. */
		percent?: number | null;
		elapsed?: string | null;
		message?: string | null;
		hint?: string | null;
		folded: boolean;
		foldLabel?: string;
		unfoldLabel?: string;
		ontoggle: () => void;
		/** Missing while the operation may not be put away. */
		ondismiss?: () => void;
		dismissLabel?: string;
		onretry?: () => void;
		retryLabel?: string;
		href?: string | null;
		hrefLabel?: string;
		ondetails?: () => void;
		detailsLabel?: string;
		children?: Snippet;
	}
	let {
		title, name = '', headline, tone, active = false, state, steps = null, positionText, percent = null, elapsed = null, message = null, hint = null,
		folded, foldLabel, unfoldLabel, ontoggle, ondismiss, dismissLabel, onretry, retryLabel, href = null, hrefLabel, ondetails, detailsLabel, children,
	}: Props = $props();

	const TEXT: Record<CardTone, string> = {
		neutral: 'text-ink-0', info: 'text-ink-0', success: 'text-state-success-text', warning: 'text-state-warning-text', danger: 'text-state-danger-text',
	};
	const finished = $derived(tone === 'success');
	function segment(index: number): string {
		if (!steps) return '';
		if (finished || index + 1 < steps.position || (steps.done && index + 1 === steps.position)) return finished ? 'bg-state-success' : 'bg-accent';
		if (index + 1 !== steps.position) return 'bg-surface-sunken';
		if (tone === 'danger') return 'bg-state-danger';
		if (tone === 'warning') return 'bg-state-warning';
		return `bg-accent ${active ? 'motion-safe:animate-pulse' : ''}`;
	}
	function follow(event: MouseEvent): void {
		if (!href || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		event.preventDefault();
		void goto(href);
	}
</script>

<article class="rounded-xl border border-line-2 bg-surface-raised p-4 text-sm text-ink-0 shadow-[var(--shadow-restraint)] max-md:p-3" aria-label={`${title}: ${name}`} data-state={state}>
	<div class="flex items-start justify-between gap-x-3 gap-y-1">
		<div class="min-w-0">
			<p class="font-medium">{title}</p>
			{#if name}<p class="break-words text-ink-2" class:line-clamp-1={folded}>{name}</p>{/if}
		</div>
		<div class="flex shrink-0 flex-wrap justify-end gap-1">
			<Button variant="ghost" size="sm" ariaExpanded={!folded} onclick={ontoggle}>{folded ? unfoldLabel ?? t('expand') : foldLabel ?? t('collapse')}</Button>
			{#if ondismiss}<Button variant="ghost" size="sm" ariaLabel={`${dismissLabel ?? t('dismiss')}${name ? `: ${name}` : ''}`} onclick={ondismiss}>{dismissLabel ?? t('dismiss')}</Button>{/if}
		</div>
	</div>
	<p class="mt-2 break-words font-medium max-md:mt-1 {TEXT[tone]}" class:line-clamp-2={folded} role="status" aria-live="polite" aria-atomic="true">{headline}</p>
	{#if !folded}
		{#if steps && steps.total <= 12}
			<div class="mt-3 flex gap-1" aria-hidden="true">
				{#each { length: steps.total } as _, index (index)}<span class="h-1 flex-1 rounded-full {segment(index)}"></span>{/each}
			</div>
		{/if}
		{#if steps || elapsed || percent !== null}
			<div class="mt-1 flex flex-wrap justify-between gap-2 text-xs text-ink-2">
				<span class="tabular-nums">{steps ? positionText ?? t('step', { current: steps.position, total: steps.total }) : percent !== null ? t('percent', { percent: Math.round(percent) }) : ''}</span>
				{#if elapsed}<span class="tabular-nums">{elapsed}</span>{/if}
			</div>
		{/if}
		{#if message}<p class="mt-2 break-words text-ink-1">{message}</p>{/if}
		{#if hint}<p class="mt-1 break-words text-ink-2">{hint}</p>{/if}
		{@render children?.()}
		{#if onretry || ondetails || href}
			<div class="mt-2 flex flex-wrap justify-end gap-1">
				{#if onretry}<Button variant="ghost" size="sm" onclick={onretry}>{retryLabel ?? t('retry')}</Button>{/if}
				{#if ondetails}<Button variant="ghost" size="sm" onclick={ondetails}>{detailsLabel ?? t('open')}</Button>{/if}
				{#if href}<Button variant="ghost" size="sm" {href} onclick={follow}>{hrefLabel ?? t('open')}</Button>{/if}
			</div>
		{/if}
	{/if}
</article>
