// Node's global BroadcastChannel crosses Vitest worker threads, so auth state from
// one test file would reach another. Tests that exercise tab sync install their own stub.
class IsolatedBroadcastChannel extends EventTarget {
	onmessage: ((event: MessageEvent) => void) | null = null;
	onmessageerror: ((event: MessageEvent) => void) | null = null;
	constructor(readonly name: string) {
		super();
	}
	postMessage(): void {}
	close(): void {}
}

globalThis.BroadcastChannel = IsolatedBroadcastChannel as unknown as typeof BroadcastChannel;
