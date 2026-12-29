/**
 * Lets a real tutorial run see the requests that the person's own clicks cause. The API client calls
 * `observeTourRequest`; without a run it does nothing. An observer never sends, changes or repeats a request.
 */
export type TourRequestSettled = (response: Response | null) => void;
export type TourRequestObserver = (request: { method: string; path: string; body: unknown }) => TourRequestSettled | undefined;

let observer: TourRequestObserver | null = null;

export function setTourRequestObserver(next: TourRequestObserver | null): void {
	observer = next;
}

export function observeTourRequest(path: string, method: string | undefined, body: unknown): TourRequestSettled | undefined {
	if (!observer) return undefined;
	try {
		const settled = observer({ method: (method ?? 'GET').toUpperCase(), path, body });
		if (!settled) return undefined;
		// A broken observer must never break the request it watches.
		return (response) => { try { settled(response); } catch { /* the run record stays as it was */ } };
	} catch {
		return undefined;
	}
}
