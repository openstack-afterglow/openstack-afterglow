/**
 * Right panes are inset (DESIGN.md rule 7): from 1024px they open as a rounded surface inside the content
 * area and push the page. The page never drops below 560px: the sidebar folds in the same movement, and if
 * that is still too narrow the pane covers the page instead of squeezing it.
 */
import { flushSync } from 'svelte';
import { get } from 'svelte/store';
import { sidebarExpanded } from '$lib/stores/sidebar';

export const INSET_VIEWPORT_MIN = 1024;
const PAGE_MIN = 560;
const GAP = 8;
const PANEL_MIN = 360;
/** Below this the pane asks the sidebar to make room before it gets narrower. */
const PANEL_COMFORT = 480;
const SIDEBAR = 240;
const RAIL = 68;

/** Beside a pane, a page narrower than a full list table (64rem and page padding) drops its secondary columns. */
const PAGE_COMFORT = 1072;

export interface InsetPlan { inset: boolean; width: number; fold: boolean }

export function planInsetPanel({ viewport, preferred, sidebar, expanded }: {
	viewport: number;
	/** A width the person dragged the pane to, if any. */
	preferred: number | null;
	/** What the person chose; `none` for surfaces without a sidebar. */
	sidebar: 'open' | 'rail' | 'none';
	/** Whether the sidebar is unfolded right now. */
	expanded: (fold: boolean) => boolean;
}): InsetPlan {
	const fit = (column: number) => viewport - column - PAGE_MIN - 2 * GAP;
	if (viewport < INSET_VIEWPORT_MIN) return { inset: false, width: 0, fold: false };
	const fold = sidebar === 'open' && fit(SIDEBAR) < Math.max(PANEL_MIN, preferred ?? PANEL_COMFORT);
	if (fit(sidebar === 'none' ? 0 : RAIL) < PANEL_MIN) return { inset: false, width: 0, fold: false };
	const width = fit(sidebar === 'none' ? 0 : expanded(fold) ? SIDEBAR : RAIL);
	return { inset: width >= PANEL_MIN, width: Math.max(0, width), fold };
}

const widths = new Map<symbol, number>();
const folds = new Set<symbol>();

/** Whether lists beside a pane should drop `.narrow-secondary` columns instead of scrolling sideways. */
export function isPageNarrow({ viewport, column, reserved }: { viewport: number; column: number; reserved: number }): boolean {
	return reserved > 0 && viewport - column - reserved < PAGE_COMFORT;
}

function sidebarColumn(): number {
	const state = document.documentElement.dataset.consoleSidebar;
	if (!state || state === 'hidden') return 0;
	return get(sidebarExpanded) ? SIDEBAR : RAIL;
}

function publish() {
	const reserved = Math.max(0, ...widths.values());
	const root = document.documentElement;
	if (reserved) root.style.setProperty('--app-inset-panel', `${reserved}px`);
	else root.style.removeProperty('--app-inset-panel');
	root.toggleAttribute('data-page-narrow', isPageNarrow({ viewport: window.innerWidth, column: sidebarColumn(), reserved }));
}

/** One open pane: its share of the page, and whether it needs the sidebar folded. */
export function createInsetPanel() {
	const id = Symbol('inset-panel');
	return {
		plan(viewport: number, preferred: number | null): InsetPlan {
			const state = document.documentElement.dataset.consoleSidebar;
			const next = planInsetPanel({
				viewport,
				preferred,
				sidebar: !state || state === 'hidden' ? 'none' : sidebarExpanded.chosen() ? 'open' : 'rail',
				expanded: (fold) => {
					if (fold) folds.add(id);
					else folds.delete(id);
					sidebarExpanded.setPaneNeedsRoom(folds.size > 0);
					return get(sidebarExpanded);
				},
			});
			// The sidebar or the window may have changed while the pane kept its width.
			publish();
			return next;
		},
		/** Pushes the page by the pane's width and the gap on both sides of it. */
		reserve(panelWidth: number) {
			if (panelWidth > 0) widths.set(id, panelWidth + 2 * GAP);
			else widths.delete(id);
			publish();
		},
		release() {
			widths.delete(id);
			publish();
			if (folds.delete(id)) sidebarExpanded.setPaneNeedsRoom(folds.size > 0);
		},
	};
}

/**
 * An inset pane draws no scrim, so the page stays in view and scrolls. A press on the page still closes the
 * pane, before the pressed control acts: another row then opens a fresh pane and never reuses stale state.
 */
export function closeOnPagePress(frame: HTMLElement, onClose: () => void): () => void {
	const press = (event: MouseEvent) => {
		const target = event.target;
		if (!(target instanceof Element) || frame.contains(target)) return;
		if (!target.closest('#main-content') || target.closest('[role="dialog"], [role="alertdialog"]')) return;
		flushSync(onClose);
	};
	document.addEventListener('click', press, true);
	return () => document.removeEventListener('click', press, true);
}
