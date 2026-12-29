<script lang="ts">
	import { onMount } from 'svelte';
	import { createRefitTrigger } from '$lib/utils/surfaceRefit';
	import { t } from '$lib/i18n/ns/topology';
	import { CARD_W, CARD_H, GRID, position, anchorPosition, bestColumns, cablePath, type Cable, type Node, type Point } from './model';
	type Card = { node: Node; anchor?: boolean; count: number };
	let { cards, cables, statuses, active, sceneKey, storageKey, label, kind, select, openMenu }: {
		cards: Card[]; cables: Cable[]; statuses: Map<string, string>; active: string; sceneKey: string;
		storageKey: string; label: (node: Node) => string; kind: (node: Node) => string;
		select: (node: Node) => void; openMenu: (node: Node) => void;
	} = $props();
	let viewport: HTMLDivElement;
	let width = $state(0), height = $state(0), fullHeight = $state(0);
	// 좁은 화면에서 아래 패널이 열려 높이만 줄 때는 카드 배열을 바꾸지 않는다.
	let measured = 0;
	$effect(() => { if (width !== measured || height > fullHeight) { measured = width; fullHeight = height; } });
	let offset = $state<Point>({ x: 0, y: 0 }), zoom = $state(1);
	let positions = $state<Record<string, Point>>({});
	let gesture: { id: number; key?: string; x: number; y: number; origin: Point; moved?: boolean; target: HTMLElement } | undefined;
	let suppressClick = false;
	// 확대·이동한 화면은 창 크기나 사이드바가 바뀔 때만 다시 맞춘다(다른 보기와 같은 규칙).
	let touched = false, shownKey = '';
	let refit: ReturnType<typeof createRefitTrigger> | undefined;
	onMount(() => { refit = createRefitTrigger(); return () => refit?.destroy(); });
	const switched = $derived(cards.some(card => card.anchor));
	const columns = $derived(bestColumns(cards.length - (switched ? 1 : 0), switched, width, fullHeight));
	const start = $derived(new Map(cards.map(({ node, anchor }, i) => [node.key, anchor ? anchorPosition(columns) : position(i - (switched ? 1 : 0), switched, columns)])));
	const placed = $derived(new Map([...start].map(([key, point]) => [key, positions[key] ?? point])));
	const edges = $derived.by(() => {
		const anchor = cards.find(c => c.anchor);
		const base = anchor && placed.get(anchor.node.key);
		const slots = new Map<string, number>();
		const counts = new Map<string, number>();
		for (const c of cables) counts.set(c.node, (counts.get(c.node) ?? 0) + 1);
		return !base || !anchor ? [] : cables.flatMap((cable, i) => {
			const target = placed.get(cable.node);
			if (!target) return [];
			const slot = slots.get(cable.node) ?? 0;
			slots.set(cable.node, slot + 1);
			const a = { x: base.x + CARD_W * (i + 1) / (cables.length + 1), y: base.y + CARD_H };
			const b = { x: target.x + CARD_W * (slot + 1) / ((counts.get(cable.node) ?? 0) + 1), y: target.y };
			const gutter = b.y - a.y > 130 ? target.x - 14 - (i % 6) * 7 : undefined;
			return [{ cable, a, b, d: cablePath(a, b, i, gutter), anchor: anchor.node.key }];
		});
	});

	const READABLE = .6;
	/** `whole` 이면 전부 보이게, 아니면 읽을 수 있는 배율 아래로는 줄이지 않고 선택한 카드를 가운데 둔다. */
	function fit(whole = true) {
		if (!width || !height) return;
		touched = false;
		const ps = [...placed.values()];
		const x = Math.min(...ps.map(p => p.x), 24), y = Math.min(...ps.map(p => p.y), 28);
		const w = Math.max(...ps.map(p => p.x + CARD_W), 220) - x + 24;
		const h = Math.max(...ps.map(p => p.y + CARD_H), 96) - y + 22;
		zoom = Math.min(1.25, (width - 16) / w, (height - 16) / h);
		zoom = Math.max(whole ? .1 : READABLE, zoom);
		const focus = placed.get(active) ?? ps[0];
		if (focus && (w * zoom > width || h * zoom > height)) {
			const centre = (size: number, view: number, from: number, at: number) => size * zoom <= view ? (view - size * zoom) / 2 - from * zoom : Math.min(8 - from * zoom, Math.max(view - 8 - (from + size) * zoom, view / 2 - at * zoom));
			offset = { x: centre(w, width, x - 12, focus.x + CARD_W / 2), y: centre(h, height, y - 11, focus.y + CARD_H / 2) };
			return;
		}
		offset = { x: (width - w * zoom) / 2 - (x - 12) * zoom, y: (height - h * zoom) / 2 - (y - 11) * zoom };
	}
	function changeZoom(factor: number, x = width / 2, y = height / 2) {
		const next = Math.min(2, Math.max(.1, zoom * factor));
		touched = true;
		offset = { x: x - (x - offset.x) * next / zoom, y: y - (y - offset.y) * next / zoom };
		zoom = next;
	}
	const key = $derived(`${storageKey}:${sceneKey}`);
	$effect(() => {
		const k = key;
		let saved: Record<string, Point> = {};
		try {
			const raw: unknown = JSON.parse(localStorage.getItem(k) ?? '{}');
			if (raw && typeof raw === 'object') for (const [id, p] of Object.entries(raw)) {
				if (p && Number.isFinite(p.x) && Number.isFinite(p.y) && Math.max(Math.abs(p.x), Math.abs(p.y)) < 20000) saved[id] = { x: p.x, y: p.y };
			}
		} catch { /* layout is optional */ }
		positions = saved;
	});
	$effect(() => {
		void key; void width; void height;
		const id = requestAnimationFrame(() => {
			if (key === shownKey && touched && !refit?.armed) return;
			shownKey = key;
			fit(false);
		});
		return () => cancelAnimationFrame(id);
	});
	function save() { try { localStorage.setItem(key, JSON.stringify(positions)); } catch { /* optional storage */ } }
	function move(key: string, p: Point) {
		// 하나를 옮기면 장면 전체의 배치를 고정한다. 이후 열 수가 바뀌어도 다른 카드가 움직이지 않는다.
		if (!Object.keys(positions).length) positions = Object.fromEntries(placed);
		positions[key] = { x: Math.round(p.x / GRID) * GRID, y: Math.round(p.y / GRID) * GRID };
	}
	function down(e: PointerEvent) {
		if (gesture || (e.button !== 0 && e.button !== 1)) return;
		const button = (e.target as Element).closest<HTMLButtonElement>('[data-node]');
		const id = e.button === 0 ? button?.dataset.node : undefined;
		const target = id && button ? button : viewport;
		gesture = { id: e.pointerId, key: id, x: e.clientX, y: e.clientY, origin: id ? placed.get(id)! : offset, target };
		target.setPointerCapture(e.pointerId);
		if (e.button === 1) e.preventDefault();
	}
	function drag(e: PointerEvent) {
		if (!gesture || gesture.id !== e.pointerId) return;
		const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
		if (!gesture.moved && Math.hypot(dx, dy) < 5) return;
		gesture.moved = true;
		if (gesture.key) move(gesture.key, { x: gesture.origin.x + dx / zoom, y: gesture.origin.y + dy / zoom });
		else { touched = true; offset = { x: gesture.origin.x + dx, y: gesture.origin.y + dy }; }
	}
	function end(e: PointerEvent) {
		if (!gesture || e.pointerId !== gesture.id) return;
		const finished = gesture;
		gesture = undefined;
		if (finished.moved && finished.key) { save(); suppressClick = true; setTimeout(() => suppressClick = false, 0); }
	}
	function wheel(e: WheelEvent) {
		e.preventDefault();
		const r = viewport.getBoundingClientRect();
		changeZoom(e.deltaY > 0 ? .88 : 1.13, e.clientX - r.left, e.clientY - r.top);
	}
	function keyboard(e: KeyboardEvent) {
		const arrows: Record<string, Point> = { ArrowUp: { x: 0, y: -1 }, ArrowDown: { x: 0, y: 1 }, ArrowLeft: { x: -1, y: 0 }, ArrowRight: { x: 1, y: 0 } };
		const d = arrows[e.key];
		const id = (e.target as HTMLButtonElement).dataset.node;
		if (d && id && e.shiftKey) {
			const p = placed.get(id)!;
			move(id, { x: p.x + d.x * GRID, y: p.y + d.y * GRID }); save();
		} else if (d) { touched = true; offset = { x: offset.x - d.x * 32, y: offset.y - d.y * 32 }; }
		else if (e.key === '0') fit();
		else if (e.key === '+') changeZoom(1.2);
		else if (e.key === '-') changeZoom(1 / 1.2);
		else return;
		e.preventDefault();
	}
</script>
<div class="camera">
	<button type="button" aria-label={t('canvas.zoomOut')} onclick={() => changeZoom(1/1.2)}>−</button>
	<output>{Math.round(zoom * 100)}%</output>
	<button type="button" aria-label={t('canvas.zoomIn')} onclick={() => changeZoom(1.2)}>+</button>
	<button type="button" onclick={() => fit()}>{t('toolbar.fit')}</button>
	<button type="button" onclick={() => { positions = {}; save(); fit(); }}>{t('toolbar.reset')}</button>
</div>
<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div role="region" aria-label={t('canvas.label')} tabindex="0" class="viewport" bind:this={viewport} bind:clientWidth={width} bind:clientHeight={height}
	onpointerdown={down} onpointermove={drag} onpointerup={end} onpointercancel={end} onlostpointercapture={end}
	onwheel={wheel} onkeydown={keyboard} onmousedown={(e) => { if (e.button === 1) e.preventDefault(); }}>
	<div class="world" style:transform={`translate(${offset.x}px, ${offset.y}px) scale(${zoom})`}>
		<svg aria-hidden="true" class="edges">
			{#each edges as { cable, a, b, d, anchor } (cable.key)}
				{@const emphasized = active === anchor || active === cable.node}
				<g class:dim={active && !emphasized} class:emphasized class:down={statuses.get(cable.key) === 'DOWN'} class:up={statuses.get(cable.key) === 'ACTIVE'}>
					<path {d} /><rect x={a.x-3} y={a.y-3} width="6" height="6" /><rect x={b.x-3} y={b.y-3} width="6" height="6" />
					{#if emphasized && zoom >= .45}
						<text x={b.x + 4} y={b.y - 6}>{cable.label}</text>
						<text x={a.x + 4} y={a.y + 15}>{cable.label}</text>
					{/if}
				</g>
			{/each}
		</svg>
		{#each cards as { node, count } (node.key)}
			{@const p = placed.get(node.key)!}
			<button type="button" class="node" class:active={active === node.key} data-node={node.key} style:left={`${p.x}px`} style:top={`${p.y}px`}
				onclick={() => { if (!suppressClick) select(node); }} oncontextmenu={(e) => { e.preventDefault(); openMenu(node); }}
				onkeydown={(e) => { if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); openMenu(node); } }}
				aria-pressed={active === node.key} aria-label={`${kind(node)} · ${label(node)}`} title={label(node)}>
				<span class="kind"><i class:up={node.status === 'ACTIVE'} class:down={node.status === 'DOWN' || node.status === 'SHUTOFF'}></i>{kind(node)} {count ? `· ${count}` : ''}</span>
				<strong>{label(node)}</strong>
				{#if node.detail}<small>{node.detail}</small>{/if}
			</button>
		{/each}
	</div>
	{#if cards.length === 0}<p class="empty">{t('empty.resources')}</p>{/if}
</div>

<style>
	.camera { display: flex; flex: none; flex-wrap: wrap; gap: .3rem; align-items: center; padding: .4rem; border-bottom: 1px solid var(--color-line); }
	.camera button { border: 1px solid var(--color-line); padding: .25rem .45rem; }
	.viewport { position: relative; overflow: hidden; flex: 1 1 0; min-height: 0; touch-action: none; cursor: grab; background: radial-gradient(var(--color-line) 1px, transparent 1px) 0 0 / 16px 16px, var(--color-surface-base); }
	.world { position: absolute; inset: 0 auto auto 0; transform-origin: 0 0; }
	.edges { position: absolute; overflow: visible; inset: 0 auto auto 0; width: 1px; height: 1px; pointer-events: none; }
	g { color: var(--color-ink-3); } g.up { color: var(--color-state-success); } g.down { color: var(--color-state-danger); }
	g.emphasized { color: var(--color-state-info); } g.down.emphasized { color: var(--color-state-danger); } g.dim { opacity: .18; }
	path { stroke: currentColor; fill: none; stroke-width: 2; } g.down path { stroke-dasharray: 5 4; }
	rect { fill: currentColor; } text { font-size: 11px; fill: var(--color-ink-1); paint-order: stroke; stroke: var(--color-surface-base); stroke-width: 3px; }
	.node { position: absolute; width: 196px; height: 68px; padding: 6px 10px; display: grid; text-align: start; align-content: center; border: 1px solid var(--color-line); border-inline-start: 4px solid var(--color-ink-3); background: var(--color-surface-raised); cursor: grab; }
	.node.active { border-color: var(--color-state-info); }
	.node :is(strong,small,span) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.kind, small { color: var(--color-ink-2); font-size: 11px; }
	i { display: inline-block; width: 6px; height: 6px; margin-inline-end: 5px; background: var(--color-ink-3); }
	i.up { background: var(--color-state-success); } i.down { background: var(--color-state-danger); }
	.empty { padding: 1rem; }
</style>
