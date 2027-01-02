<script lang="ts">
	import type { Snippet } from 'svelte';
	import Pill from '$lib/components/ui/Pill.svelte';
	import type { DesignTone } from '$lib/design/tokens';

	interface Props {
		/** Device kind drives the glyph only; text labels carry the meaning. */
		kind: 'host' | 'switch' | 'vnic' | 'router';
		title: string;
		subtitle?: string | null;
		status?: { label: string; tone: DesignTone } | null;
		href?: string | null;
		hrefLabel?: string;
		children?: Snippet;
		footer?: Snippet;
		class?: string;
	}

	let { kind, title, subtitle = null, status = null, href = null, hrefLabel, children, footer, class: className = '' }: Props = $props();
	const glyph = { host: '▣', switch: '▤', vnic: '◈', router: '◇' } as const;
</script>

<article class="chassis chassis-{kind} {className}" aria-label={title}>
	<header class="head">
		<span class="glyph" aria-hidden="true">{glyph[kind]}</span>
		<div class="titles">
			{#if href}<a class="title link" {href} aria-label={hrefLabel ? `${hrefLabel}: ${title}` : undefined}>{title}</a>{:else}<p class="title">{title}</p>{/if}
			{#if subtitle}<p class="subtitle">{subtitle}</p>{/if}
		</div>
		{#if status}<Pill tone={status.tone} size="xs" dot>{status.label}</Pill>{/if}
	</header>
	{#if children}<div class="body">{@render children()}</div>{/if}
	{#if footer}<footer class="foot">{@render footer()}</footer>{/if}
</article>

<style>
	.chassis { position: relative; min-width: 0; border: 1px solid var(--color-line); border-radius: var(--radius-md); background: var(--color-surface-raised); padding: 0.625rem 0.75rem; display: grid; gap: 0.5rem; }
	/* Rack ears: a quiet hint that switches/hosts are physical chassis, not logical nodes. */
	.chassis-switch, .chassis-host { padding-inline: 1.125rem; }
	.chassis-switch::before, .chassis-switch::after, .chassis-host::before, .chassis-host::after { content: ''; position: absolute; top: 0.5rem; bottom: 0.5rem; width: 0.3125rem; border-radius: 2px; background: repeating-linear-gradient(to bottom, var(--color-line-2) 0 2px, transparent 2px 7px); }
	.chassis-switch::before, .chassis-host::before { inset-inline-start: 0.375rem; }
	.chassis-switch::after, .chassis-host::after { inset-inline-end: 0.375rem; }
	.chassis-vnic { border-style: dashed; }
	.head { display: flex; align-items: flex-start; gap: 0.5rem; min-width: 0; }
	.glyph { color: var(--color-ink-2); font-size: 1rem; line-height: 1.25rem; }
	.titles { flex: 1; min-width: 0; }
	.title { font-weight: 600; font-size: 0.875rem; overflow-wrap: anywhere; }
	.link { color: var(--color-accent); text-decoration: underline; text-underline-offset: 2px; }
	.link:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: 2px; }
	.subtitle { font-size: 0.75rem; color: var(--color-ink-2); overflow-wrap: anywhere; }
	.body { display: grid; gap: 0.5rem; min-width: 0; }
	.foot { font-size: 0.75rem; color: var(--color-ink-2); }
</style>
