<script lang="ts">
	import { t } from '$lib/i18n/ns/topology';
	import DeviceIcon from './DeviceIcon.svelte';
	import type { Kind, Node, Workbench } from './model';
	let { model, active, hits, name, kind, owner, choose }: {
		model: Workbench; active: string; /** Search results, or null while nothing is searched. */ hits: Node[] | null;
		name: (node: Node) => string; kind: (node: Node) => string; owner: (node: Node) => string; choose: (node: Node) => void;
	} = $props();
	const order: Kind[] = ['router', 'network', 'instance', 'lb', 'subnet'];
	const nodes = $derived((hits ?? [...model.nodes.values()].filter(n => n.kind !== 'subnet'))
		.toSorted((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind) || name(a).localeCompare(name(b), undefined, { numeric: true })));
	const PAGE = 60;
	let extra = $state(0);
	const shown = $derived(nodes.slice(0, PAGE + extra));
</script>
{#each shown as node, i (node.key)}
	{#if i === 0 || shown[i - 1].kind !== node.kind}<h3>{kind(node)} <small>{nodes.filter(n => n.kind === node.kind).length}</small></h3>{/if}
	<button type="button" class="item" aria-pressed={node.key === active} onclick={() => choose(node)} title={name(node)}>
		<DeviceIcon shape={node.shape} size={18} /><span>{name(node)}<small>{owner(node)}</small></span>
	</button>
{:else}<p>{t('canvas.noResults')}</p>{/each}
{#if nodes.length > shown.length}<button type="button" class="item" onclick={() => extra += PAGE}>↓ {nodes.length - shown.length}</button>{/if}

<style>
	h3 { margin: .6rem 0 .2rem; color: var(--color-ink-2); font-size: .75rem; font-weight: 650; }
	.item { display: flex; gap: .45rem; align-items: center; width: 100%; min-width: 0; padding: .35rem .4rem; border: 1px solid transparent; text-align: start; color: var(--color-ink-2); }
	.item:hover { background: var(--color-surface-hover, var(--color-surface-raised)); }
	.item[aria-pressed='true'] { border-color: var(--color-state-info); }
	.item span { min-width: 0; color: var(--color-ink-1); overflow-wrap: anywhere; font-size: .8125rem; }
	.item small { display: block; color: var(--color-ink-2); font-size: .6875rem; }
</style>
