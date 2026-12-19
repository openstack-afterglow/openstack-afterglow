<script lang="ts">
	import PortJack from './PortJack.svelte';
	import type { PanelPort, PortKind } from './ports';
	import { t } from '$lib/i18n/ns/port-panel';
	let { ports, label = t('ports') }: { ports: PanelPort[]; label?: string } = $props();
	const kinds = $derived([...new Set<PortKind>(ports.map(port => port.kind))]);
</script>

<div class="switch-panel" aria-label={label} role="group">
	{#if ports.length}
		<ul class="ports" aria-label={label}>
			{#each ports as port (port.id)}
				{@const description = [port.label, t(port.kind), port.status || t(port.state), port.peer, port.detail].filter(Boolean).join(' · ')}
				<li>
					{#snippet jack()}
						<PortJack kind={port.kind} state={port.state} />
						<span class="name">{port.label}</span>
						<span class="state">{port.status || t(port.state)}</span>
						{#if port.peer}<span class="name peer">{port.peer}</span>{/if}
					{/snippet}
					{#if port.href}<a href={port.href} title={description} aria-label={description}>{@render jack()}</a>
					{:else}<div class="slot" title={description} aria-label={description} role="group">{@render jack()}</div>{/if}
				</li>
			{/each}
		</ul>
		<div class="legend">
			{#each kinds as kind (kind)}<span><PortJack {kind} state="up" />{t(kind)}</span>{/each}
			<span><PortJack state="down" />{t('down')} / {t('unknown')}</span>
		</div>
	{:else}<p>{t('empty')}</p>{/if}
</div>

<style>
	.switch-panel { min-width: 0; padding: .75rem; background: var(--color-surface-sunken); border: 1px solid var(--color-line); border-radius: var(--radius-lg); }
	.ports { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 6rem), 1fr)); gap: .375rem; }
	.slot, a { min-width: 0; display: grid; justify-items: center; padding: .5rem .25rem; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface-base); }
	a:hover, a:focus-visible { border-color: var(--color-accent); }
	.name { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--font-mono); font-size: var(--type-identifier); }
	.peer { color: var(--color-ink-2); }
	.state, p, .legend { color: var(--color-ink-2); font-size: var(--type-support); }
	.legend, .legend span { display: flex; align-items: center; gap: .375rem; flex-wrap: wrap; }
	.legend { margin-top: .75rem; gap: .5rem 1rem; }
	.legend :global(svg) { width: 1rem; height: auto; }
	@media (min-width: 40rem) {
		.ports { grid-template-rows: repeat(2, auto); grid-template-columns: none; grid-auto-flow: column; grid-auto-columns: minmax(6rem, 1fr); overflow-x: auto; padding: .25rem; }
	}
</style>
