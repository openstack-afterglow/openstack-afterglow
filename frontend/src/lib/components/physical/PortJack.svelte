<script lang="ts">
	import { t } from '$lib/i18n/ns/physical-ports';
	import { connector, jackState, speedLabel, speedTier, SPEED_TONE } from './ports';

	interface Props {
		/** Full port name, e.g. "Te1/0/4" or "eno1". */
		name: string;
		speedMbps?: number | null;
		state?: string | null;
		/** Observed traffic (lit activity LED). Null rates never count as activity. */
		active?: boolean;
		selected?: boolean;
		/** Short visible label under the jack; the accessible label always uses `name`. */
		label?: string | null;
		/** Cable anchor id used by the path view to route cables between exact ports. */
		anchor?: string;
		/** Extra accessible description, e.g. "LLDP-verified cable to Te1/0/4". */
		description?: string;
		/** Tiny second label line, e.g. the access VLAN "20" or "T" for a trunk (details stay in `description`). */
		badge?: string | null;
		/** Dimmed while a filter (for example a VLAN id) does not match this port. */
		muted?: boolean;
		size?: 'sm' | 'md';
		tabindex?: number;
		onselect?: () => void;
		onkeydown?: (event: KeyboardEvent) => void;
	}

	let { name, speedMbps = null, state = null, active = false, selected = false, label = null, anchor, description, badge = null, muted = false, size = 'md', tabindex, onselect, onkeydown }: Props = $props();

	const link = $derived(jackState(state));
	const tier = $derived(speedTier(speedMbps));
	const kind = $derived(connector(speedMbps));
	const speed = $derived(speedLabel(speedMbps));
	const tone = $derived(link === 'down' ? 'var(--color-state-danger)' : SPEED_TONE[tier]);
	const aria = $derived(
		[name, speed ?? t('speedUnknown'), t(`state.${link}`), active ? t('active') : null, description].filter(Boolean).join(', '),
	);
</script>

{#snippet glyph()}
	<svg class="glyph" viewBox="0 0 28 24" aria-hidden="true">
		{#if kind === 'sfp'}
			<rect x="1.5" y="3" width="25" height="15" rx="1.5" class="body" />
			<rect x="5" y="6.5" width="18" height="8" rx="1" class="socket" />
			<rect x="11" y="19.5" width="6" height="2.5" rx="1" class="led" class:lit={link === 'up'} />
		{:else}
			<rect x="1.5" y="2" width="25" height="20" rx="2" class="body" />
			<path d="M 6 7 H 22 V 15 H 18 V 18 H 10 V 15 H 6 Z" class="socket" />
			<rect x="3.5" y="3.5" width="4" height="2.5" rx="0.8" class="led" class:lit={link === 'up'} />
			<rect x="20.5" y="3.5" width="4" height="2.5" rx="0.8" class="led activity" class:lit={link === 'up' && active} />
		{/if}
		{#if link === 'down'}
			<path d="M 10 7.5 L 18 14.5 M 18 7.5 L 10 14.5" class="mark" />
		{:else if link === 'unknown'}
			<text x="14" y="14.5" text-anchor="middle" class="mark-text">?</text>
		{/if}
	</svg>
{/snippet}

<span class="jack jack-{size}" class:muted style:--jack-tone={tone} data-link={link} data-speed={tier}>
	{#if onselect}
		<button type="button" class="hit" class:selected aria-label={aria} aria-pressed={selected} title={aria} data-port-anchor={anchor} {tabindex} onclick={onselect} {onkeydown}>
			{@render glyph()}
		</button>
	{:else}
		<span class="hit" role="img" aria-label={aria} title={aria} data-port-anchor={anchor}>{@render glyph()}</span>
	{/if}
	{#if label}<span class="label" aria-hidden="true">{label}</span>{/if}
	{#if badge}<span class="badge" aria-hidden="true">{badge}</span>{/if}
</span>

<style>
	.jack { display: inline-flex; flex-direction: column; align-items: center; gap: 0.125rem; min-width: 0; }
	.hit { display: inline-flex; align-items: center; justify-content: center; border-radius: var(--radius-sm, 0.25rem); background: transparent; border: 1px solid transparent; padding: 0.125rem; line-height: 0; }
	button.hit { cursor: pointer; min-width: 2.25rem; min-height: 2rem; }
	button.hit:hover { border-color: var(--color-line-2); }
	button.hit:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.hit.selected { border-color: var(--color-action-warm); background: var(--color-surface-raised); }
	.glyph { width: 1.75rem; height: 1.5rem; }
	.jack-sm .glyph { width: 1.375rem; height: 1.125rem; }
	.body { fill: var(--color-surface-sunken); stroke: var(--jack-tone); stroke-width: 1.5; }
	[data-link='unknown'] .body { stroke-dasharray: 2 2; }
	[data-link='down'] .body { fill: var(--color-surface-base); }
	.socket { fill: var(--color-ink-0, var(--color-ink-1)); opacity: 0.55; }
	[data-link='up'] .socket { fill: var(--jack-tone); opacity: 0.35; }
	.led { fill: var(--color-line-2); }
	.led.lit { fill: var(--jack-tone); }
	.led.activity.lit { fill: var(--color-state-success); animation: blink 1.2s steps(2, jump-none) infinite; }
	.mark { stroke: var(--color-state-danger); stroke-width: 2; stroke-linecap: round; }
	.mark-text { fill: var(--color-ink-2); font: 700 0.5rem var(--font-mono); }
	.label { font: 0.625rem/1 var(--font-mono); color: var(--color-ink-2); max-width: 4.5rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.badge { font: 600 0.5625rem/1 var(--font-mono); color: var(--color-ink-1); max-width: 4.5rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.muted { opacity: 0.35; }
	@keyframes blink { 50% { opacity: 0.35; } }
	@media (prefers-reduced-motion: reduce) { .led.activity.lit { animation: none; } }
</style>
