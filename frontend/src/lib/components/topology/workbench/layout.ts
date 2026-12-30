import { cardsOf, type Node, type Workbench } from './model';

export const GRID = 10, CARD_W = 180, CARD_H = 60, CHIP_H = 20, FRAME_TITLE = 24;
export type Point = { x: number; y: number };
export type Box = Point & { w: number; h: number };
/** `id` is a project or domain UUID; an empty id collects devices whose owner is not reported. */
export interface Frame { key: string; kind: 'project' | 'domain'; id: string; members: string[] }
export interface Layout { boxes: Map<string, Box>; frames: Frame[] }

/** Gaps: instance columns and rows, neighbouring switches, tiers, backbone to blocks, blocks. */
const COL = 40, ROW = 20, UNIT = 60, TIER = 60, BACKBONE = 80, BLOCK = 50;
const PAD = 20, TITLE = 40;

const byName = (a: Node, b: Node) => a.name.localeCompare(b.name, undefined, { numeric: true }) || a.id.localeCompare(b.id);
const snap = (v: number) => Math.round(v / GRID) * GRID;

/** A piece of the picture with its own origin. Blocks are packed next to each other, never on top. */
interface Block { w: number; h: number; items: [string, Point][] }
const shifted = (block: Block, dx: number, dy: number): Block['items'] => block.items.map(([k, p]) => [k, { x: p.x + dx, y: p.y + dy }]);

/** Skyline packing: keeps the given order and fills holes beside tall blocks. */
function pack(blocks: Block[], maxW: number, gapX: number, gapY: number): Block {
	const placed: Box[] = [], items: Block['items'] = [];
	for (const block of blocks) {
		let best: Point | undefined;
		for (const x of [0, ...placed.map(p => p.x + p.w + gapX)]) {
			if (x > 0 && x + block.w > maxW) continue;
			const y = Math.max(0, ...placed.filter(p => p.x < x + block.w + gapX && x < p.x + p.w + gapX).map(p => p.y + p.h + gapY));
			if (!best || y < best.y || (y === best.y && x < best.x)) best = { x, y };
		}
		placed.push({ ...best!, w: block.w, h: block.h });
		items.push(...shifted(block, best!.x, best!.y));
	}
	return { w: Math.max(0, ...placed.map(p => p.x + p.w)), h: Math.max(0, ...placed.map(p => p.y + p.h)), items };
}

interface Column { net?: string; devices: string[] }
interface Unit { routers: string[]; columns: Column[] }

/** Order switches so that those sharing a router or a multi-homed instance end up side by side. */
function orderColumns(columns: Column[], groups: string[][]): Column[] {
	const cost = (order: Column[]) => {
		const at = new Map(order.map((c, i) => [c.net, i]));
		return groups.reduce((sum, group) => {
			const spots = group.flatMap(net => at.get(net) ?? []);
			return spots.length > 1 ? sum + Math.max(...spots) - Math.min(...spots) : sum;
		}, 0);
	};
	let order = columns, best = cost(order);
	for (let pass = 0; pass < 4 && best && columns.length <= 40; pass++) {
		let improved = false;
		for (let from = 0; from < order.length; from++) for (let to = 0; to < order.length; to++) {
			const next = order.slice();
			next.splice(to, 0, ...next.splice(from, 1));
			const value = cost(next);
			if (value < best) { order = next; best = value; improved = true; }
		}
		if (!improved) break;
	}
	return order;
}

/** Split one project into linked parts: routers, their switches, and the devices under each switch. */
function buildUnits(model: Workbench, cards: Node[]): Unit[] {
	const own = new Set(cards.filter(n => n.kind === 'network').map(n => n.id));
	const nets = (key: string) => [...new Set((model.byDevice.get(key) ?? []).map(c => c.network))];
	const root = new Map<string, string>();
	const find = (k: string): string => root.has(k) ? find(root.get(k)!) : k;
	const join = (a: string, b: string) => { const x = find(a), y = find(b); if (x !== y) root.set(y, x); };
	const routers = cards.filter(n => n.kind === 'router').sort(byName);
	const devices = cards.filter(n => n.kind === 'instance' || n.kind === 'lb').sort(byName);
	for (const n of [...routers, ...devices]) {
		const local = nets(n.key).filter(id => own.has(id)).map(id => `network:${id}`);
		const first = n.kind === 'router' ? n.key : local[0];
		for (const id of local) join(first, id);
	}
	const units = new Map<string, Unit>();
	const unit = (key: string) => {
		const r = find(key);
		if (!units.has(r)) units.set(r, { routers: [], columns: [] });
		return units.get(r)!;
	};
	for (const r of routers) unit(r.key).routers.push(r.key);
	for (const n of cards.filter(n => n.kind === 'network').sort(byName)) unit(n.key).columns.push({ net: n.id, devices: [] });
	const groups = [...routers, ...devices].map(n => nets(n.key)).filter(g => g.length > 1);
	for (const u of units.values()) u.columns = orderColumns(u.columns, groups);
	const columns = [...units.values()].flatMap(u => u.columns);
	const loose = new Map<string, Column>();
	for (const d of devices) {
		const all = nets(d.key);
		const home = columns.find(c => all.includes(c.net!));
		if (home) { home.devices.push(d.key); continue; }
		// Attached only to a backbone network, or to nothing: a cluster of its own under the backbone.
		const id = all[0] ?? '';
		if (!loose.has(id)) loose.set(id, { devices: [] });
		loose.get(id)!.devices.push(d.key);
	}
	// Devices with a second network go last, next to the following switch.
	const single = (key: string) => Number(nets(key).length > 1);
	for (const c of columns) c.devices.sort((a, b) => single(a) - single(b));
	return [...[...units.values()].sort((a, b) => b.columns.length - a.columns.length), ...[...loose.values()].map(c => ({ routers: [], columns: [c] }))];
}

export function cardHeight(model: Workbench, key: string): number {
	const dock = model.docks.get(key), chips = dock ? dock.keys.length + Number(dock.more > 0) : 0;
	return CARD_H + (chips ? chips * CHIP_H + GRID : 0);
}

function columnBlock(model: Workbench, column: Column, rows: number): Block {
	const items: Block['items'] = [];
	const count = column.devices.length, cols = Math.max(1, Math.ceil(count / rows));
	const w = cols * (CARD_W + COL) - COL, perColumn = Math.ceil(count / cols);
	let y = 0;
	if (column.net) {
		const key = `network:${column.net}`;
		items.push([key, { x: snap((w - CARD_W) / 2), y: 0 }]);
		y = cardHeight(model, key) + (count ? COL : 0);
	}
	// Fill column by column: neighbours in the list stay on the same vertical trunk.
	let at = y, bottom = y;
	column.devices.forEach((key, i) => {
		if (i % perColumn === 0) at = y;
		items.push([key, { x: Math.floor(i / perColumn) * (CARD_W + COL), y: at }]);
		at += cardHeight(model, key) + ROW;
		bottom = Math.max(bottom, at - ROW);
	});
	return { w, h: bottom, items };
}

function unitBlock(model: Workbench, unit: Unit, rows: number, maxW: number): Block {
	const body = pack(unit.columns.map(c => columnBlock(model, c, rows)), maxW, UNIT, TIER);
	if (!unit.routers.length) return body;
	const at = new Map(body.items);
	const wanted = unit.routers.map(key => {
		const xs = (model.byDevice.get(key) ?? []).flatMap(c => at.get(`network:${c.network}`)?.x ?? []);
		return { key, x: xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0 };
	}).sort((a, b) => a.x - b.x);
	const perRow = Math.max(1, Math.floor((maxW + COL) / (CARD_W + COL)));
	const items: Block['items'] = [];
	let w = body.w, y = 0;
	for (let i = 0; i < wanted.length; i += perRow) {
		const row = wanted.slice(i, i + perRow), width = Math.max(body.w, row.length * (CARD_W + COL) - COL);
		// Sit above the mean of its switches; when crowded, slide right and then back left.
		let edge = 0;
		const xs = row.map(({ x }) => { const spot = Math.max(edge, snap(x)); edge = spot + CARD_W + COL; return spot; });
		edge = width;
		for (let j = xs.length - 1; j >= 0; j--) { xs[j] = Math.min(xs[j], edge - CARD_W); edge = xs[j] - COL; }
		for (const [j, { key }] of row.entries()) items.push([key, { x: xs[j], y }]);
		w = Math.max(w, width);
		y += CARD_H + ROW;
	}
	y += unit.columns.length ? TIER - ROW : -ROW;
	return { w, h: y + body.h, items: [...items, ...shifted(body, 0, y)] };
}

const framed = (block: Block): Block => ({ w: block.w + 2 * PAD, h: block.h + TITLE + PAD, items: shifted(block, PAD, TITLE) });

/**
 * Every device on one surface: backbone networks on top, then one block per project with its
 * routers, switches and instances from top to bottom. Wrap width and instance rows are searched so
 * that the whole picture is as large as possible in a surface of the given proportions.
 */
export function layout(model: Workbench, surface: { w: number; h: number }): Layout {
	const cards = cardsOf(model);
	const isBackbone = (n: Node) => n.shape === 'external' || n.shape === 'shared';
	const backbone = cards.filter(isBackbone).sort((a, b) => Number(a.shape === 'shared') - Number(b.shape === 'shared') || byName(a, b));
	const domains = new Map<string, Map<string, Node[]>>();
	for (const node of cards) if (!isBackbone(node)) {
		const domain = model.owners.get(node.project)?.domainId ?? '';
		const projects = domains.get(domain) ?? new Map<string, Node[]>();
		domains.set(domain, projects.set(node.project, [...(projects.get(node.project) ?? []), node]));
	}
	const title = (id: string) => model.owners.get(id)?.name ?? id;
	const groups = [...domains].map(([id, projects]) => ({
		id,
		projects: [...projects].map(([project, nodes]) => ({ id: project, nodes, units: buildUnits(model, nodes) }))
			.sort((a, b) => b.nodes.length - a.nodes.length || title(a.id).localeCompare(title(b.id))),
	})).sort((a, b) => Number(!a.id) - Number(!b.id) || b.projects.length - a.projects.length || a.id.localeCompare(b.id));
	// One project needs no box around its box.
	const nested = groups.length > 1 || (groups[0]?.projects.length ?? 0) > 1;
	const frames: Frame[] = groups.flatMap(g => [
		...(nested && g.id ? [{ key: `domain:${g.id}`, kind: 'domain' as const, id: g.id, members: g.projects.flatMap(p => p.nodes.map(n => n.key)) }] : []),
		...g.projects.map(p => ({ key: `project:${p.id}`, kind: 'project' as const, id: p.id, members: p.nodes.map(n => n.key) })),
	]);

	function compose(rows: number, maxW: number, inner: number): Block {
		const body = pack(groups.map(g => {
			const block = pack(g.projects.map(p => framed(pack(p.units.map(u => unitBlock(model, u, rows, inner)), inner, UNIT, TIER))), Math.max(inner, maxW / 2) + 2 * PAD, BLOCK, BLOCK);
			return nested && g.id ? framed(block) : block;
		}), maxW + 4 * PAD, BLOCK, BLOCK);
		const items: Block['items'] = [];
		const width = Math.max(body.w, CARD_W), perRow = Math.max(1, Math.floor((width + UNIT) / (CARD_W + UNIT)));
		let y = 0;
		for (let i = 0; i < backbone.length; i += perRow) {
			const row = backbone.slice(i, i + perRow);
			const left = snap((width - row.length * (CARD_W + UNIT) + UNIT) / 2);
			row.forEach((n, j) => items.push([n.key, { x: left + j * (CARD_W + UNIT), y }]));
			y += Math.max(...row.map(n => cardHeight(model, n.key))) + COL;
		}
		if (y) y += groups.length ? BACKBONE - COL : -COL;
		return { w: width, h: y + body.h, items: [...items, ...shifted(body, 0, y)] };
	}

	let best: Block | undefined, score = 0;
	for (let w = CARD_W; w < 12000; w = snap(Math.max(w + CARD_W + COL, w * 1.15))) for (const rows of [2, 3, 4, 5, 6, 8, 12]) for (const share of nested ? [1, 2, 3, 4] : [1]) {
		const inner = Math.max(CARD_W, snap(w / share));
		if (share > 1 && inner === CARD_W && w < share * CARD_W) continue;
		const block = compose(rows, w, inner);
		const zoom = Math.min(1, surface.w / (block.w + 60), surface.h / (block.h + 60));
		if (!best || zoom > score * 1.02) { best = block; score = zoom; }
	}
	return { boxes: new Map(best!.items.map(([key, p]) => [key, { ...p, w: CARD_W, h: cardHeight(model, key) }])), frames };
}

export const overlaps = (a: Box, b: Box, gap = 0) => a.x < b.x + b.w + gap && b.x < a.x + a.w + gap && a.y < b.y + b.h + gap && b.y < a.y + a.h + gap;

/** Dragged devices keep their saved spot; an automatic card that would sit under one steps aside. */
export function place(boxes: Map<string, Box>, saved: Record<string, Point>): Map<string, Box> {
	const result = new Map([...boxes].map(([key, box]) => [key, saved[key] ? { ...box, ...saved[key] } : box]));
	const pinned = [...result].filter(([key]) => saved[key]).map(([, box]) => box);
	for (const [key, box] of result) if (!saved[key] && pinned.some(p => overlaps(box, p))) {
		const others = [...result].filter(([k]) => k !== key).map(([, b]) => b);
		let at = box;
		for (let step = 0; step < 500 && others.some(o => overlaps(at, o, ROW)); step++) at = { ...at, y: at.y + ROW };
		result.set(key, at);
	}
	return result;
}

export function frameBox(frame: Frame, boxes: Map<string, Box>): Box | null {
	const members = frame.members.flatMap(key => boxes.get(key) ?? []);
	if (!members.length) return null;
	const depth = frame.kind === 'domain' ? 2 : 1, side = PAD * depth, top = TITLE * depth;
	const x = Math.min(...members.map(b => b.x)) - side, y = Math.min(...members.map(b => b.y)) - top;
	return { x, y, w: Math.max(...members.map(b => b.x + b.w)) + side - x, h: Math.max(...members.map(b => b.y + b.h)) + side - y };
}
