<script lang="ts">
	import { onMount, untrack, type Snippet } from 'svelte';
	import { createRefitTrigger } from '$lib/utils/surfaceRefit';
	import { t } from '$lib/i18n/ns/topology';
	import DeviceIcon from './DeviceIcon.svelte';
	import { cardKey, cardsOf, focusOf, linkKey, linksOf, type Node, type Workbench } from './model';
	import { CARD_H, CHIP_H, FRAME_TITLE, GRID, frameBox, layout, place, type Box, type Frame, type Point } from './layout';
	import { elbow, pathOf, routeLinks } from './route';
	import { bitrate, DASH, segments, type Loads, type Segment } from './traffic';

	let { model, active, hits, grouped, loads, floating, statuses, storageKey, label, kind, frameTitle, select, clear, openMenu, tools }: {
		model: Workbench; active: string; /** Cards matching the search, or null while nothing is searched. */ hits: Set<string> | null;
		grouped: boolean; /** Measured rates, or null while traffic is off or unavailable. */ loads: Loads | null; floating: boolean; statuses: Map<string, string>; storageKey: string;
		label: (node: Node) => string; kind: (node: Node) => string; frameTitle: (frame: Frame) => string;
		select: (node: Node) => void; clear: () => void; openMenu: (node: Node) => void; tools: Snippet;
	} = $props();

	let viewport: HTMLDivElement;
	let width = $state(0), height = $state(0);
	const compact = $derived(width > 0 && width < 560);
	// 배치 비율은 창 크기나 사이드바가 바뀔 때만 다시 잡는다. 인스펙터를 열어도 장치가 움직이지 않는다.
	let ratio = $state(1.8);
	const cards = $derived(cardsOf(model));
	const links = $derived(linksOf(model));
	// 상태나 전송률만 바뀐 새로고침에서는 배치와 배선을 다시 계산하지 않는다.
	const structure = $derived(JSON.stringify([
		cards.map(n => [n.key, n.name, n.shape, n.project, model.owners.get(n.project)?.domainId, model.docks.get(n.key)]), links.map(l => l.key),
	]));
	const plan = $derived.by(() => {
		void structure;
		const surface = compact ? { w: 370, h: 420 } : { w: 640 * ratio, h: 640 };
		return untrack(() => layout(model, surface));
	});
	let positions = $state.raw<Record<string, Point>>({});
	let dragged = $state.raw<{ key: string; at: Point } | null>(null);
	const settled = $derived(place(plan.boxes, positions));
	const boxes = $derived.by(() => {
		if (!dragged) return settled;
		return new Map(settled).set(dragged.key, { ...settled.get(dragged.key)!, ...dragged.at });
	});
	const frames = $derived(plan.frames.flatMap(frame => {
		const box = frameBox(frame, boxes);
		return box ? [{ frame, box }] : [];
	}));
	const routes = $derived.by(() => {
		const settledBoxes = settled;
		return untrack(() => routeLinks(settledBoxes, links, plan.frames.flatMap(f => {
			const box = frameBox(f, settledBoxes);
			return box ? [{ ...box, h: FRAME_TITLE }] : [];
		})));
	});
	/** Networks in reading order alternate between two hues, so neighbouring trees stay apart. */
	const tones = $derived.by(() => {
		const inner = cards.filter(n => n.shape === 'switch').map(n => ({ id: n.id, at: plan.boxes.get(n.key)! })).sort((a, b) => a.at.y - b.at.y || a.at.x - b.at.x);
		const map = new Map(inner.map((n, i) => [n.id, i % 2 ? 'internal-2' : 'internal']));
		for (const n of cards) if (n.shape === 'external' || n.shape === 'shared') map.set(n.id, n.shape);
		return map;
	});
	const trees = $derived.by(() => {
		const byNet = new Map<string, { key: string; d: string; points: Point[]; ends: Point[] }[]>();
		const ends = new Map(links.map(l => [l.key, l]));
		for (const r of routes) {
			const link = ends.get(r.key);
			if (!link) continue;
			const moving = dragged && (link.from === dragged.key || link.to === dragged.key);
			const points = moving ? elbow(boxes.get(link.from)!, boxes.get(link.to)!) : r.points;
			byNet.set(r.net, [...(byNet.get(r.net) ?? []), { key: r.key, d: pathOf(points), points, ends: moving ? [] : [points[0], points[points.length - 1]] }]);
		}
		return [...byNet].map(([net, lines]) => ({ net, lines, tone: tones.get(net) ?? 'internal' }));
	});

	const loaded = $derived(loads && new Map(trees.map(tree => [tree.net, segments(tree.lines, loads.links)])));
	/** Every path a floating IP takes, drawn as a marker stroke below the cables. */
	const marked = $derived.by(() => {
		if (!floating) return '';
		const keys = new Set([...model.floating.values()].flatMap(path => path.cables));
		return trees.flatMap(tree => tree.lines.filter(l => keys.has(l.key)).map(l => l.d)).join('');
	});

	let hovered = $state('');
	const focus = $derived(focusOf(model, active) ?? (dragged ? null : focusOf(model, hovered)));
	const picked = $derived(!!active && model.nodes.has(active));
	const lit = $derived.by(() => {
		if (!focus) return [];
		const one = model.floating.has(model.nodes.has(active) ? active : hovered);
		return trees.flatMap(tree => tree.lines.filter(l => focus.cables.has(l.key)).map(l => ({ ...l, net: tree.net, tone: one ? 'external' : tree.tone })));
	});
	const litLoads = $derived(loads ? [...new Set(lit.map(l => l.net))].flatMap(net => segments(lit.filter(l => l.net === net), loads.links)).filter(s => s.measured) : []);
	const dimmed = (key: string) => hits ? !hits.has(key) : picked && !focus?.notes.has(key);
	const good = (status?: string) => status === 'ACTIVE' || status === 'ONLINE';
	const bad = (status?: string) => !!status && ['ERROR', 'DOWN', 'OFFLINE'].includes(status);
	function meta(node: Node) {
		if (node.kind === 'network' && good(node.status) && node.detail) return node.detail;
		return node.status || '—';
	}

	const tip = $derived.by(() => {
		const node = dragged || hovered === active ? undefined : model.nodes.get(hovered);
		const box = node && boxes.get(cardKey(model, hovered));
		if (!node || !box) return null;
		const cables = model.byDevice.get(node.key) ?? [];
		const path = model.floating.get(node.key);
		const lines = path
			? [path.ip.fixed_ip_address ?? '', path.device ? label(model.nodes.get(path.device)!) : t(path.ip.port_id ? 'bench.fipHidden' : 'bench.fipUnattached')]
			: node.kind === 'network'
			? [node.detail ?? '', `${t('bench.attached')} ${new Set((model.links.get(node.id) ?? []).map(c => c.node)).size}`]
			: cables.map(c => `${model.nodes.get(`network:${c.network}`)?.name ?? ''} · ${c.label}`);
		if (node.floating.length) lines.push(`${t('legend.floatingIp')} · ${node.floating.slice(0, 4).join(', ')}${node.floating.length > 4 ? ` +${node.floating.length - 4}` : ''}`);
		const rate = loads?.devices.get(node.key);
		if (rate) lines.unshift(`${t('sparkline.rx')} ${bitrate(rate.rx_bps)} · ${t('sparkline.tx')} ${bitrate(rate.tx_bps)}`);
		const more = lines.length - 8;
		const top = offset.y + box.y * zoom, bottom = top + box.h * zoom;
		const above = bottom > height * .65;
		return { node, lines: more > 0 ? [...lines.slice(0, 8), `+${more}`] : lines.filter(Boolean),
			x: Math.max(6, Math.min(width - 266, offset.x + box.x * zoom)), y: above ? height - top + 6 : bottom + 6, above };
	});

	let offset = $state<Point>({ x: 0, y: 0 }), zoom = $state(1);
	// 축소하면 이름을 키우고 부가 정보를 접어 전체 보기에서도 읽히게 한다. 글자는 카드 안에서만 줄바꿈한다.
	const nameSize = $derived(Math.min(19, Math.max(12.5, 9 / zoom)));
	const far = $derived(nameSize > 14);
	/** Fifteen digits and dots always fit a chip at this size. */
	const addressSize = $derived(Math.min(18, Math.max(12, nameSize)));
	/** Long generated names differ in their last characters: shorten the middle, never the end. */
	function shorten(name: string, size: number, lines = 2, room = 128) {
		const most = Math.floor(room / (size * .58)) * lines - (lines > 1 ? 3 : 0);
		if (name.length <= most) return name;
		const tail = Math.max(4, Math.floor(most * .45));
		return `${name.slice(0, most - tail - 1)}…${name.slice(-tail)}`;
	}
	let touched = false, shownKey = '';
	let refit: ReturnType<typeof createRefitTrigger> | undefined;
	onMount(() => { refit = createRefitTrigger(); return () => refit?.destroy(); });

	const MARGIN = 14, MIN = .08, MAX = 2;
	function fitTo(targets: Box[], largest = 1.1) {
		if (!width || !height || !targets.length) return;
		const x = Math.min(...targets.map(b => b.x)), y = Math.min(...targets.map(b => b.y));
		const w = Math.max(...targets.map(b => b.x + b.w)) - x, h = Math.max(...targets.map(b => b.y + b.h)) - y;
		zoom = Math.max(MIN, Math.min(largest, (width - 2 * MARGIN) / w, (height - 2 * MARGIN) / h));
		offset = { x: (width - w * zoom) / 2 - x * zoom, y: (height - h * zoom) / 2 - y * zoom };
	}
	function fit() { touched = false; fitTo([...boxes.values(), ...(grouped ? frames.map(f => f.box) : [])]); }
	function changeZoom(factor: number, x = width / 2, y = height / 2) {
		const next = Math.min(MAX, Math.max(MIN, zoom * factor));
		touched = true;
		offset = { x: x - (x - offset.x) * next / zoom, y: y - (y - offset.y) * next / zoom };
		zoom = next;
	}
	/** After a selection: keep the view if everything lit is visible, otherwise make room for it. */
	function follow() {
		if (compact) {
			// 닫으면 전체 보기로 돌아가도록 사용자가 직접 옮긴 것으로 치지 않는다.
			const moved = touched;
			center(active, .75);
			touched = moved;
			return;
		}
		const inView = [...focus?.notes.keys() ?? []].every(k => {
			const b = boxes.get(k);
			return !b || (offset.x + b.x * zoom >= 0 && offset.y + b.y * zoom >= 0 && offset.x + (b.x + b.w) * zoom <= width && offset.y + (b.y + b.h) * zoom <= height);
		});
		if (inView) return;
		if (touched) reveal(active); else fit();
	}
	/** Pan just far enough to see a card, e.g. when the inspector takes part of the surface. */
	function reveal(key: string) {
		const box = boxes.get(cardKey(model, key));
		if (!box || !width || !height) return;
		const shift = (from: number, size: number, view: number) => from < MARGIN ? MARGIN - from : from + size > view - MARGIN ? Math.max(MARGIN - from, view - MARGIN - from - size) : 0;
		offset = { x: offset.x + shift(offset.x + box.x * zoom, box.w * zoom, width), y: offset.y + shift(offset.y + box.y * zoom, box.h * zoom, height) };
	}
	/** Centre a device at a readable size. */
	export function center(key: string, readable = .8) {
		const box = boxes.get(cardKey(model, key));
		if (!box) return;
		touched = true;
		zoom = Math.max(zoom, readable);
		offset = { x: width / 2 - (box.x + box.w / 2) * zoom, y: height / 2 - (box.y + box.h / 2) * zoom };
	}

	const key = $derived(`${storageKey}:${compact ? 'compact' : 'wide'}`);
	$effect(() => {
		const saved: Record<string, Point> = {};
		try {
			const raw: unknown = JSON.parse(localStorage.getItem(key) ?? '{}');
			if (raw && typeof raw === 'object') for (const [id, p] of Object.entries(raw)) {
				if (p && Number.isFinite(p.x) && Number.isFinite(p.y) && Math.max(Math.abs(p.x), Math.abs(p.y)) < 20000) saved[id] = { x: Math.round(p.x / GRID) * GRID, y: Math.round(p.y / GRID) * GRID };
			}
		} catch { /* layout is optional */ }
		positions = saved;
	});
	$effect(() => {
		void width; void height; void active; void plan; void ratio;
		const shape = `${key}\n${structure}`;
		const id = requestAnimationFrame(() => {
			if (!compact && width && height && !active && (shape !== shownKey || refit?.armed)) {
				const next = Math.min(3, Math.max(1, Math.round(width / height * 5) / 5));
				if (next !== ratio) { ratio = next; touched = false; shownKey = ''; return; }
			}
			// 확대·이동했거나 장치를 고른 동안에는 창 크기나 사이드바가 바뀔 때만 다시 맞춘다.
			if (shape === shownKey && (touched || active) && !refit?.armed) { if (active) follow(); return; }
			shownKey = shape;
			fit();
		});
		return () => cancelAnimationFrame(id);
	});

	function save() { try { localStorage.setItem(key, JSON.stringify(positions)); } catch { /* optional storage */ } }
	const snapped = (p: Point) => ({ x: Math.round(p.x / GRID) * GRID, y: Math.round(p.y / GRID) * GRID });

	let gesture: { id: number; card?: string; x: number; y: number; origin: Point; moved?: boolean; background: boolean } | undefined;
	const pointers = new Map<number, Point>();
	let suppressClick = false;
	function down(e: PointerEvent) {
		if (e.button !== 0 && e.button !== 1) return;
		pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
		if (e.button === 1) e.preventDefault();
		if (pointers.size > 1) { gesture = undefined; dragged = null; return; }
		const target = e.target as Element, card = e.button === 0 ? target.closest<HTMLElement>('[data-card]')?.dataset.card : undefined;
		gesture = { id: e.pointerId, card, x: e.clientX, y: e.clientY, origin: card ? boxes.get(card)! : offset, background: !target.closest('button') };
	}
	function drag(e: PointerEvent) {
		const last = pointers.get(e.pointerId);
		if (!last) return;
		if (pointers.size === 2) {
			const other = [...pointers].find(([id]) => id !== e.pointerId)![1], r = viewport.getBoundingClientRect();
			const before = Math.hypot(last.x - other.x, last.y - other.y), after = Math.hypot(e.clientX - other.x, e.clientY - other.y);
			if (before > 0 && after > 0) changeZoom(after / before, (e.clientX + other.x) / 2 - r.left, (e.clientY + other.y) / 2 - r.top);
			offset = { x: offset.x + (e.clientX - last.x) / 2, y: offset.y + (e.clientY - last.y) / 2 };
			suppressClick = true;
		}
		pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
		if (!gesture || gesture.id !== e.pointerId) return;
		const dx = e.clientX - gesture.x, dy = e.clientY - gesture.y;
		if (!gesture.moved) {
			if (Math.hypot(dx, dy) < 5) return;
			gesture.moved = true;
			viewport.setPointerCapture(e.pointerId);
		}
		if (gesture.card) dragged = { key: gesture.card, at: snapped({ x: gesture.origin.x + dx / zoom, y: gesture.origin.y + dy / zoom }) };
		else { touched = true; offset = { x: gesture.origin.x + dx, y: gesture.origin.y + dy }; }
	}
	function end(e: PointerEvent) {
		if (!pointers.delete(e.pointerId)) return;
		const done = gesture;
		if (!done || done.id !== e.pointerId) { if (!pointers.size) setTimeout(() => suppressClick = false, 0); return; }
		gesture = undefined;
		if (dragged) {
			if (e.type === 'pointerup') { positions = { ...positions, [dragged.key]: dragged.at }; touched = true; save(); }
			dragged = null;
		}
		if (done.moved) { suppressClick = true; setTimeout(() => suppressClick = false, 0); }
		else if (done.background && !suppressClick && e.type === 'pointerup' && e.button === 0) clear();
	}
	function wheel(e: WheelEvent) {
		e.preventDefault();
		const r = viewport.getBoundingClientRect();
		changeZoom(Math.exp(-Math.max(-60, Math.min(60, e.deltaY * (e.deltaMode ? 20 : 1))) * (e.ctrlKey ? .01 : .0025)), e.clientX - r.left, e.clientY - r.top);
	}
	function keyboard(e: KeyboardEvent) {
		const arrows: Record<string, Point> = { ArrowUp: { x: 0, y: -1 }, ArrowDown: { x: 0, y: 1 }, ArrowLeft: { x: -1, y: 0 }, ArrowRight: { x: 1, y: 0 } };
		const d = arrows[e.key], card = (e.target as HTMLElement).closest<HTMLElement>('[data-card]')?.dataset.card;
		if (d && card && e.shiftKey) {
			const p = boxes.get(card)!;
			touched = true;
			positions = { ...positions, [card]: snapped({ x: p.x + d.x * GRID, y: p.y + d.y * GRID }) }; save();
		} else if (d) { touched = true; offset = { x: offset.x - d.x * 40, y: offset.y - d.y * 40 }; }
		else if (e.key === '0') fit();
		else if (e.key === '+' || e.key === '=') changeZoom(1.2);
		else if (e.key === '-') changeZoom(1 / 1.2);
		else if (e.key === 'Escape' && active) clear();
		else return;
		e.preventDefault();
	}
	const enter = (key: string) => (e: PointerEvent) => { if (e.pointerType !== 'touch') hovered = key; };
	const leave = () => { hovered = ''; };
	function focused(e: FocusEvent, key: string) {
		if (!(e.target as HTMLElement).matches(':focus-visible')) return;
		hovered = key;
		reveal(key);
	}
</script>

{#snippet face(node: Node)}
	{@const note = focus?.notes.get(node.key)?.join(', ')}
	<DeviceIcon shape={node.shape} />
	<span class="text">
		<strong class:single={far && !!note}>{shorten(label(node), nameSize, far && note ? 1 : 2)}</strong>
		{#if note}<span class="meta note" title={note}>{note}</span>
		{:else if !far || !good(node.status)}<span class="meta"><i class:good={good(node.status)} class:bad={bad(node.status)}></i><span>{meta(node)}</span>
			{#if node.floating.length && !floating}<b>FIP{node.floating.length > 1 ? ` ${node.floating.length}` : ''}</b>{/if}</span>
		{/if}
	</span>
{/snippet}

{#snippet flow(list: Segment[], moving: boolean)}
	{#each list as s (s.key)}
		<path class={s.measured ? `load l${s.level}` : 'load none'} d={s.d} style:stroke-width={s.measured ? s.width : null} />
		{#if s.flow}
			{#if moving}<path class="dash" d={s.d} style:stroke-width={s.width * .42} style:stroke-dasharray={`6 ${DASH - 6}`} style:animation-duration={`${s.flow}s`} />{/if}
			{#if s.arrow}<polygon class="l{s.level}" points="-6,-6 7,0 -6,6" transform={`translate(${s.arrow.x} ${s.arrow.y}) rotate(${s.arrow.angle})`} />{/if}
		{/if}
	{/each}
{/snippet}

<div class="camera">
	{@render tools()}
	<span class="zoom">
		<button type="button" aria-label={t('canvas.zoomOut')} onclick={() => changeZoom(1/1.2)}>−</button>
		<output>{Math.round(zoom * 100)}%</output>
		<button type="button" aria-label={t('canvas.zoomIn')} onclick={() => changeZoom(1.2)}>+</button>
		<button type="button" onclick={fit}>{t('toolbar.fit')}</button>
		<button type="button" disabled={!Object.keys(positions).length} onclick={() => { positions = {}; save(); requestAnimationFrame(fit); }}>{t('toolbar.reset')}</button>
	</span>
</div>
<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div role="region" aria-label={t('canvas.label')} tabindex="0" class="viewport" bind:this={viewport} bind:clientWidth={width} bind:clientHeight={height}
	onpointerdown={down} onpointermove={drag} onpointerup={end} onpointercancel={end} onlostpointercapture={end}
	onwheel={wheel} onkeydown={keyboard} onmousedown={(e) => { if (e.button === 1) e.preventDefault(); }}>
	<div class="world" class:far class:picked={picked || !!hits} style:--name={`${nameSize}px`} style:--meta={`${Math.min(14, Math.max(11, 9.5 / zoom))}px`} style:transform={`translate(${offset.x}px, ${offset.y}px) scale(${zoom})`}>
		{#if grouped}
			{#each frames as { frame, box } (frame.key)}
				<div class="frame {frame.kind}" style:left={`${box.x}px`} style:top={`${box.y}px`} style:width={`${box.w}px`} style:height={`${box.h}px`}></div>
			{/each}
		{/if}
		<svg aria-hidden="true" class="edges">
			{#if marked}<path class="marker" class:dim={picked || !!hits} d={marked} />{/if}
			<g class="rest" class:dim={picked || !!hits} class:loaded={!!loaded}>
				{#each trees as { net, lines, tone } (net)}
					{@const d = lines.map(l => l.d).join('')}
					<path class="halo" {d} />
					{#if loaded}{@render flow(loaded.get(net) ?? [], !picked && !hits)}{:else}<path class={tone} {d} />{/if}
					<g class={tone}>{#each lines as line (line.key)}{#each line.ends as p, i (i)}<rect x={p.x - 3} y={p.y - 3} width="6" height="6" />{/each}{/each}</g>
				{/each}
			</g>
			{#each lit as line (line.key)}
				<g class="lit {line.tone}" class:loaded={!!loads?.links.has(line.key)} class:down={statuses.get(line.key) === 'DOWN'} data-lit={line.key}>
					<path class="halo" d={line.d} /><path d={line.d} />
					{#each line.ends as p, i (i)}<rect x={p.x - 4} y={p.y - 4} width="8" height="8" />{/each}
				</g>
			{/each}
			{#if litLoads.length}<g class="over">{@render flow(litLoads, true)}</g>{/if}
		</svg>
		{#if grouped}
			{#each frames as { frame, box } (frame.key)}
				<button type="button" class="title {frame.kind}" data-frame={frame.key} style:left={`${box.x + 8}px`} style:top={`${box.y + 4}px`} style:max-width={`${box.w - 16}px`}
					title={frame.kind === 'project' ? `${t('panel.project')} · ${frameTitle(frame)}` : frameTitle(frame)} onclick={() => { if (!suppressClick) { fitTo([box]); touched = true; } }}>{frameTitle(frame)}</button>
			{/each}
		{/if}
		{#each cards as node (node.key)}
			{@const box = boxes.get(node.key)!}
			{@const dock = model.docks.get(node.key)}
			<div class="device {node.shape} {tones.get(node.id) ?? ''}" class:active={cardKey(model, active) === node.key} class:near={focus?.notes.has(node.key)} class:hit={hits?.has(node.key)} class:dim={dimmed(node.key)} class:error={bad(node.status)}
				class:moving={dragged?.key === node.key} data-card={node.key} style:left={`${box.x}px`} style:top={`${box.y}px`} style:width={`${box.w}px`} style:height={`${box.h}px`}>
				<button type="button" class="face" data-node={node.key} style:height={`${CARD_H - 2}px`} aria-pressed={active === node.key}
					aria-label={`${kind(node)} · ${label(node)} · ${node.status || '—'}`}
					onclick={() => { if (!suppressClick) select(node); }} oncontextmenu={(e) => { e.preventDefault(); openMenu(node); }}
					onkeydown={(e) => { if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); openMenu(node); } }}
					onpointerenter={enter(node.key)} onpointerleave={leave} onfocus={(e) => focused(e, node.key)} onblur={leave}>{@render face(node)}</button>
				{#each dock?.keys ?? [] as chip (chip)}
					{@const lb = model.nodes.get(chip)!}
					{@const fip = model.floating.get(chip)}
					{#if fip}<button type="button" class="chip fip" class:loose={!fip.ip.port_id} data-node={chip} style:height={`${CHIP_H - 2}px`} class:active={active === chip} aria-pressed={active === chip}
						aria-label={`${kind(lb)} · ${lb.name} · ${fip.device ? label(model.nodes.get(fip.device)!) : t(fip.ip.port_id ? 'bench.fipHidden' : 'bench.fipUnattached')}`}
						onclick={() => { if (!suppressClick) select(lb); }} onpointerenter={enter(chip)} onpointerleave={leave} onfocus={(e) => focused(e, chip)} onblur={leave}>
						{#if !far}<b>FIP</b>{/if}<span style:font-size={`${addressSize}px`}>{lb.name}</span></button>
					{:else}<button type="button" class="chip" data-node={chip} style:height={`${CHIP_H - 2}px`} class:active={active === chip} aria-pressed={active === chip}
						aria-label={`${kind(lb)} · ${label(lb)} · ${lb.status || '—'}`} onclick={() => { if (!suppressClick) select(lb); }} oncontextmenu={(e) => { e.preventDefault(); openMenu(lb); }}
						onpointerenter={enter(chip)} onpointerleave={leave} onfocus={(e) => focused(e, chip)} onblur={leave}>
						<i class:good={good(lb.status)} class:bad={bad(lb.status) || lb.status === 'DEGRADED'}></i><b>LB</b><span>{shorten(label(lb), 11, 1, 122)}</span></button>{/if}
				{/each}
				{#if dock?.more}<button type="button" class="chip more" style:height={`${CHIP_H - 2}px`} onclick={() => { if (!suppressClick) select(node); }}><span>{t('bench.fipMore', { count: dock.more })}</span></button>{/if}
			</div>
		{/each}
	</div>
	{#if tip}
		<div class="tip" role="tooltip" style:left={`${tip.x}px`} style:top={tip.above ? null : `${tip.y}px`} style:bottom={tip.above ? `${tip.y}px` : null}>
			<strong>{label(tip.node)}</strong><span>{kind(tip.node)}{tip.node.status ? ` · ${tip.node.status}` : ''}</span>
			{#each tip.lines as line, i (i)}<code>{line}</code>{/each}
		</div>
	{/if}
	{#if cards.length === 0}<p class="empty">{t('empty.resources')}</p>{/if}
</div>

<style>
	.camera { display: flex; flex: none; flex-wrap: wrap; gap: .35rem; align-items: center; padding: .4rem; border-bottom: 1px solid var(--color-line); }
	.zoom { display: flex; gap: .3rem; align-items: center; margin-inline-start: auto; }
	.zoom button { border: 1px solid var(--color-line); padding: .28rem .5rem; background: var(--color-surface-raised); }
	.zoom button:disabled { opacity: .45; }
	.zoom output { min-width: 2.8rem; text-align: center; font-variant-numeric: tabular-nums; color: var(--color-ink-2); }
	.viewport { position: relative; overflow: clip; flex: 1 1 0; min-height: 0; touch-action: none; cursor: grab; user-select: none;
		background: radial-gradient(var(--color-topology-grid-major) 1px, transparent 1px) 0 0 / 20px 20px, var(--color-surface-base); }
	.world { position: absolute; inset: 0 auto auto 0; transform-origin: 0 0; }
	.external { --tone: var(--color-topology-external); } .shared { --tone: var(--color-topology-shared); }
	.internal { --tone: var(--color-topology-internal); } .internal-2 { --tone: var(--color-topology-internal-2); }
	.router { --tone: var(--color-topology-gateway); }

	.frame { position: absolute; border: 1px solid var(--color-line); border-radius: 10px; }
	.frame.domain { border-style: dashed; }
	.frame.project { background: color-mix(in srgb, var(--color-topology-router) 6%, transparent); }
	.title { position: absolute; height: 22px; padding: 0 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; line-height: 22px; font-size: min(17px, var(--name)); font-weight: 600; color: var(--color-ink-2); background: var(--color-surface-base); border-radius: 5px; }
	.title.domain { font-weight: 500; }

	.edges { position: absolute; overflow: visible; inset: 0 auto auto 0; width: 1px; height: 1px; pointer-events: none; }
	.edges path { fill: none; stroke: var(--tone); stroke-width: 2; stroke-linejoin: round; }
	.edges rect { fill: var(--tone); }
	.edges path.halo { stroke: var(--color-surface-base); stroke-width: 7; }
	.rest { opacity: .8; } .rest.dim { opacity: .2; }
	/* 굵기와 색이 모두 실측 전송률이다. 측정이 없는 구간은 가장 가늘고 회색이며 흐르지 않는다. */
	.edges path.load.none { stroke: var(--color-ink-3); stroke-width: 1.5; opacity: .7; }
	.edges .l0 { --tone: var(--color-chart-1); } .edges .l1 { --tone: var(--color-chart-6); } .edges .l2 { --tone: var(--color-chart-4); } .edges .l3 { --tone: var(--color-warm); }
	.edges polygon { fill: var(--tone); stroke: var(--color-surface-base); stroke-width: 1; }
	.edges path.dash { stroke: var(--color-surface-base); animation: flow 1s linear infinite; }
	@keyframes flow { from { stroke-dashoffset: 20px; } to { stroke-dashoffset: 0; } }
	@media (prefers-reduced-motion: reduce) { .edges path.dash { display: none; } }
	.edges path.marker { stroke: var(--color-topology-external); stroke-width: 13; opacity: .3; } .edges path.marker.dim { opacity: .08; }
	.rest.loaded:not(.dim) { opacity: 1; }
	.lit path { stroke-width: 3.5; } .lit path.halo { stroke-width: 8; }
	.lit.loaded path:not(.halo) { stroke-width: 11; opacity: .35; } .lit.loaded path.halo { stroke-width: 13; }
	.lit.down { --tone: var(--color-state-danger); } .lit.down path:not(.halo) { stroke-dasharray: 6 5; }

	.device { position: absolute; border: 1px solid var(--color-line); border-radius: 8px; background: var(--color-surface-raised); cursor: grab; }
	.device:is(.external, .shared, .switch) { border-color: color-mix(in srgb, var(--tone) 60%, var(--color-line)); border-top-width: 3px; }
	.device.router { border-color: color-mix(in srgb, var(--tone) 70%, var(--color-line)); border-radius: 18px; }
	.device.error { border-color: var(--color-state-danger); }
	.device.near { outline: 1px solid var(--color-state-info); }
	.device.active, .device.hit { outline: 3px solid var(--color-state-info); }
	.device.dim { opacity: .3; }
	.device.moving { z-index: 1; cursor: grabbing; }
	.face { display: flex; align-items: center; gap: 8px; width: 100%; padding: 0 8px; text-align: start; cursor: inherit; }
	.face > :global(svg) { color: var(--tone, var(--color-ink-2)); }
	.text { display: grid; flex: 1; min-width: 0; }
	strong { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow-wrap: anywhere; font-size: var(--name); font-weight: 600; line-height: 1.18; color: var(--color-ink-1); }
	strong.single { -webkit-line-clamp: 1; line-clamp: 1; word-break: break-all; }
	.meta { display: flex; align-items: center; gap: 5px; min-width: 0; font-size: var(--meta); line-height: 1.3; color: var(--color-ink-2); }
	.meta > span, .meta.note { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.meta.note { display: block; font-size: calc(var(--name) * .92); line-height: 1.2; font-weight: 600; color: var(--color-state-info); font-variant-numeric: tabular-nums; }
	.meta b { flex: none; margin-inline-start: auto; padding: 0 4px; border-radius: 4px; font-size: 10px; line-height: 14px; color: var(--color-topology-external); border: 1px solid currentColor; }
	i { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--color-ink-3); }
	i.good { background: var(--color-state-success); }
	i.bad { border-radius: 1px; background: var(--color-state-danger); }
	.chip { display: flex; align-items: center; gap: 5px; width: calc(100% - 12px); margin: 0 6px 2px; padding: 0 5px; border: 1px solid var(--color-line); border-radius: 5px; font-size: 11px; text-align: start; color: var(--color-ink-2); background: var(--color-surface-base); cursor: inherit; }
	.chip span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
	.chip.fip { color: var(--color-ink-1); border-color: color-mix(in srgb, var(--color-topology-external) 60%, var(--color-line)); font-variant-numeric: tabular-nums; }
	.chip.fip span { line-height: 1; font-weight: 600; }
	.chip.fip.loose { border-style: dashed; color: var(--color-ink-2); }
	.chip b { flex: none; font-size: 10px; color: var(--color-topology-external); }
	.chip.more { border-color: transparent; background: none; }
	.chip.active { border-color: var(--color-state-info); }
	.far .meta:not(.note) { display: none; }
	.far .error .meta { display: flex; font-size: 13px; }
	.tip { position: absolute; z-index: 2; display: grid; gap: 2px; width: max-content; max-width: 260px; padding: 8px 10px; pointer-events: none; border: 1px solid var(--color-line); border-radius: 8px; background: var(--color-surface-raised); box-shadow: var(--shadow-popover); font-size: 12px; color: var(--color-ink-2); }
	.tip strong { font-size: 13px; }
	.tip code { overflow-wrap: anywhere; color: var(--color-ink-1); }
	.empty { padding: 1rem; }
</style>
