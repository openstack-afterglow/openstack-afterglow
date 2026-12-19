<script lang="ts">
	import PortJack from './PortJack.svelte';
	import { cablePath, type PanelPort } from './ports';
	import { t } from '$lib/i18n/ns/port-panel';
	let { port, peer, href, logical = false }: { port: PanelPort; peer: string; href?: string; logical?: boolean } = $props();
</script>

<div class="assembly" data-state={port.state}>
	<div class="endpoint">
		<PortJack kind={port.kind} state={port.state} />
		<div><strong>{port.label}</strong> <span>{port.status || t(port.state)}</span>
			{#if port.detail}<small>{port.detail}</small>{/if}
		</div>
	</div>
	<svg class="cable" viewBox="0 0 100 29" width="100" height="29" aria-hidden="true">
		<path class:logical d={cablePath(24, 0, 76, 29)} />
		<circle cx="24" cy="2" r="2" /><circle cx="76" cy="27" r="2" />
	</svg>
	<div class="endpoint peer">
		<PortJack kind={port.kind} state={port.state} />
		<div>{#if href}<a {href}>{peer}</a>{:else}<strong>{peer}</strong>{/if}</div>
	</div>
</div>

<style>
	.assembly { --cable-tone: var(--color-accent); min-width: 0; display: grid; justify-items: start; padding: .625rem; background: radial-gradient(var(--color-line) 1px, transparent 1px) 0 0 / 12px 12px var(--color-surface-sunken); border-radius: var(--radius-lg); }
	.assembly:not([data-state='up']) { --cable-tone: var(--color-state-neutral); }
	.endpoint { display: flex; align-items: center; gap: .5rem; min-width: 0; max-width: 100%; padding: .5rem; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface-raised); overflow-wrap: anywhere; }
	.peer { margin-inline-start: 3.25rem; max-width: calc(100% - 3.25rem); }
	strong, a { font-weight: 600; font-size: var(--type-body); }
	a { text-decoration: underline; text-underline-offset: .15em; }
	span, small { color: var(--color-ink-2); font-size: var(--type-support); }
	small { display: block; font-family: var(--font-mono); }
	.cable { display: block; color: var(--cable-tone); }
	path { stroke: currentColor; stroke-width: 2; fill: none; }
	.logical { stroke-dasharray: 4 3; }
	circle { fill: currentColor; }
</style>
