<script lang="ts">
	import Button from '$lib/components/ui/Button.svelte';
	import { t } from '$lib/i18n/ns/tutorial';
	import { passStep, previousStep, retryStep, returnToStep, stopTour, tourView } from './engine';
	import { kindLabel } from './notes';
	import { TOUR_POLICY } from './policy';
	import { realRun } from './run';
	import { getTour, tours } from './tours';

	/** Distance to the window edges in px; the top leaves the app header free. The style below uses the same values. */
	const INSET = { left: 16, right: 16, bottom: 16, top: 64 };

	// Always on screen while a guide runs, in both modes: a frame around the window and this label. A note replaces
	// the highlight when a step cannot point at anything, and leaves the page usable.
	const view = $derived($tourView);
	const real = $derived(view?.mode === 'real');
	const label = $derived(tours.find((entry) => entry.id === view?.tourId)?.label ?? '');
	const step = $derived(view?.note ? getTour(view.tourId)?.steps[view.index] ?? null : null);
	const kind = $derived(view ? TOUR_POLICY[view.tourId].kind : undefined);
	const left = $derived($realRun?.resources.filter((row) => !row.deleted) ?? []);
	const last = $derived(view ? view.index >= view.total - 1 : false);
	const CORNERS = ['bottom-left', 'bottom-right', 'top-right', 'top-left'] as const;
	let corner = $state<(typeof CORNERS)[number]>('bottom-left');
	let sign = $state<HTMLElement>();

	// The bubble goes wherever its target is, so the sign moves out of its way: never over the bubble, and over a
	// control of the target only when no corner is free. It stays put as long as its place is free.
	function place(): void {
		if (!sign) return;
		const { width, height } = sign.getBoundingClientRect();
		const { left, top, right, bottom } = INSET;
		const covers = (at: (typeof CORNERS)[number], box: DOMRect) => {
			const x = at.endsWith('left') ? left : innerWidth - right - width;
			const y = at.startsWith('top') ? top : innerHeight - bottom - height;
			return box.width > 0 && x < box.right + 4 && x + width > box.left - 4 && y < box.bottom + 4 && y + height > box.top - 4;
		};
		const bubble = document.querySelector('.driver-popover')?.getBoundingClientRect();
		const target = document.querySelector('.driver-active-element');
		const controls = target ? [target, ...target.querySelectorAll('button, a, input, select, textarea')]
			.filter((node) => node.matches('button, a, input, select, textarea')).map((node) => node.getBoundingClientRect()) : [];
		const cost = (at: (typeof CORNERS)[number]) => (bubble && covers(at, bubble) ? 1000 : 0) + controls.filter((box) => covers(at, box)).length;
		let best = corner;
		for (const at of CORNERS) if (cost(at) < cost(best)) best = at;
		if (best !== corner) corner = best;
	}

	$effect(() => {
		if (!view) { corner = 'bottom-left'; return; }
		const timer = setInterval(place, 150);
		return () => clearInterval(timer);
	});

	const noteText = $derived.by(() => {
		const note = view?.note;
		if (!note) return '';
		return t(`note.${note.reason}`, {
			detail: note.detail, name: note.detail, steps: note.detail, kind: kind ? kindLabel(kind) : '',
		});
	});
</script>

{#if view}
	<div class="frame frame--{view.mode}" aria-hidden="true" data-tour-ui></div>
	<section bind:this={sign} class="sign sign--{view.mode} sign--{corner}" aria-label={t('mode.sign')} data-tour-ui data-testid="tour-mode-sign" data-mode={view.mode}>
		<div class="head">
			<span class="badge badge--{view.mode}">{t(real ? 'mode.real' : 'mode.practice')}</span>
			<span class="label">{label} · {view.index + 1}/{view.total}</span>
			<button type="button" class="end" onclick={() => stopTour()}>{t('mode.end')}</button>
		</div>
		<p class="hint">{t(real ? 'mode.realHint' : 'mode.practiceHint')}{#if real && $realRun?.project}{' '}{t('choice.realScope', { project: $realRun.project })}{/if}</p>
		{#if view.note && step}
			<div class="note" role="status" data-testid="tour-note" data-reason={view.note.reason}>
				<p class="title">{step.title}</p>
				<p>{step.realDescription ?? step.description}</p>
				<p class="reason">{noteText}</p>
				<div class="actions">
					{#if view.note.returnTo}<Button size="sm" variant="primary" onclick={() => void returnToStep()}>{t('mode.back')}</Button>{/if}
					{#if view.note.reason !== 'noResource' && view.note.reason !== 'skippedEnd' && !view.note.returnTo}
						<Button size="sm" variant="outline" onclick={() => void retryStep()}>{t('mode.retry')}</Button>
					{/if}
					<Button size="sm" variant={view.note.returnTo ? 'outline' : 'secondary'} onclick={() => void passStep()}>
						{view.note.reason === 'skippedEnd' || (last && view.note.reason === 'noResource') ? t('engine.complete') : view.note.reason === 'noResource' ? t('engine.next') : t('real.skip')}
					</Button>
					{#if view.index > 0}<Button size="sm" variant="subtle" onclick={() => void previousStep()}>{t('mode.previous')}</Button>{/if}
				</div>
			</div>
		{/if}
		{#if real && left.length > 0}
			<details class="created" open={!!view.note}>
				<summary>{t('mode.created', { count: left.length })}</summary>
				<ul>
					{#each left as row (`${row.kind}/${row.id}`)}
						<li>
							<span class="min-w-0 break-words">{kindLabel(row.kind)}: {row.name}</span>
							{#if row.status}<span class="status" title={t('real.status', { name: row.name, status: row.status })}>{row.status}</span>{/if}
							{#if view.note}<a href={row.href}>{t('summary.open')}</a>{/if}
						</li>
					{/each}
				</ul>
			</details>
		{/if}
	</section>
{/if}

<style>
	/* The guide's overlay is at 10000 and switches pointer input off below it; the sign stays above and usable. */
	.frame { position: fixed; inset: 0; z-index: 10001; pointer-events: none !important; border: 3px solid var(--color-action-warm); }
	.frame--practice { border-color: var(--color-state-info); border-style: dashed; }
	.sign {
		position: fixed;
		z-index: 10002;
		width: min(24rem, calc(100vw - 2rem));
		max-height: min(28rem, calc(100dvh - 5rem));
		overflow-y: auto;
		padding: 0.75rem;
		border: 1px solid var(--color-action-warm);
		border-radius: var(--radius-xl);
		background: var(--color-surface-raised);
		color: var(--color-ink-1);
		box-shadow: var(--shadow-restraint);
		font-size: var(--type-support);
		line-height: 1.5;
	}
	.sign--bottom-left { left: 1rem; bottom: calc(1rem + env(safe-area-inset-bottom)); }
	.sign--bottom-right { right: 1rem; bottom: calc(1rem + env(safe-area-inset-bottom)); }
	.sign--top-left { left: 1rem; top: 4rem; }
	.sign--top-right { right: 1rem; top: 4rem; }
	.sign--practice { border-color: var(--color-state-info); }
	:global(body.driver-active) .sign, :global(body.driver-active) .sign :global(*) { pointer-events: auto; }
	.head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.5rem; }
	.badge { flex: none; padding: 0.0625rem 0.5rem; border-radius: var(--radius-sm); font-weight: 700; }
	.badge--real { background: var(--color-action-warm); color: var(--color-action-on-warm); }
	.badge--practice { border: 1px dashed var(--color-state-info); color: var(--color-state-info-text); }
	.label { flex: 1 1 8rem; min-width: 0; color: var(--color-ink-0); font-weight: 600; overflow-wrap: anywhere; }
	.end { min-height: var(--control-height); padding-inline: 0.375rem; border-radius: var(--radius-md); color: var(--color-ink-1); text-decoration: underline; text-underline-offset: 2px; }
	.end:hover { color: var(--color-ink-0); }
	.end:focus-visible, .created summary:focus-visible, .created a:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-sm); }
	.hint { margin-top: 0.125rem; overflow-wrap: anywhere; }
	.note { margin-top: 0.625rem; padding-top: 0.625rem; border-top: 1px solid var(--color-line); }
	.title { color: var(--color-ink-0); font-size: var(--type-body); font-weight: 600; }
	.reason { margin-top: 0.375rem; color: var(--color-state-warning-text); font-weight: 600; overflow-wrap: anywhere; }
	.actions { display: flex; flex-wrap: wrap; gap: 0.375rem; margin-top: 0.625rem; }
	.created { margin-top: 0.5rem; }
	.created summary { cursor: pointer; color: var(--color-ink-0); font-weight: 600; }
	.created li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.125rem 0.5rem; margin-top: 0.25rem; }
	.created a { color: var(--color-ink-0); text-decoration: underline; text-underline-offset: 2px; }
	.status { padding-inline: 0.375rem; border-radius: var(--radius-sm); background: var(--color-surface-sunken); font-family: var(--font-mono); font-size: var(--type-identifier); }

	/* Bubbles of driver.js live in <body>. */
	:global(.driver-popover.afterglow-tour .tour-badge) { display: inline-block; margin: 0 2rem 0.5rem 0; padding: 0.0625rem 0.5rem; border-radius: var(--radius-sm); font-size: 0.75rem; font-weight: 700; line-height: 1.5; }
	:global(.driver-popover.afterglow-tour .tour-badge--real) { background: var(--color-action-warm); color: var(--color-action-on-warm); }
	:global(.driver-popover.afterglow-tour .tour-badge--practice) { border: 1px dashed var(--color-state-info); color: var(--color-state-info-text); }
	:global(.driver-popover.afterglow-tour .tour-note) { margin: 0.5rem 0 0; padding: 0.375rem 0.5rem; border-radius: var(--radius-md); background: var(--color-surface-sunken); color: var(--color-ink-0); font-weight: 600; overflow-wrap: anywhere; }
	:global(.driver-popover.afterglow-tour .tour-note--danger) { background: color-mix(in oklab, var(--color-state-danger) 14%, var(--color-surface-raised)); color: var(--color-state-danger-text); }
	:global(.driver-popover.afterglow-tour .tour-note--warning) { color: var(--color-state-warning-text); }
	:global(.driver-popover.afterglow-tour .tour-note--create) { background: color-mix(in oklab, var(--color-warm) 14%, var(--color-surface-raised)); }
</style>
