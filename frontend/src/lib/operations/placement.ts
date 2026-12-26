export interface Box { left: number; right: number; top: number; bottom: number }
export const DOCK_WIDTH = 384;
export const DOCK_GAP = 16;
/** Below this width the dock uses the full width, so it has no place beside anything. */
export const NARROW = 768;

/**
 * Where the dock may stand while dialogs or side panels are open: in the corner, beside a panel, or nowhere.
 * It never covers one of them, because their buttons are often in the same corner.
 */
export function placeDock(width: number, obstacles: readonly Box[], leftEdge: number): { right: number } | null {
	if (!obstacles.length) return { right: DOCK_GAP };
	if (width < NARROW) return null;
	const free = (right: number) => {
		const left = width - right - DOCK_WIDTH;
		return left >= leftEdge && obstacles.every((box) => box.right <= left || box.left >= width - right);
	};
	const candidates = [DOCK_GAP, ...obstacles.map((box) => width - box.left + DOCK_GAP)].sort((a, b) => a - b);
	const right = candidates.find(free);
	return right === undefined ? null : { right };
}

/** The visible part of every open dialog, without the backdrop that covers the whole window. */
export function openDialogs(document: Document): Element[] {
	return [...document.querySelectorAll('[role="dialog"], [role="alertdialog"]')].flatMap((dialog) => {
		const parts = [...dialog.children].filter((child) => child.tagName !== 'BUTTON');
		return getComputedStyle(dialog).position === 'fixed' && parts.length ? parts : [dialog];
	});
}
