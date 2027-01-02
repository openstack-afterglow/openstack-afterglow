import { intlLocale } from '$lib/i18n/runtime.svelte';
import type { TopologyTraffic, TrafficHistoryPoint, TrafficRate } from '$lib/types/topology';
import { edgeIntensity, flowRate } from '../topologyHelpers';
import { GRID, type Point } from './layout';
import { linkKey, type Workbench } from './model';
import { pathOf } from './route';

/** Collected rates average the last two minutes; without a newer answer for that long they say nothing about now. */
export const STALE_MS = 120_000;
const KEEP_S = 15 * 60;

/**
 * Measured rates by node key and by link key (`linkKey`). `rx` runs from the switch to the device.
 * A missing entry means "not measured" and is never replaced by an estimate. The canvas only
 * depends on this shape, so another source of link rates can be shown by building the same maps.
 */
export interface Loads { devices: ReadonlyMap<string, TrafficRate>; links: ReadonlyMap<string, TrafficRate> }

const add = (a: TrafficRate | undefined, b: TrafficRate): TrafficRate => ({ rx_bps: (a?.rx_bps ?? 0) + b.rx_bps, tx_bps: (a?.tx_bps ?? 0) + b.tx_bps });

export function rateOf(traffic: TopologyTraffic, key: string): TrafficRate | undefined {
	const at = key.indexOf(':'), id = key.slice(at + 1);
	return ({ instance: traffic.instances, network: traffic.networks, router: traffic.routers, lb: traffic.load_balancers } as Record<string, Record<string, TrafficRate> | undefined>)[key.slice(0, at)]?.[id];
}

export function buildLoads(model: Workbench, traffic: TopologyTraffic | null): Loads | null {
	if (!traffic) return null;
	const devices = new Map<string, TrafficRate>(), links = new Map<string, TrafficRate>();
	for (const node of model.nodes.values()) {
		const rate = rateOf(traffic, node.key);
		if (rate) devices.set(node.key, rate);
		if (node.kind !== 'instance') continue;
		const cables = model.byDevice.get(node.key) ?? [];
		for (const c of cables) {
			// The total of a single-NIC instance is the rate of its only link. With more NICs it cannot be attributed.
			const port = (c.port && traffic.interfaces?.[c.port]) || (cables.length === 1 ? rate : undefined);
			if (port) links.set(linkKey(c), add(links.get(linkKey(c)), port));
		}
	}
	return devices.size || links.size ? { devices, links } : null;
}

/** Keeps the answers of the running poll for sparklines. A pause longer than the rate window starts over. */
export function remember(samples: TopologyTraffic[], next: TopologyTraffic): TopologyTraffic[] {
	const last = samples.at(-1);
	if (last && next.ts <= last.ts) return samples;
	if (last && next.ts - last.ts > STALE_MS / 1000) return [next];
	return [...samples.filter(s => next.ts - s.ts <= KEEP_S), next];
}
export function seriesOf(samples: TopologyTraffic[], key: string): TrafficHistoryPoint[] {
	return samples.flatMap(s => {
		const rate = rateOf(s, key);
		return rate ? [{ ts: s.ts, rx_bps: rate.rx_bps, tx_bps: rate.tx_bps }] : [];
	});
}

/** Lower bounds of the busier colour steps. Below the first one a link counts as quiet. */
export const LEVELS = [1e4, 1e6, 1e8] as const;
export const levelOf = (bps: number) => LEVELS.filter(at => bps >= at).length;
export const widthOf = (bps: number) => Math.round(edgeIntensity(bps).width * 15) / 10;

export function bitrate(bps: number): string {
	const step = bps >= 1e9 ? 3 : bps >= 1e6 ? 2 : bps >= 1e3 ? 1 : 0;
	const value = bps / 1000 ** step;
	return `${new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: value < 10 && step ? 1 : 0 }).format(value)} ${['bps', 'kbps', 'Mbps', 'Gbps'][step]}`;
}

export interface Segment {
	key: string; d: string; measured: boolean; bps: number; level: number; width: number;
	/** Seconds per dash step, only while one direction carries more. The path then runs that way. */
	flow?: number; arrow?: Point & { angle: number };
}
export const DASH = 20;

/**
 * Splits the cables of one network where they join, so a shared trunk is drawn once with the sum of
 * the measured links behind it. A stretch is unmeasured only if none of its links has a rate.
 */
export function segments(lines: { key: string; points: Point[] }[], rates: ReadonlyMap<string, TrafficRate>): Segment[] {
	interface Edge { ahead: number; behind: number; measured: boolean }
	const edges = new Map<string, Edge>();
	const idOf = (a: Point, b: Point) => {
		const flip = a.x > b.x || (a.x === b.x && a.y > b.y), [p, q] = flip ? [b, a] : [a, b];
		return { id: `${p.x},${p.y},${q.x},${q.y}`, flip };
	};
	const steps = (points: Point[]) => points.slice(1).flatMap((b, i) => {
		const a = points[i], n = Math.max(1, Math.round((Math.abs(a.x - b.x) + Math.abs(a.y - b.y)) / GRID));
		const at = (k: number) => ({ x: a.x + (b.x - a.x) * k / n, y: a.y + (b.y - a.y) * k / n });
		return Array.from({ length: n }, (_, k) => [at(k), at(k + 1)] as const);
	});
	const walked = lines.map(line => ({ line, path: steps(line.points) }));
	for (const { line, path } of walked) {
		const rate = rates.get(line.key);
		for (const [a, b] of path) {
			const { id, flip } = idOf(a, b), edge = edges.get(id) ?? { ahead: 0, behind: 0, measured: false };
			if (rate) {
				edge.measured = true;
				edge.ahead += flip ? rate.tx_bps : rate.rx_bps;
				edge.behind += flip ? rate.rx_bps : rate.tx_bps;
			}
			edges.set(id, edge);
		}
	}
	const result: Segment[] = [], drawn = new Set<string>();
	for (const { path } of walked) {
		let points: Point[] = [], ahead = 0, behind = 0, measured = false;
		const flush = () => {
			if (points.length > 1) result.push(segment(points, ahead, behind, measured));
			points = [];
		};
		for (const [a, b] of path) {
			const { id, flip } = idOf(a, b);
			if (drawn.has(id)) { flush(); continue; }
			drawn.add(id);
			const edge = edges.get(id)!, [f, r] = flip ? [edge.behind, edge.ahead] : [edge.ahead, edge.behind];
			if (points.length && (f !== ahead || r !== behind || edge.measured !== measured)) flush();
			if (!points.length) { points = [a]; ahead = f; behind = r; measured = edge.measured; }
			points.push(b);
		}
		flush();
	}
	return result;
}

function segment(steps: Point[], ahead: number, behind: number, measured: boolean): Segment {
	const along = behind > ahead ? steps.toReversed() : steps;
	const points = along.filter((p, i) => {
		const a = along[i - 1], b = along[i + 1];
		return !a || !b || Math.sign(p.x - a.x) !== Math.sign(b.x - p.x) || Math.sign(p.y - a.y) !== Math.sign(b.y - p.y);
	});
	const bps = ahead + behind, d = pathOf(points);
	const base = { key: d, d, measured, bps, level: levelOf(bps), width: widthOf(bps) };
	if (!measured || ahead === behind) return base;
	const length = (i: number) => Math.abs(points[i].x - points[i - 1].x) + Math.abs(points[i].y - points[i - 1].y);
	let longest = 1;
	for (let i = 2; i < points.length; i++) if (length(i) > length(longest)) longest = i;
	const a = points[longest - 1], b = points[longest];
	return { ...base, flow: Math.round(DASH / flowRate(bps).speed * 100) / 100,
		arrow: length(longest) >= 40 ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, angle: Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI } : undefined };
}
