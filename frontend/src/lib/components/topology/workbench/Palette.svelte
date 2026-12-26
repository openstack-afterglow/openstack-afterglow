<script lang="ts">
	import { t } from '$lib/i18n/ns/topology';
	import type { Node, Workbench } from './model';
	let { model, active, name, kind, choose }: {
		model: Workbench; active: string; name: (node: Node) => string; kind: (node: Node) => string;
		choose: (node: Node) => void;
	} = $props();
	let query = $state('');
	let opened = $state<Record<string, boolean>>({});
	const hits = $derived.by(() => {
		const term = query.trim().toLowerCase();
		return term ? [...model.nodes.values()].filter(n => [name(n), n.detail, n.id, ...(model.byDevice.get(n.key) ?? []).map(c => c.label)].some(v => v?.toLowerCase().includes(term))) : [];
	});
	let limit = $state(50);
</script>
<label class="search"><span>{t('toolbar.searchLabel')}</span><input type="search" bind:value={query} oninput={() => limit = 50} placeholder={t('header.search')} /></label>
{#snippet item(node: Node)}
	<button type="button" class="item" aria-pressed={node.key === active} onclick={() => choose(node)} title={`${kind(node)} · ${name(node)}`}><small>{kind(node)}</small><span>{name(node)}</span></button>
{/snippet}
{#snippet branch(key: string, branchKey: string)}
	{@const node = model.nodes.get(key)!}
	{@const cables = node.kind === 'subnet' ? (model.links.get(model.subnetNet.get(node.id) ?? '') ?? []).filter(c => c.subnet === node.id) : node.kind === 'network' ? (model.links.get(node.id) ?? []).filter(c => !c.subnet) : []}
	{@const children = [...node.children, ...new Set(cables.map(c => c.node))]}
	{#if children.length}
		<details ontoggle={(e) => { opened[branchKey] = e.currentTarget.open; }}>
			<summary>{name(node)} <small>{children.length}</small></summary>
			{#if opened[branchKey]}<div class="branch">
				{@render item(node)}
				{#each children as child (child)}{@render branch(child, `${branchKey}/${child}`)}{/each}
			</div>{/if}
		</details>
	{:else}{@render item(node)}{/if}
{/snippet}
{#if query.trim()}
	{#each hits.slice(0, limit) as node (node.key)}{@render item(node)}{:else}<p>{t('canvas.noResults')}</p>{/each}
	{#if hits.length > limit}<button type="button" onclick={() => limit += 50}>↓ {hits.length - limit}</button>{/if}
{:else}
	{#each model.roots as root (root)}{@render branch(root, root)}{/each}
{/if}

<style>
	.search { display: grid; gap: .25rem; margin-bottom: .75rem; }
	input, .item { min-width: 0; width: 100%; padding: .4rem; border: 1px solid var(--color-line); }
	.item { display: grid; text-align: start; margin: .2rem 0; background: var(--color-surface-raised); }
	.item[aria-pressed='true'] { border-color: var(--color-state-info); }
	.item span, summary { overflow-wrap: anywhere; }
	.branch { border-inline-start: 1px solid var(--color-line); padding-inline-start: .45rem; }
	summary { cursor: pointer; padding: .3rem .1rem; }
	small { color: var(--color-ink-2); }
</style>
