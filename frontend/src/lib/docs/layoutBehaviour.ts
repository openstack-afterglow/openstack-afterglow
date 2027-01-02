/** Scroll behaviour of the documentation layout (DESIGN.md "Docs pages"). Plain DOM, no libraries. */

export type HeaderState = 'top' | 'entering' | 'floating' | 'leaving';

/** `past`: the page opening has left the screen. Turning back during the exit keeps the bar without replaying the entrance. */
export function nextHeaderState(state: HeaderState, past: boolean, reducedMotion: boolean): HeaderState {
	if (past) {
		if (state === 'top') return reducedMotion ? 'floating' : 'entering';
		return state === 'leaving' ? 'floating' : state;
	}
	if (state === 'top') return 'top';
	return reducedMotion ? 'top' : 'leaving';
}

/** The last heading at or above the reading line; `headings` are in document order. */
export function currentHeading(headings: { id: string; top: number }[], line: number): string | undefined {
	let current: string | undefined;
	for (const heading of headings) if (heading.top <= line) current = heading.id;
	return current;
}

export const reducedMotion = (): boolean => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

/** Runs `update` on scroll and resize, at most once per animation frame. */
function onFrame(update: () => void): () => void {
	let frame = 0;
	const schedule = () => {
		frame ||= requestAnimationFrame(() => {
			frame = 0;
			update();
		});
	};
	window.addEventListener('scroll', schedule, { passive: true });
	window.addEventListener('resize', schedule);
	const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(schedule);
	observer?.observe(document.body);
	schedule();
	return () => {
		cancelAnimationFrame(frame);
		window.removeEventListener('scroll', schedule);
		window.removeEventListener('resize', schedule);
		observer?.disconnect();
	};
}

/** Svelte action: sets `data-state` on the header from the position of `[data-docs-opening]`. */
export function floatingHeader(header: HTMLElement) {
	let state: HeaderState = 'top';
	const apply = (next: HeaderState) => {
		state = next;
		header.dataset.state = next;
	};
	apply(state);
	const openingLeft = () => {
		const opening = document.querySelector('[data-docs-opening]') ?? header.parentElement!;
		return window.scrollY > 0 && opening.getBoundingClientRect().bottom <= 0;
	};
	const stop = onFrame(() => {
		const next = nextHeaderState(state, openingLeft(), reducedMotion());
		if (next !== state) apply(next);
	});
	const finished = (event: Event) => {
		if (event.target !== header) return;
		if (state === 'entering') apply('floating');
		// Animation events run before frame callbacks: the reader may already be back past the opening.
		else if (state === 'leaving') apply(openingLeft() ? 'floating' : 'top');
	};
	header.addEventListener('animationend', finished);
	return {
		destroy() {
			stop();
			header.removeEventListener('animationend', finished);
		},
	};
}

/** Reports the section being read: the last heading above a line 20% down the viewport. */
export function spyHeadings(ids: string[], onChange: (id: string | undefined) => void): () => void {
	return onFrame(() => {
		const headings = ids.flatMap((id) => {
			const element = document.getElementById(id);
			return element ? [{ id, top: element.getBoundingClientRect().top }] : [];
		});
		onChange(currentHeading(headings, window.innerHeight * 0.2));
	});
}

const LIST_SCROLL_KEY = 'afterglow:docs-list-scroll';
const FADE_TOP = 40;
const FADE_BOTTOM = 56;

/** Scrolls only the list (never the window) when the current page sits outside its unfaded area. */
export function revealCurrentPage(list: HTMLElement): void {
	const current = list.querySelector('[aria-current="page"]');
	if (!current) return;
	const box = list.getBoundingClientRect();
	const item = current.getBoundingClientRect();
	if (item.top >= box.top + FADE_TOP && item.bottom <= box.bottom - FADE_BOTTOM) return;
	list.scrollTop += item.top - box.top - (box.height - item.height) / 2;
}

/** Svelte action: keeps the list position for the tab and marks the edges that have more rows. */
export function pageList(list: HTMLElement) {
	const mark = () => {
		list.toggleAttribute('data-more-above', list.scrollTop > 1);
		list.toggleAttribute('data-more-below', list.scrollTop + list.clientHeight < list.scrollHeight - 1);
	};
	const save = () => {
		mark();
		try {
			sessionStorage.setItem(LIST_SCROLL_KEY, String(list.scrollTop));
		} catch {
			/* storage blocked */
		}
	};
	try {
		list.scrollTop = Number(sessionStorage.getItem(LIST_SCROLL_KEY)) || 0;
	} catch {
		/* storage blocked */
	}
	revealCurrentPage(list);
	mark();
	list.addEventListener('scroll', save, { passive: true });
	window.addEventListener('resize', mark);
	const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(mark);
	observer?.observe(list);
	if (list.firstElementChild) observer?.observe(list.firstElementChild);
	return {
		destroy() {
			list.removeEventListener('scroll', save);
			window.removeEventListener('resize', mark);
			observer?.disconnect();
		},
	};
}

export function scrollListBy(list: HTMLElement, direction: 1 | -1): void {
	list.scrollBy({ top: direction * list.clientHeight * 0.6, behavior: reducedMotion() ? 'auto' : 'smooth' });
}

/** "/" focuses the documentation search, unless the reader is already typing somewhere. */
export function focusSearchOnSlash(event: KeyboardEvent): void {
	if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
	const target = event.target as HTMLElement | null;
	if (target?.closest?.('input, textarea, select, [contenteditable="true"], dialog')) return;
	const search = document.getElementById('docs-search');
	if (!search) return;
	event.preventDefault();
	search.focus();
}
