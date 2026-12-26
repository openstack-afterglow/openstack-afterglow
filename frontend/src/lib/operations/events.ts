/**
 * What the API client tells the operation tracker. It is a separate module because the tracker itself uses the client.
 * Only accepted changes are published: a refused request is explained by the page that sent it.
 */
export interface MutationEvent {
	method: string;
	/** Path as it was requested, with its query. */
	path: string;
	body: unknown;
	response: unknown;
	token: string | undefined;
	projectId: string | undefined;
	/** When the request left and when its answer arrived; several requests of one action follow each other closely. */
	sentAt: number;
	answeredAt: number;
}

type Listener<T> = (value: T) => void;

const mutations = new Set<Listener<MutationEvent>>();
const reads = new Set<Listener<unknown>>();

/** Observers never change the outcome of the request that they observe. */
function publish<T>(listeners: Set<Listener<T>>, value: T): void {
	for (const listener of listeners) {
		try { listener(value); } catch (error) { console.error('[operations]', error); }
	}
}

export function publishMutation(event: MutationEvent): void { publish(mutations, event); }
/** Answers of lists and details, from which the tracker learns names. A deletion only knows the id. */
export function publishRead(value: unknown): void { if (reads.size) publish(reads, value); }

export function onMutation(listener: Listener<MutationEvent>): () => void {
	mutations.add(listener);
	return () => mutations.delete(listener);
}
export function onRead(listener: Listener<unknown>): () => void {
	reads.add(listener);
	return () => reads.delete(listener);
}
