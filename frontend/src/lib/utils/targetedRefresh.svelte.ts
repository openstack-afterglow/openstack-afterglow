const REFRESH_DELAY_MS = 4_000;
const CONCURRENCY = 4;

interface TargetedRefreshOptions<T> {
	enabled(): boolean;
	/** Change on owner/selection changes or when a full refresh supersedes the snapshot. */
	scope(): string | number;
	targets(): readonly string[];
	read(id: string, signal: AbortSignal): Promise<T>;
	apply(id: string, result: T): void;
}

/** Refresh only the current transitional items, independently of the regular view refresh. */
export function createTargetedRefresh<T>(options: TargetedRefreshOptions<T>): void {
	const armed = $derived(options.enabled() && options.targets().length > 0);
	const scope = $derived(options.scope());
	let nextTargetId: string | undefined;

	$effect(() => {
		if (!armed) return;
		void scope;
		let disposed = false;
		let timer: number | undefined;
		let round: AbortController | undefined;
		const available = () => !disposed && armed && !document.hidden && navigator.onLine !== false;

		function schedule() {
			window.clearTimeout(timer);
			if (available() && !round) timer = window.setTimeout(run, REFRESH_DELAY_MS);
		}

		async function run() {
			if (!available() || round) return;
			const controller = new AbortController();
			round = controller;
			const owner = options.scope();
			const targets = [...new Set(options.targets())];
			const current = () => available() && !controller.signal.aborted && owner === options.scope();
			let next = nextTargetId === undefined ? 0 : Math.max(0, targets.indexOf(nextTargetId));
			let remaining = targets.length;

			async function worker() {
				while (current() && remaining > 0) {
					const id = targets[next];
					next = (next + 1) % targets.length;
					remaining--;
					if (!options.targets().includes(id)) continue;
					try {
						nextTargetId = targets[next];
						const result = await options.read(id, controller.signal);
						if (current() && options.targets().includes(id)) options.apply(id, result);
					} catch {
						// A failed observation does not replace the last confirmed state.
					}
				}
			}

			try {
				await Promise.all(Array.from({ length: Math.min(CONCURRENCY, targets.length) }, worker));
			} finally {
				round = undefined;
				schedule();
			}
		}

		function onAvailability() {
			if (!available()) round?.abort();
			schedule();
		}
		document.addEventListener('visibilitychange', onAvailability);
		window.addEventListener('online', onAvailability);
		window.addEventListener('offline', onAvailability);
		schedule();
		return () => {
			disposed = true;
			window.clearTimeout(timer);
			round?.abort();
			document.removeEventListener('visibilitychange', onAvailability);
			window.removeEventListener('online', onAvailability);
			window.removeEventListener('offline', onAvailability);
		};
	});
}
