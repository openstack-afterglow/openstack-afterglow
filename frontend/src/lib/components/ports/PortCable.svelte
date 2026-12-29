<script lang="ts">
	import PortJack from './PortJack.svelte';
	import type { PanelPort } from './ports';
	import { t } from '$lib/i18n/ns/port-panel';
	let { port, peer, href, logical = false }: { port: PanelPort; peer: string; href?: string; logical?: boolean } = $props();
</script>

<div class="assembly" data-state={port.state}>
	<div class="endpoint">
		<PortJack kind={port.kind} state={port.state} />
		<div class="text"><strong>{port.label}</strong> <span>{port.status || t(port.state)}</span>
			{#if port.detail}<small>{port.detail}</small>{/if}
		</div>
	</div>
	<div class="cable" class:logical aria-hidden="true"></div>
	<div class="endpoint">
		<PortJack kind={port.kind} state={port.state} />
		<div class="text">{#if href}<a {href}>{peer}</a>{:else}<strong>{peer}</strong>{/if}</div>
	</div>
</div>

<style>
	/* One cable per row; it turns vertical when the container (panel or phone) is narrow. */
	.assembly { --cable-tone: var(--color-accent); display: flex; flex-wrap: wrap; align-items: center; min-width: 0; }
	.assembly:not([data-state='up']) { --cable-tone: var(--color-state-neutral); }
	.endpoint { display: flex; flex: 1 1 14rem; align-items: center; gap: .5rem; min-width: 0; padding: .5rem; border: 1px solid var(--color-line); border-radius: var(--radius-sm); background: var(--color-surface-raised); }
	.text { min-width: 0; overflow-wrap: anywhere; }
	.cable { flex: 0 1 3rem; align-self: center; border-top: 2px solid var(--cable-tone); }
	.cable.logical { border-top-style: dashed; }
	.assembly:not([data-state='up']) .cable { border-top-style: dashed; }
	strong, a { font-weight: 600; font-size: var(--type-body); }
	a { text-decoration: underline; text-underline-offset: .15em; }
	span, small { color: var(--color-ink-2); font-size: var(--type-support); }
	small { display: block; font-family: var(--font-mono); }
	@container ports (max-width: 34rem) {
		.assembly { flex-direction: column; flex-wrap: nowrap; align-items: stretch; }
		.endpoint { flex: none; }
		.cable { flex: none; align-self: flex-start; width: 0; height: .875rem; margin-inline-start: 1.4rem; border-top: 0; border-inline-start: 2px solid var(--cable-tone); }
		.cable.logical, .assembly:not([data-state='up']) .cable { border-inline-start-style: dashed; }
	}
</style>
