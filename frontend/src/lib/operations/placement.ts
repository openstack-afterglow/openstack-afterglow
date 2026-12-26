export interface Box { left: number; right: number; top: number; bottom: number }
export const DOCK_WIDTH = 384;
export const DOCK_GAP = 16;
/** Below this width the dock uses the full width, so it has no place beside anything. */
export const NARROW = 768;
/** The gap on a narrow screen. */
export const NARROW_GAP = 8;
/** Less height than this over a bar is no place to read a card. */
const LEAST_HEIGHT = 160;

/**
 * Where the dock may stand while dialogs or side panels are open: in the corner, beside a panel, or nowhere.
 * It never covers one of them, because their buttons are often in the same corner.
 */
export function placeDock(width: number, obstacles: readonly Box[], leftEdge: number): { right: number } | null {
	if (!obstacles.length) return { right: width < NARROW ? NARROW_GAP : DOCK_GAP };
	if (width < NARROW) return null;
	const free = (right: number) => {
		const left = width - right - DOCK_WIDTH;
		return left >= leftEdge && obstacles.every((box) => box.right <= left || box.left >= width - right);
	};
	const candidates = [DOCK_GAP, ...obstacles.map((box) => width - box.left + DOCK_GAP)].sort((a, b) => a - b);
	const right = candidates.find(free);
	return right === undefined ? null : { right };
}

/**
 * How far the dock stands from the bottom edge: over every bar with buttons that is there and in its column,
 * such as the actions for selected rows or the message field of a chat. Null when nothing readable is left over it.
 */
export function liftDock(width: number, height: number, right: number, bars: readonly Box[]): number | null {
	const gap = width < NARROW ? NARROW_GAP : DOCK_GAP;
	const [from, to] = width < NARROW ? [0, width] : [width - right - DOCK_WIDTH, width - right];
	const tops = bars.filter((box) => box.right > box.left && box.bottom > box.top && box.left < to && box.right > from && box.top < height && box.bottom > height / 2).map((box) => box.top);
	const bottom = tops.length ? Math.max(gap, height - Math.min(...tops) + gap) : gap;
	return height - bottom < LEAST_HEIGHT ? null : bottom;
}

/** The visible part of every open dialog, without the backdrop that covers the whole window. */
export function openDialogs(document: Document): Element[] {
	return [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].flatMap((dialog) => {
		const parts = [...dialog.children].filter((child) => child.tagName !== 'BUTTON');
		return getComputedStyle(dialog).position === 'fixed' && parts.length ? parts : [dialog];
	});
}
