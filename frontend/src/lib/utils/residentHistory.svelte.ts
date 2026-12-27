import type { HistoryLane, HistoryResponse } from '$lib/types/gpuReservation';
import type { TimelineRange } from './gpuTimeline';
import { HISTORY_TILES, historyTile, historyTilesFor, residentGraph, withSharedMemory, type HistoryTile, type ResidentGraph } from './residentMetrics';

const SETTLE_MS = 150;
const PARALLEL = 2;
const KEPT_TILES = 24;
/** The running step changes; the answer for older ones can still grow when a sample arrives late. */
const FRESH_MS = 50_000;
const READING_WINDOW_MS = 10 * 60_000;
const READING_METRICS = ['gpu_util', 'gpu_mem', 'cpu', 'memory'];

interface Kept { tile: HistoryTile; index: number; readAt: number; complete: boolean }
type Read = (params: URLSearchParams, signal: AbortSignal) => Promise<HistoryResponse>;

/**
 * Loads the measurements for the part of the calendar that somebody looks at.
 *
 * Scrolling only moves the wanted period: a request starts when the movement settles, at most two run at once, one that
 * is no longer wanted is cancelled, and what was loaded before is shown again without asking.
 */
export class ResidentHistory {
	/** Loaded parts for the current zoom level and graph. */
	tiles = $state.raw<ReadonlyMap<number, HistoryTile>>(new Map());
	/** The latest measurements, independent of what is in view. */
	readings = $state.raw<ReadonlyMap<string, HistoryLane>>(new Map());
	readAt = $state.raw<number | null>(null);
	failed = $state(false);
	loading = $state(false);

	#read: Read;
	#clock: () => number;
	#earliest: () => number;
	#kept = new Map<string, Kept>();
	#running = new Map<string, AbortController>();
	#broken = new Set<string>();
	#timer: ReturnType<typeof setTimeout> | undefined;
	#latest: AbortController | undefined;
	#view: { range: TimelineRange; graph: ResidentGraph; from: number; to: number } | null = null;

	constructor(read: Read, earliest: () => number, clock: () => number = Date.now) {
		this.#read = read;
		this.#earliest = earliest;
		this.#clock = clock;
	}

	show(range: TimelineRange, graphKey: string, from: number, to: number): void {
		const graph = residentGraph(graphKey);
		const before = this.#view;
		const switched = before?.range !== range || before.graph.key !== graph.key;
		this.#view = { range, graph, from, to };
		clearTimeout(this.#timer);
		if (switched) {
			this.#broken.clear();
			this.#publish();
			this.#sync();
			// The usual values are read with the bookings; another graph shows other ones.
			if (before ? before.graph.key !== graph.key : graph.metrics.some((metric) => !READING_METRICS.includes(metric))) void this.#readLatest();
		} else {
			this.#timer = setTimeout(() => this.#sync(), SETTLE_MS);
		}
	}

	/** Reads what may have changed since the last time. The view does not move and nothing disappears meanwhile. */
	refresh(): void {
		this.#broken.clear();
		this.#sync();
		void this.#readLatest();
	}

	/** Another person or project: nothing that was loaded before may stay. */
	reset(): void {
		this.stop();
		this.#kept.clear();
		this.#broken.clear();
		this.tiles = new Map();
		this.readings = new Map();
		this.readAt = null;
		this.failed = false;
		this.#view = null;
	}

	stop(): void {
		clearTimeout(this.#timer);
		this.#latest?.abort();
		for (const request of this.#running.values()) request.abort();
		this.#running.clear();
		this.loading = false;
	}

	#key(index: number): string {
		const view = this.#view!;
		return `${view.range}:${view.graph.key}:${index}`;
	}

	#sync(): void {
		const view = this.#view;
		if (!view) return;
		const now = this.#clock();
		const wanted = historyTilesFor(view.range, view.from, view.to, this.#earliest(), now).map((index) => ({ index, key: this.#key(index) }));
		for (const [key, request] of this.#running) {
			if (wanted.some((item) => item.key === key)) continue;
			request.abort();
			this.#running.delete(key);
		}
		for (const { index, key } of wanted) {
			if (this.#running.size >= PARALLEL) break;
			const kept = this.#kept.get(key);
			if (this.#running.has(key) || this.#broken.has(key) || (kept && (kept.complete || now - kept.readAt < FRESH_MS))) continue;
			void this.#load(view.range, view.graph, index, key);
		}
		this.loading = this.#running.size > 0;
	}

	async #load(range: TimelineRange, graph: ResidentGraph, index: number, key: string): Promise<void> {
		const { step, span } = HISTORY_TILES[range];
		const request = new AbortController();
		this.#running.set(key, request);
		const now = this.#clock();
		const params = new URLSearchParams({
			from: new Date(index * span).toISOString(), to: new Date((index + 1) * span).toISOString(),
			step: String(step), metrics: [...new Set([...graph.metrics, 'cpu', 'memory'])].join(','),
		});
		try {
			const tile = historyTile(await this.#read(params, request.signal), index, range);
			if (request.signal.aborted) return;
			this.#kept.delete(key);
			this.#kept.set(key, { tile, index, readAt: now, complete: tile.end + READING_WINDOW_MS < now });
			while (this.#kept.size > KEPT_TILES) this.#kept.delete(this.#kept.keys().next().value!);
			this.failed = false;
			this.#publish();
		} catch {
			if (request.signal.aborted) return;
			// Asked again only by the next refresh, never in a loop.
			this.#broken.add(key);
			this.failed = true;
		}
		if (this.#running.get(key) === request) this.#running.delete(key);
		this.#sync();
	}

	#publish(): void {
		const prefix = this.#view ? this.#key(0).slice(0, -1) : '';
		this.tiles = new Map([...this.#kept].filter(([key]) => key.startsWith(prefix)).map(([, kept]) => [kept.index, kept.tile]));
	}

	async #readLatest(): Promise<void> {
		this.#latest?.abort();
		const request = this.#latest = new AbortController();
		const now = this.#clock();
		const more = [...new Set(['gpu_mem_total', ...(this.#view?.graph.metrics ?? [])])].filter((metric) => !READING_METRICS.includes(metric));
		try {
			const answers = await Promise.all([READING_METRICS, more].filter((metrics) => metrics.length).map((metrics) => this.#read(new URLSearchParams({
				from: new Date(now - READING_WINDOW_MS).toISOString(), to: new Date(now).toISOString(), step: '120', metrics: metrics.join(','),
			}), request.signal)));
			if (request.signal.aborted) return;
			const lanes = new Map<string, HistoryLane>();
			for (const answer of answers) {
				for (const lane of answer.lanes) {
					const known = lanes.get(lane.resident_id);
					const devices = { ...known?.gpu_metrics };
					for (const [index, metrics] of Object.entries(lane.gpu_metrics)) devices[Number(index)] = { ...devices[Number(index)], ...metrics };
					lanes.set(lane.resident_id, {
						...lane, metrics: { ...known?.metrics, ...lane.metrics }, gpu_metrics: devices,
						memory_split: lane.memory_split ?? known?.memory_split,
					});
				}
			}
			this.readings = new Map([...lanes].map(([id, lane]) => [id, withSharedMemory(lane)]));
			const seen = answers.flatMap((answer) => answer.lanes.flatMap((lane) => Object.values(lane.metrics)
				.map((series) => answer.start + series.values.findLastIndex((value) => value !== null) * answer.step_s)
				.filter((at) => at >= answer.start)));
			this.readAt = seen.length ? Math.min(now, (Math.max(...seen) + 120) * 1000) : null;
		} catch {
			// Values of a machine that can no longer be read are not its present state.
			if (!request.signal.aborted) {
				this.readings = new Map();
				this.readAt = null;
				this.failed = true;
			}
		}
	}
}
