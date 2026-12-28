/**
 * Object URLs for the image studio. One download per key, at most `concurrency` at a time,
 * and only while somebody is waiting for it. Finished URLs stay until `clear()` or until
 * more than `limit` unused entries accumulate, so switching tabs never downloads again.
 */
export type ImageLoader = (signal: AbortSignal) => Promise<Blob>;
export type CachedImageState = { url: string } | { error: unknown };
type Listener = (state: CachedImageState) => void;

/** The content type a download must answer with, or the list of accepted ones. */
export type ImageTypes = string | readonly string[];

interface Entry {
	load: ImageLoader;
	mime: ImageTypes;
	listeners: Set<Listener>;
	url?: string;
	controller?: AbortController;
}

export class ImageBlobTypeError extends Error {}

export function createImageCache({ concurrency = 4, limit = 240 }: { concurrency?: number; limit?: number } = {}) {
	const entries = new Map<string, Entry>();
	const queue: string[] = [];
	let active = 0;

	function revoke(entry: Entry) {
		if (entry.url) URL.revokeObjectURL(entry.url);
		entry.url = undefined;
	}
	function evict() {
		if (entries.size <= limit) return;
		for (const [key, entry] of entries) {
			if (entries.size <= limit) return;
			if (!entry.url || entry.listeners.size) continue;
			revoke(entry);
			entries.delete(key);
		}
	}
	function fail(key: string, entry: Entry, error: unknown) {
		// A failure is not cached: the next subscription tries again.
		entries.delete(key);
		for (const listener of entry.listeners) listener({ error });
	}
	function pump() {
		while (active < concurrency && queue.length) {
			const key = queue.shift()!;
			const entry = entries.get(key);
			if (!entry || entry.url || entry.controller) continue;
			const controller = new AbortController();
			entry.controller = controller;
			active += 1;
			// The slot is returned on abort too, so a loader that ignores the signal cannot stall the queue.
			let released = false;
			const release = () => {
				if (released) return;
				released = true;
				active -= 1;
				pump();
			};
			controller.signal.addEventListener('abort', release, { once: true });
			const current = () => !controller.signal.aborted && entries.get(key) === entry;
			void entry.load(controller.signal).then((blob) => {
				if (!current()) return;
				entry.controller = undefined;
				const accepted = typeof entry.mime === 'string' ? [entry.mime] : entry.mime;
				if (!accepted.includes(blob.type)) return fail(key, entry, new ImageBlobTypeError(blob.type));
				entry.url = URL.createObjectURL(blob);
				for (const listener of entry.listeners) listener({ url: entry.url });
				evict();
			}, (error) => {
				if (current()) fail(key, entry, error);
			}).finally(release);
		}
	}

	return {
		/** The listener is called once, now if the image is cached. Returns the unsubscribe. */
		subscribe(key: string, mime: ImageTypes, load: ImageLoader, listener: Listener): () => void {
			let entry = entries.get(key);
			if (!entry) {
				entry = { load, mime, listeners: new Set() };
				queue.push(key);
			} else entries.delete(key); // Re-inserted below: least recently used entries are evicted first.
			entries.set(key, entry);
			entry.listeners.add(listener);
			if (entry.url) listener({ url: entry.url });
			else pump();
			const owned = entry;
			return () => {
				owned.listeners.delete(listener);
				if (owned.listeners.size || owned.url || entries.get(key) !== owned) return;
				entries.delete(key);
				const waiting = queue.indexOf(key);
				if (waiting >= 0) queue.splice(waiting, 1);
				owned.controller?.abort();
			};
		},
		peek: (key: string): string => entries.get(key)?.url ?? '',
		/** Keeps bytes that were already downloaded elsewhere, so their tile does not fetch them again. */
		put(key: string, blob: Blob): void {
			if (entries.has(key)) return;
			entries.set(key, { load: () => Promise.resolve(blob), mime: blob.type, listeners: new Set(), url: URL.createObjectURL(blob) });
			evict();
		},
		clear() {
			queue.length = 0;
			const dropped = [...entries.values()];
			entries.clear();
			for (const entry of dropped) {
				entry.controller?.abort();
				revoke(entry);
			}
		}
	};
}
export type ImageCache = ReturnType<typeof createImageCache>;
