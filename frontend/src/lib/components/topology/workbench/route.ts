import { GRID, type Box, type Point } from './layout';

/** `from` is the switch end, `to` the device end. Cables of one net may share a trunk. */
export interface Link { key: string; net: string; from: string; to: string; router: boolean }
export interface Route { key: string; net: string; points: Point[] }

const SHARED = .55, BEND = 4, NEAR = 1.5, CROSS = 6, OVERLAP = 400, LABEL = 5, MARGIN = 8;
type Side = 'top' | 'right' | 'bottom' | 'left';

/**
 * Orthogonal routing on the layout grid. Cards are walls, running along another network's cable is
 * close to forbidden, crossing one costs a detour, and joining a cable of the same network is
 * cheap, so each switch grows one readable tree instead of a fan of parallel lines.
 */
export function routeLinks(boxes: Map<string, Box>, links: Link[], avoid: Box[] = []): Route[] {
	const used = links.filter(l => boxes.has(l.from) && boxes.has(l.to));
	if (!used.length) return [];
	const all = [...boxes.values()];
	const ox = Math.floor(Math.min(...all.map(b => b.x)) / GRID) - MARGIN, oy = Math.floor(Math.min(...all.map(b => b.y)) / GRID) - MARGIN;
	const cols = Math.ceil(Math.max(...all.map(b => b.x + b.w)) / GRID) + MARGIN - ox + 1;
	const rows = Math.ceil(Math.max(...all.map(b => b.y + b.h)) / GRID) + MARGIN - oy + 1;
	const size = cols * rows;
	const wall = new Uint8Array(size), soft = new Float32Array(size);
	/** Which network already runs through a grid point, horizontally [0] and vertically [1]. */
	const lanes = [new Int32Array(size), new Int32Array(size)];
	const cell = (x: number, y: number) => (y - oy) * cols + x - ox;
	const paint = (b: Box, pad: number, set: (i: number) => void) => {
		const x0 = Math.max(ox, Math.ceil(b.x / GRID) - pad), x1 = Math.min(ox + cols - 1, Math.floor((b.x + b.w) / GRID) + pad);
		const y0 = Math.max(oy, Math.ceil(b.y / GRID) - pad), y1 = Math.min(oy + rows - 1, Math.floor((b.y + b.h) / GRID) + pad);
		for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) set(cell(x, y));
	};
	for (const b of avoid) paint(b, 0, i => { soft[i] = LABEL; });
	for (const b of all) paint(b, 1, i => { soft[i] = Math.max(soft[i], NEAR); });
	for (const b of all) paint(b, 0, i => { wall[i] = 1; });
	// The outer columns are walls too, so that a step sideways never wraps into the next row.
	for (let y = 0; y < rows; y++) wall[y * cols] = wall[y * cols + cols - 1] = 1;
	const nets = new Map([...new Set(used.map(l => l.net))].map((net, i) => [net, i + 1]));

	/** Places where a cable may touch a card, with the price of using each. */
	function ports(b: Box, prefer: Partial<Record<Side, number>>) {
		const result: { state: number; cost: number }[] = [];
		const x0 = b.x / GRID, x1 = x0 + b.w / GRID, y0 = b.y / GRID, y1 = y0 + b.h / GRID, cx = Math.round((x0 + x1) / 2), cy = y0 + 3;
		for (const [side, y] of [['top', y0], ['bottom', y1]] as const) for (let x = x0 + 2; x <= x1 - 2; x++)
			result.push({ state: cell(x, y) * 2 + 1, cost: (prefer[side] ?? 18) + Math.abs(x - cx) * .4 });
		for (const [side, x] of [['left', x0], ['right', x1]] as const) for (let y = y0 + 1; y <= y1 - 1; y++)
			result.push({ state: cell(x, y) * 2, cost: (prefer[side] ?? 18) + Math.abs(y - cy) * 1.2 });
		return result;
	}

	// A state is a grid point plus the direction of travel (0 horizontal, 1 vertical).
	const cost = new Float64Array(size * 2), back = new Int32Array(size * 2), goalCost = new Float64Array(size * 2);
	const seen = new Uint32Array(size * 2), closed = new Uint32Array(size * 2), goal = new Uint32Array(size * 2);
	let stamp = 0, heapF: number[] = [], heapS: number[] = [];
	function push(f: number, s: number) {
		let i = heapF.length;
		for (let p; i && heapF[p = (i - 1) >> 1] > f; i = p) { heapF[i] = heapF[p]; heapS[i] = heapS[p]; }
		heapF[i] = f; heapS[i] = s;
	}
	function pop() {
		const top = heapS[0], f = heapF.pop()!, s = heapS.pop()!, n = heapF.length;
		if (!n) return top;
		let i = 0;
		for (let c; (c = 2 * i + 1) < n; i = c) {
			if (c + 1 < n && heapF[c + 1] < heapF[c]) c++;
			if (heapF[c] >= f) break;
			heapF[i] = heapF[c]; heapS[i] = heapS[c];
		}
		heapF[i] = f; heapS[i] = s;
		return top;
	}
	const foreign = (axis: number, i: number, net: number) => lanes[axis][i] !== 0 && lanes[axis][i] !== net;

	function find(link: Link): number[] | null {
		const a = boxes.get(link.from)!, b = boxes.get(link.to)!, net = nets.get(link.net)!;
		stamp++; heapF = []; heapS = [];
		const below = b.y >= a.y + a.h;
		const gx0 = b.x / GRID - ox, gx1 = gx0 + b.w / GRID, gy0 = b.y / GRID - oy, gy1 = gy0 + b.h / GRID;
		const guess = (i: number) => {
			const x = i % cols, y = (i - x) / cols;
			return SHARED * (Math.max(gx0 - x, 0, x - gx1) + Math.max(gy0 - y, 0, y - gy1));
		};
		// A point where another network already ends is priced out, so cables get separate sockets.
		for (const { state, cost: c } of ports(b, !link.router ? { left: 0, right: 0, top: 10 } : below ? { top: 0 } : { bottom: 0 })) {
			goal[state] = stamp;
			goalCost[state] = c + (foreign(state & 1, state >> 1, net) ? OVERLAP : 0);
		}
		for (const { state, cost: c } of ports(a, below ? { bottom: 0 } : { top: 0 })) {
			seen[state] = stamp; back[state] = -1;
			cost[state] = c + (foreign(state & 1, state >> 1, net) ? OVERLAP : 0);
			push(cost[state] + guess(state >> 1), state);
		}
		let finish = -1, limit = Infinity;
		while (heapF.length && heapF[0] < limit) {
			const s = pop();
			if (closed[s] === stamp) continue;
			closed[s] = stamp;
			const i = s >> 1, axis = s & 1;
			for (let next = 0; next < 2; next++) {
				if (next !== axis && back[s] < 0) continue;
				for (const j of next ? [i - cols, i + cols] : [i - 1, i + 1]) {
					const t = j * 2 + next, end = goal[t] === stamp;
					if (j < 0 || j >= size || (wall[j] && !end) || back[s] >> 1 === j) continue;
					const step = (lanes[next][j] === net ? SHARED : 1) + soft[j] + (foreign(next, j, net) ? OVERLAP : 0) + (foreign(1 - next, j, net) ? CROSS : 0)
						+ (next !== axis ? BEND + (foreign(next, i, net) ? OVERLAP : 0) : 0);
					const total = cost[s] + step + (end ? goalCost[t] : 0);
					if (end ? total >= limit : seen[t] === stamp && cost[t] <= total) continue;
					seen[t] = stamp; cost[t] = total; back[t] = s;
					if (end) { limit = total; finish = t; } else push(total + guess(j), t);
				}
			}
		}
		if (finish < 0) return null;
		const path: number[] = [];
		for (let s = finish; s >= 0; s = back[s]) path.push(s >> 1);
		return path.reverse();
	}

	const span = (l: Link) => {
		const a = boxes.get(l.from)!, b = boxes.get(l.to)!;
		return Math.abs(a.x + a.w / 2 - b.x - b.w / 2) + Math.abs(a.y - b.y);
	};
	// Short local cables first; long ones find their way around the finished trees.
	return used.map(l => ({ l, d: span(l) })).sort((p, q) => p.d - q.d || (p.l.key < q.l.key ? -1 : 1)).flatMap(({ l }) => {
		const path = find(l);
		if (!path) return [];
		const net = nets.get(l.net)!, points: Point[] = [];
		const axisOf = (i?: number, j?: number) => i === undefined || j === undefined ? -1 : Math.abs(i - j) === 1 ? 0 : 1;
		path.forEach((i, n) => {
			const into = axisOf(path[n - 1], i), out = axisOf(i, path[n + 1]);
			for (const axis of [into, out]) if (axis >= 0 && !lanes[axis][i]) lanes[axis][i] = net;
			if (into !== out) points.push({ x: (i % cols + ox) * GRID, y: (Math.floor(i / cols) + oy) * GRID });
		});
		return [{ key: l.key, net: l.net, points }];
	});
}

/** A plain elbow between card centres for a card that is being dragged right now. */
export function elbow(a: Box, b: Box): Point[] {
	const from = { x: a.x + a.w / 2, y: a.y + a.h / 2 }, to = { x: b.x + b.w / 2, y: b.y + b.h / 2 };
	return [from, { x: from.x, y: to.y }, to];
}

export const pathOf = (points: Point[]) => points.map((p, i) => `${i ? 'L' : 'M'}${p.x} ${p.y}`).join('');

/** Grid points a route passes, by direction. Used to count crossings and shared stretches. */
function trace(routes: Route[]) {
	const lanes = [new Map<string, Set<string>>(), new Map<string, Set<string>>()];
	for (const r of routes) for (let i = 1; i < r.points.length; i++) {
		const a = r.points[i - 1], b = r.points[i], axis = a.y === b.y ? 0 : 1;
		const steps = (Math.abs(a.x - b.x) + Math.abs(a.y - b.y)) / GRID;
		for (let n = 0; n < steps; n++) {
			const mid = `${a.x + (b.x - a.x) * (n + .5) / steps}/${a.y + (b.y - a.y) * (n + .5) / steps}`;
			lanes[axis].set(mid, (lanes[axis].get(mid) ?? new Set()).add(r.net));
		}
	}
	return lanes;
}
/** Stretches where two networks run on top of each other. The router keeps this at zero. */
export const sharedLanes = (routes: Route[]) => trace(routes).reduce((sum, lane) => sum + [...lane.values()].filter(nets => nets.size > 1).length, 0);

export function crossings(routes: Route[]): number {
	const found = new Set<string>();
	const segments = routes.flatMap(r => r.points.slice(1).map((b, i) => ({ a: r.points[i], b, net: r.net })));
	for (const h of segments) if (h.a.y === h.b.y) for (const v of segments) if (v.net !== h.net && v.a.x === v.b.x) {
		const inside = (n: number, p: number, q: number) => n > Math.min(p, q) && n < Math.max(p, q);
		if (inside(v.a.x, h.a.x, h.b.x) && inside(h.a.y, v.a.y, v.b.y)) found.add(`${v.a.x}/${h.a.y}/${[h.net, v.net].sort().join('|')}`);
	}
	return found.size;
}
