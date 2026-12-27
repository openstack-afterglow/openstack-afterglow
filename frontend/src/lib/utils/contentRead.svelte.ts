import { createCoalescedRefresh } from './coalescedRefresh';

export interface ReadScope {
	key: string;
	ready: boolean;
}

/** One independently refreshable, owner-scoped read. Errors do not erase its settled value. */
export function createContentRead<T>(
	scope: () => ReadScope,
	read: (force: boolean) => Promise<T>,
) {
	let value = $state.raw<T>();
	let error = $state.raw<unknown>();
	let pending = $state(false);
	let queue: ReturnType<typeof createCoalescedRefresh> | undefined;
	let owner = $state<string>();
	let generation = 0;

	function reset() {
		++generation;
		queue?.dispose();
		queue = undefined;
		owner = undefined;
		value = undefined;
		error = undefined;
		pending = false;
	}

	function currentQueue() {
		const { key, ready } = scope();
		if (owner !== key) reset();
		if (!ready) return;
		if (queue) return queue;
		owner = key;
		const epoch = generation;
		const owns = () => generation === epoch && scope().ready && scope().key === key;
		queue = createCoalescedRefresh(async (force) => {
			if (!owns()) return;
			pending = true;
			try {
				const next = await read(force);
				if (!owns()) return;
				value = next;
				error = undefined;
			} catch (cause) {
				if (owns()) error = cause;
			} finally {
				if (owns()) pending = false;
			}
		});
		return queue;
	}

	const isCurrent = () => scope().ready && scope().key === owner;
	return {
		get value() { return isCurrent() ? value : undefined; },
		get error() { return isCurrent() ? error : undefined; },
		get pending() { return isCurrent() && pending; },
		get loading() { return scope().ready && (!isCurrent() || (pending && value === undefined)); },
		run: (force = false) => currentQueue()?.run(force) ?? Promise.resolve(),
		invalidate: () => currentQueue()?.invalidate() ?? Promise.resolve(),
		reset,
	};
}
