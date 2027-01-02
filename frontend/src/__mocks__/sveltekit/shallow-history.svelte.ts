// Shallow routing over jsdom's real history: like Kit, page.url stays at the loaded route
// while pushState/replaceState/popstate only change page.state.
export const page = $state({ url: new URL('http://localhost/'), state: {} as App.PageState, data: {} });

/** A real navigation: unlike shallow routing it loads the route, so page.url follows and the state starts empty. */
export async function goto(url: string | URL, options: { replaceState?: boolean; state?: App.PageState } = {}): Promise<void> {
	const state = options.state ?? {};
	history[options.replaceState ? 'replaceState' : 'pushState']({ app: $state.snapshot(state), navigated: true }, '', url);
	page.url = new URL(window.location.href);
	page.state = state;
}

export function pushState(url: string | URL, state: App.PageState): void {
	history.pushState({ app: $state.snapshot(state) }, '', url);
	page.state = state;
}

export function replaceState(url: string | URL, state: App.PageState): void {
	history.replaceState({ app: $state.snapshot(state) }, '', url);
	page.state = state;
}

/** Load a document at `url`; Kit starts with an empty page.state even after a reload. */
export function loadDocument(url: string): void {
	history.pushState(null, '', url);
	page.url = new URL(window.location.href);
	page.state = {};
}

window.addEventListener('popstate', (event) => {
	page.state = event.state?.app ?? {};
	const shallow = event.state?.app && !event.state.navigated;
	if (!shallow) page.url = new URL(window.location.href);
});
