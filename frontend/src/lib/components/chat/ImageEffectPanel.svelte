<script lang="ts">
	/** Development-only tuning panel for the image wait and arrival. Never part of a production build. */
	import { onMount } from 'svelte';
	import { PARAM_ROWS, PATTERNS, REVEALS, SUITED_REVEAL, defaultParams, type EffectParams, type PatternName, type RevealName } from '$lib/imageEffect/config';
	import { effectSettings, isChanged, resetPattern, setParam } from '$lib/imageEffect/settings';
	import { onArrival } from '$lib/imageEffect/stage';
	import { resolvedTheme, theme, type ThemePreference } from '$lib/stores/theme';
	import ImageEffectBox from './ImageEffectBox.svelte';

	const PATTERN_NAMES: Record<PatternName, string> = {
		ripple: 'Ripple', fbm: 'fBm breath', helix: 'Double helix', grain: 'Static grain', spiral: 'Spiral arms',
		warp: 'Domain warp', plasma: 'Sine plasma', band: 'Light band', snow: 'Snowflakes'
	};
	const REVEAL_NAMES: Record<RevealName, string> = {
		lens: 'Fisheye lens', halftone: 'Halftone grow', unzip: 'Unzip', denoise: 'Denoise', spiralWipe: 'Spiral wipe',
		dissolve: 'Noise dissolve', interference: 'Interference', stream: 'Top-down stream', cell: 'Cell bloom'
	};

	let open = $state(false);
	let sample = $state('');
	let round = $state(0);
	let failed = $state(false);
	let run = $state<{ p: number } | null>(null);
	let frame = 0;

	const pattern = $derived($effectSettings.pattern);
	const reveal = $derived($effectSettings.reveal);
	const values = $derived($effectSettings.params[pattern]);
	const changed = $derived(isChanged(pattern, $effectSettings));

	const tabX = (index: number) => 72 + (index + 0.5) * (756 / 9);
	const revealX = (index: number) => (index + 0.5) * 100;
	const wire = (from: number, to: number) => `M ${tabX(from)} 0 C ${tabX(from)} 30, ${revealX(to)} 18, ${revealX(to)} 48`;

	function choose(name: PatternName) {
		effectSettings.update((state) => ({ ...state, pattern: name, reveal: SUITED_REVEAL[name] }));
	}
	function tabKey(event: KeyboardEvent, index: number) {
		const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		event.preventDefault();
		const next = (index + step + PATTERNS.length) % PATTERNS.length;
		choose(PATTERNS[next]);
		(event.currentTarget as HTMLElement).parentElement?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
	}
	function put(key: keyof EffectParams, raw: string, min: number, max: number) {
		const value = Number(raw);
		if (raw !== '' && Number.isFinite(value) && value >= min && value <= max) setParam(pattern, key, value);
	}
	const restore = (key: keyof EffectParams) => setParam(pattern, key, defaultParams(pattern)[key]);

	/** A locally drawn stand-in for a generated picture. */
	function mockPicture(): string {
		const canvas = document.createElement('canvas');
		canvas.width = 600;
		canvas.height = 772;
		const context = canvas.getContext('2d');
		if (!context) return '';
		const sky = context.createLinearGradient(0, 0, 0, 772);
		sky.addColorStop(0, 'rgb(29 43 100)');
		sky.addColorStop(0.6, 'rgb(248 161 112)');
		sky.addColorStop(1, 'rgb(43 88 118)');
		context.fillStyle = sky;
		context.fillRect(0, 0, 600, 772);
		context.fillStyle = 'rgb(255 241 193)';
		context.beginPath();
		context.arc(300, 330, 120, 0, Math.PI * 2);
		context.fill();
		context.strokeStyle = 'rgb(255 255 255 / 0.55)';
		context.lineWidth = 3;
		for (let x = 0; x <= 600; x += 50) { context.beginPath(); context.moveTo(x, 500); context.lineTo(x * 2 - 300, 772); context.stroke(); }
		return canvas.toDataURL('image/png');
	}
	function restart() {
		sample = '';
		failed = false;
		round += 1;
	}
	function arrive() {
		sample = mockPicture();
	}

	onMount(() => {
		const stop = onArrival((_, ms) => {
			cancelAnimationFrame(frame);
			const started = performance.now();
			const step = (now: number) => {
				const p = Math.min(1, (now - started) / ms);
				run = p < 1 ? { p } : null;
				if (p < 1) frame = requestAnimationFrame(step);
			};
			frame = requestAnimationFrame(step);
		});
		return () => { stop(); cancelAnimationFrame(frame); };
	});
	const point = $derived.by(() => {
		if (!run) return null;
		const from = PATTERNS.indexOf(pattern), to = REVEALS.indexOf(reveal);
		const t = run.p, u = 1 - t;
		const at = (a: number, b: number, c: number, d: number) => u * u * u * a + 3 * u * u * t * b + 3 * u * t * t * c + t * t * t * d;
		return { x: at(tabX(from), tabX(from), revealX(to), revealX(to)), y: at(0, 30, 18, 48) };
	});
</script>

<div class="fx">
	{#if open}
		<section class="panel" aria-label="Image effect settings">
			<div class="tabs" role="tablist" aria-label="Loading pattern">
				{#each PATTERNS as name, index (name)}
					<button type="button" role="tab" aria-selected={pattern === name} tabindex={pattern === name ? 0 : -1} onclick={() => choose(name)} onkeydown={(event) => tabKey(event, index)}>{PATTERN_NAMES[name]}</button>
				{/each}
			</div>
			<svg class="wires" viewBox="0 0 900 48" preserveAspectRatio="none" aria-hidden="true">
				{#each PATTERNS as name, index (name)}
					<path class:current={pattern === name} d={wire(index, REVEALS.indexOf(pattern === name ? reveal : SUITED_REVEAL[name]))} />
				{/each}
				{#if run && point}
					<path class="run" pathLength="1" stroke-dasharray="{run.p} 1" d={wire(PATTERNS.indexOf(pattern), REVEALS.indexOf(reveal))} />
					<circle cx={point.x} cy={point.y} r="3" />
				{/if}
			</svg>
			<div class="reveals" role="group" aria-label="Reveal">
				{#each REVEALS as name (name)}
					<button type="button" aria-pressed={reveal === name} onclick={() => effectSettings.update((state) => ({ ...state, reveal: name }))}>
						{REVEAL_NAMES[name]}
						{#if run && reveal === name}<span class="lit" style:opacity={run.p * run.p} aria-hidden="true">{REVEAL_NAMES[name]}</span>{/if}
					</button>
				{/each}
			</div>

			<div class="columns">
				<div class="rows">
					{#each PARAM_ROWS as row (row.key)}
						{#if !row.darkOnly || $resolvedTheme === 'dark'}
							<!-- svelte-ignore a11y_no_static_element_interactions -->
							<div class="row" data-param={row.key} ondblclick={() => restore(row.key)}>
								<label for="fx-{row.key}">{row.label}</label>
								<input id="fx-{row.key}" type="range" min={row.min} max={row.max} step="1" value={values[row.key]}
									style:--fill="{((values[row.key] - row.min) / (row.max - row.min)) * 100}%" aria-valuetext="{values[row.key]} {row.unit}"
									oninput={(event) => put(row.key, event.currentTarget.value, row.min, row.max)}
									onkeydown={(event) => { if (event.key === 'Delete') restore(row.key); }} />
								<span class="value">
									<input type="number" min={row.min} max={row.max} step="1" value={values[row.key]} aria-label="{row.label} ({row.unit})"
										onchange={(event) => put(row.key, event.currentTarget.value, row.min, row.max)} />
									{row.unit}
								</span>
							</div>
						{/if}
					{/each}
					<div class="row">
						<label for="fx-theme">Theme</label>
						<select id="fx-theme" value={$theme} onchange={(event) => theme.set(event.currentTarget.value as ThemePreference)}>
							<option value="system">Auto</option>
							<option value="dark">Dark</option>
							<option value="light">Light</option>
						</select>
						{#if changed}<button type="button" class="action" onclick={() => resetPattern(pattern)}>Reset</button>{/if}
					</div>
				</div>
				<div class="preview">
					<div class="actions">
						<button type="button" class="action" onclick={restart}>Load</button>
						<button type="button" class="action" onclick={arrive} disabled={Boolean(sample)}>Arrive</button>
						<button type="button" class="action" onclick={() => { failed = !failed; }}>Fail</button>
					</div>
					{#key round}
						<ImageEffectBox src={sample} alt="Sample" generating ratio={600 / 772} failure={failed ? { title: 'Sample failure' } : null} />
					{/key}
				</div>
			</div>
		</section>
	{/if}
	<button type="button" class="action toggle" aria-expanded={open} onclick={() => { open = !open; }}>Image FX</button>
</div>

<style>
	.fx { position: fixed; z-index: var(--z-popover); inset-inline-start: .5rem; bottom: .5rem; display: grid; justify-items: start; gap: .375rem; max-width: calc(100vw - 1rem); font-size: .75rem; color: var(--color-ink-0); }
	.panel { width: min(52rem, calc(100vw - 1rem)); max-height: 80dvh; overflow: auto; padding: .625rem; border: 1px solid var(--color-line-2); border-radius: var(--radius-lg); background: var(--color-surface-raised); box-shadow: var(--shadow-popover); }
	button { font: inherit; color: inherit; background: var(--color-surface-base); border: 1px solid var(--color-line); border-radius: var(--radius-md); cursor: pointer; }
	button:disabled { opacity: .5; cursor: not-allowed; }
	button:focus-visible, input:focus-visible, select:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.tabs { display: grid; grid-template-columns: repeat(9, minmax(0, 1fr)); gap: 2px; padding-inline: 8%; }
	.reveals { display: grid; grid-template-columns: repeat(9, minmax(0, 1fr)); gap: 2px; }
	.tabs button, .reveals button { position: relative; min-height: 2.5rem; padding: .125rem; line-height: 1.2; overflow-wrap: anywhere; }
	.tabs button[aria-selected='true'], .reveals button[aria-pressed='true'] { border-color: var(--color-ink-0); }
	.lit { position: absolute; inset: 0; display: grid; place-content: center; text-align: center; border-radius: inherit; background: var(--color-ink-0); color: var(--color-surface-base); }
	.wires { display: block; width: 100%; height: 48px; fill: var(--color-ink-0); }
	.wires path { fill: none; stroke: var(--color-line-2); stroke-width: 1; vector-effect: non-scaling-stroke; opacity: .5; }
	.wires path.current { opacity: 1; }
	.wires path.run { stroke: var(--color-ink-0); stroke-width: 2; vector-effect: none; opacity: 1; }
	.columns { display: flex; flex-wrap: wrap; gap: .75rem; margin-top: .625rem; }
	.rows { flex: 1 1 22rem; display: grid; align-content: start; gap: .125rem; }
	.row { display: grid; grid-template-columns: 6.5rem minmax(0, 1fr) 6rem; align-items: center; gap: .5rem; min-height: 1.875rem; user-select: none; }
	input[type='range'] { appearance: none; width: 100%; height: 1.25rem; background: transparent; }
	input[type='range']::-webkit-slider-runnable-track { height: 4px; border-radius: 2px; background: linear-gradient(90deg, var(--color-ink-0) var(--fill), var(--color-line) var(--fill)); }
	input[type='range']::-webkit-slider-thumb { appearance: none; width: 4px; height: 16px; margin-top: -6px; border-radius: 2px; background: var(--color-ink-0); }
	input[type='range']::-moz-range-track { height: 4px; border-radius: 2px; background: var(--color-line); }
	input[type='range']::-moz-range-progress { height: 4px; border-radius: 2px; background: var(--color-ink-0); }
	input[type='range']::-moz-range-thumb { width: 4px; height: 16px; border: 0; border-radius: 2px; background: var(--color-ink-0); }
	.value { display: flex; align-items: center; gap: .25rem; }
	.value input { width: 4rem; font: inherit; padding: .125rem .25rem; }
	.preview { flex: 0 1 14rem; display: grid; align-content: start; gap: .375rem; }
	.actions { display: flex; gap: .25rem; }
	.action { min-height: 1.875rem; padding: .25rem .625rem; }
</style>
