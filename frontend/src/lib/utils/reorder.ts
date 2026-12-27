/**
 * Shared drag-to-reorder (DESIGN.md "Motion"). Items move with `translate`, never layout.
 *
 * `use:reorderable={{ onReorder }}` on a list whose direct children carry `data-reorder-item` and
 * `data-reorder-name`; each may hold a `ReorderHandle` for touch and keyboard. The action only
 * reports `(from, to)`; the owner updates its keyed list synchronously so items can settle.
 */
import { tick } from 'svelte';
import { t } from '$lib/i18n/ns/common';
import { prefersReducedMotion } from './motion';

export const RIPPLE_FALLOFF = 0.7;
export const RIPPLE_STEP_MS = 24;
export const RIPPLE_AMPLITUDE = { icon: 10, card: 8 } as const;
const SETTLE = '250ms cubic-bezier(0.34, 1.3, 0.5, 1)';
const POP = '180ms cubic-bezier(0.34, 1.7, 0.64, 1)';
const LINE = `translate ${SETTLE}, scale 180ms ease-out, opacity 120ms linear`;
/** Time constant of the hand-like pointer follow. */
const FOLLOW_MS = 32;
const THRESHOLD_PX = 4;
const OUTSIDE_PX = 32;

export function moveItem<T>(list: readonly T[], from: number, to: number): T[] {
	const next = [...list];
	if (from < 0 || from >= next.length) return next;
	const [item] = next.splice(from, 1);
	next.splice(Math.max(0, Math.min(to, next.length)), 0, item);
	return next;
}

/** Items between this one and the line; 0 touches it. `index` counts the list without the picked item. */
export function rippleDistance(index: number, slot: number): number {
	return index < slot ? slot - 1 - index : index - slot;
}

/** Lean away from the line: A × 0.7ⁿ, negative before it and positive after it. */
export function rippleOffset(index: number, slot: number, amplitude: number): number {
	const size = amplitude * RIPPLE_FALLOFF ** rippleDistance(index, slot);
	return index < slot ? -size : size;
}

/** 24 ms × n, capped so a long list still settles at once. */
export function rippleDelay(index: number, slot: number): number {
	return RIPPLE_STEP_MS * Math.min(rippleDistance(index, slot), 8);
}

export interface Span {
	start: number;
	size: number;
}

export function insertionSlot(pointer: number, others: readonly Span[]): number {
	return others.filter((span) => span.start + span.size / 2 < pointer).length;
}

export function gapPosition(others: readonly Span[], slot: number, spacing: number): number {
	const before = others[slot - 1];
	const after = others[slot];
	if (before && after) return (before.start + before.size + after.start) / 2;
	if (after) return after.start - spacing / 2;
	return before ? before.start + before.size + spacing / 2 : 0;
}

export interface ReorderParams {
	onReorder: (from: number, to: number) => void;
	axis?: 'x' | 'y';
	/** Ripple amplitude: 10 px for icons, 8 px for cards. */
	amplitude?: number;
	disabled?: boolean;
}

interface Drag {
	items: HTMLElement[];
	source: HTMLElement;
	from: number;
	/** Insertion slot, or null while outside the list. */
	slot: number | null;
	keyboard: boolean;
	reduced: boolean;
	/** Item boxes relative to the list, measured before anything moved. */
	rects: { x: number; y: number; width: number; height: number }[];
	spacing: number;
	grabX: number;
	grabY: number;
	pointerX: number;
	pointerY: number;
}

export function reorderable(node: HTMLElement, initial: ReorderParams) {
	let params = initial;
	let drag: Drag | null = null;
	let press: { item: HTMLElement; x: number; y: number; id: number } | null = null;
	let layer: HTMLDivElement | null = null;
	let ghost: HTMLDivElement | null = null;
	let lift: HTMLDivElement | null = null;
	let line: HTMLDivElement | null = null;
	let live: HTMLSpanElement | null = null;
	let frame = 0;
	let observer: MutationObserver | null = null;
	const follow = { x: 0, y: 0, tx: 0, ty: 0, at: 0 };

	const axis = () => params.axis ?? 'y';
	const items = () => [...node.querySelectorAll<HTMLElement>(':scope > [data-reorder-item]')];
	const nameOf = (item: HTMLElement) => item.dataset.reorderName ?? '';
	const enable = () => node.toggleAttribute('data-reorder-enabled', !params.disabled);
	const host = () => node.closest<HTMLElement>('dialog, [role="dialog"]') ?? document.body;

	function announce(message: string) {
		if (!live?.isConnected) {
			live = document.createElement('span');
			live.className = 'sr-only';
			live.setAttribute('role', 'status');
			live.dataset.reorderStatus = '';
			host().append(live);
		}
		live.textContent = message;
	}

	const spans = (d: Drag, closed: boolean): Span[] => {
		const main = axis() === 'x' ? 'x' : 'y';
		const length = axis() === 'x' ? 'width' : 'height';
		const shift = d.rects[d.from][length] + d.spacing;
		return d.rects
			.map((rect, i) => ({ start: rect[main] - (closed && i > d.from ? shift : 0), size: rect[length] }))
			.filter((_, i) => i !== d.from);
	};

	function begin(source: HTMLElement, keyboard: boolean, x: number, y: number): boolean {
		const list = items();
		const from = list.indexOf(source);
		if (params.disabled || list.length < 2 || from < 0) return false;
		const base = node.getBoundingClientRect();
		const rects = list.map((item) => {
			const rect = item.getBoundingClientRect();
			return { x: rect.left - base.left, y: rect.top - base.top, width: rect.width, height: rect.height };
		});
		const [a, b] = from < list.length - 1 ? [from, from + 1] : [from - 1, from];
		const spacing = Math.max(
			0,
			axis() === 'x' ? rects[b].x - rects[a].x - rects[a].width : rects[b].y - rects[a].y - rects[a].height,
		);
		const rect = source.getBoundingClientRect();
		drag = {
			items: list, source, from, slot: from, keyboard, reduced: prefersReducedMotion(), rects, spacing,
			grabX: x - rect.left, grabY: y - rect.top, pointerX: x, pointerY: y,
		};

		layer = document.createElement('div');
		layer.className = 'reorder-layer';
		layer.setAttribute('aria-hidden', 'true');
		line = document.createElement('div');
		line.className = 'reorder-line';
		line.dataset.axis = axis();
		layer.append(line);
		host().append(layer);

		if (!drag.reduced) {
			const style = getComputedStyle(source);
			const copy = source.cloneNode(true) as HTMLElement;
			for (const element of [copy, ...copy.querySelectorAll<HTMLElement>('*')]) {
				for (const attribute of [...element.attributes]) {
					if (/^(id|name|for|data-testid|data-reorder-item|data-.*-id)$/.test(attribute.name)) element.removeAttribute(attribute.name);
				}
			}
			copy.style.margin = '0';
			ghost = document.createElement('div');
			ghost.className = 'reorder-ghost';
			ghost.inert = true;
			ghost.style.cssText = `width:${rect.width}px;height:${rect.height}px;font:${style.font};color:${style.color}`;
			lift = document.createElement('div');
			lift.className = 'reorder-lift';
			lift.style.transition = `translate ${POP}, scale ${POP}`;
			lift.append(copy);
			ghost.append(lift);
			layer.append(ghost);
			follow.x = follow.tx = rect.left;
			follow.y = follow.ty = rect.top;
			follow.at = performance.now();
			place();
			void ghost.offsetWidth;
			if (axis() === 'x') {
				lift.style.translate = `0px ${-(rect.height + 8)}px`;
				lift.style.scale = '1.05';
			} else {
				lift.style.translate = `${Math.min(96, Math.max(32, rect.width * 0.2))}px 0px`;
				lift.style.scale = '0.9';
			}
			// Not `visibility`: hiding the item would blur its focused handle.
			source.style.opacity = '0';
		} else {
			source.dataset.reorderPicked = '';
		}

		document.documentElement.classList.add('reorder-grabbing');
		window.addEventListener('keydown', onEscape, true);
		observer = new MutationObserver(() => finish(false, true));
		observer.observe(node, { childList: true });
		render();
		if (!keyboard) frame = requestAnimationFrame(loop);
		return true;
	}

	/** Puts the follower at its current position, whatever the containing block of the layer is. */
	function place() {
		if (!ghost || !layer) return;
		const origin = layer.getBoundingClientRect();
		ghost.style.translate = `${follow.x - origin.left}px ${follow.y - origin.top}px`;
	}

	function scrollParent(): HTMLElement | null {
		for (let el = node.parentElement; el; el = el.parentElement) {
			if (el.scrollHeight > el.clientHeight && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) return el;
		}
		return document.scrollingElement as HTMLElement | null;
	}

	function loop(now: number) {
		const d = drag;
		if (!d) return;
		const scroller = scrollParent();
		if (scroller) {
			const box = scroller === document.scrollingElement
				? { top: 0, bottom: window.innerHeight }
				: scroller.getBoundingClientRect();
			const step = d.pointerY < box.top + 40 ? -8 : d.pointerY > box.bottom - 40 ? 8 : 0;
			if (step) {
				const before = scroller.scrollTop;
				scroller.scrollTop += step;
				if (scroller.scrollTop !== before) target();
			}
		}
		const ease = 1 - Math.exp(-Math.max(0, now - follow.at) / FOLLOW_MS);
		follow.at = now;
		follow.x += (follow.tx - follow.x) * ease;
		follow.y += (follow.ty - follow.y) * ease;
		place();
		frame = requestAnimationFrame(loop);
	}

	/** Which gap the pointer asks for. */
	function target() {
		const d = drag;
		if (!d) return;
		const base = node.getBoundingClientRect();
		const x = d.pointerX - base.left;
		const y = d.pointerY - base.top;
		const outside = x < -OUTSIDE_PX || y < -OUTSIDE_PX || x > base.width + OUTSIDE_PX || y > base.height + OUTSIDE_PX;
		const slot = outside ? null : insertionSlot(axis() === 'x' ? x : y, spans(d, !d.reduced));
		if (slot === d.slot) return;
		d.slot = slot;
		render();
	}

	function render() {
		const d = drag;
		if (!d || !line || !layer) return;
		const horizontal = axis() === 'x';
		const own = d.slot === null || d.slot === d.from;
		const closed = spans(d, !d.reduced);
		if (!d.reduced) {
			const shift = (horizontal ? d.rects[d.from].width : d.rects[d.from].height) + d.spacing;
			d.items.filter((item) => item !== d.source).forEach((item, i) => {
				const original = i < d.from ? i : i + 1;
				let offset = original > d.from ? -shift : 0;
				if (!own) offset += rippleOffset(i, d.slot!, params.amplitude ?? RIPPLE_AMPLITUDE.card);
				item.style.transition = `translate ${SETTLE} ${own ? 0 : rippleDelay(i, d.slot!)}ms`;
				item.style.translate = horizontal ? `${offset}px 0px` : `0px ${offset}px`;
			});
		}
		if (own) {
			line.classList.remove('is-visible');
			return;
		}
		const base = node.getBoundingClientRect();
		const origin = layer.getBoundingClientRect();
		const rect = d.rects[d.from];
		const gap = gapPosition(closed, d.slot!, d.spacing);
		const left = base.left - origin.left + (horizontal ? gap : rect.x);
		const top = base.top - origin.top + (horizontal ? rect.y : gap);
		const appearing = !line.classList.contains('is-visible');
		if (appearing) line.style.transition = 'none';
		line.style.width = horizontal ? '1px' : `${rect.width}px`;
		line.style.height = horizontal ? `${rect.height}px` : '1px';
		line.style.translate = `${left}px ${top}px`;
		if (appearing) {
			void line.offsetWidth;
			line.style.transition = d.reduced ? 'none' : LINE;
			line.classList.add('is-visible');
		}
	}

	/** Ends the drag: the item takes the gap and everything springs; `commit: false` springs back. */
	function finish(commit: boolean, instant = false) {
		const d = drag;
		if (!d) return;
		drag = null;
		cancelAnimationFrame(frame);
		observer?.disconnect();
		window.removeEventListener('keydown', onEscape, true);
		document.documentElement.classList.remove('reorder-grabbing');
		const to = commit ? d.slot : null;
		const changed = to !== null && to !== d.from;
		const still = d.reduced || instant;
		const first = still ? [] : d.items.map((item) => (item === d.source && lift ? lift : item).getBoundingClientRect());
		layer?.remove();
		layer = ghost = lift = line = null;
		delete d.source.dataset.reorderPicked;
		for (const item of d.items) {
			item.style.transition = 'none';
			item.style.translate = '';
			item.style.opacity = '';
		}
		const name = nameOf(d.source);
		if (changed) {
			params.onReorder(d.from, to);
			announce(t('reorder.dropped', { name, position: to + 1 }));
		} else announce(t('reorder.cancelled', { name }));
		void tick().then(() => {
			if (d.keyboard && !instant) d.source.querySelector<HTMLElement>('[data-reorder-handle]')?.focus();
			if (still) {
				for (const item of d.items) item.style.transition = '';
				return;
			}
			d.items.forEach((item, i) => {
				const last = item.getBoundingClientRect();
				item.style.translate = `${first[i].left - last.left}px ${first[i].top - last.top}px`;
			});
			void node.offsetWidth;
			for (const item of d.items) {
				item.style.transition = `translate ${SETTLE}`;
				item.style.translate = '';
			}
			setTimeout(() => {
				if (!drag) for (const item of d.items) item.style.transition = '';
			}, 300);
		});
	}

	function onEscape(event: KeyboardEvent) {
		if (event.key !== 'Escape' || !drag) return;
		// Cancelling a drag must not also close the dialog around the list.
		event.preventDefault();
		event.stopImmediatePropagation();
		release();
		finish(false);
	}

	function ownItem(target: EventTarget | null): HTMLElement | null {
		if (!(target instanceof Element)) return null;
		const item = target.closest<HTMLElement>('[data-reorder-item]');
		return item?.parentElement === node ? item : null;
	}

	function onPointerDown(event: PointerEvent) {
		if (drag || params.disabled || event.button !== 0) return;
		const item = ownItem(event.target);
		const element = event.target as Element;
		if (!item) return;
		const onHandle = Boolean(element.closest('[data-reorder-handle]'));
		// Touch scrolls the list; it drags from the handle.
		if (event.pointerType === 'touch' && !onHandle) return;
		if (!onHandle && !element.closest('[data-reorder-surface]') && element.closest('button, a, input, select, textarea, summary, label, [contenteditable="true"]')) return;
		press = { item, x: event.clientX, y: event.clientY, id: event.pointerId };
		window.addEventListener('pointermove', onPointerMove);
		window.addEventListener('pointerup', onPointerUp);
		window.addEventListener('pointercancel', onPointerCancel);
	}

	function release() {
		press = null;
		window.removeEventListener('pointermove', onPointerMove);
		window.removeEventListener('pointerup', onPointerUp);
		window.removeEventListener('pointercancel', onPointerCancel);
	}

	function onPointerMove(event: PointerEvent) {
		if (!press || event.pointerId !== press.id) return;
		if (!drag) {
			if (Math.hypot(event.clientX - press.x, event.clientY - press.y) < THRESHOLD_PX) return;
			if (!begin(press.item, false, press.x, press.y)) return release();
			window.getSelection()?.removeAllRanges();
		}
		const d = drag!;
		event.preventDefault();
		d.pointerX = event.clientX;
		d.pointerY = event.clientY;
		follow.tx = event.clientX - d.grabX;
		follow.ty = event.clientY - d.grabY;
		target();
	}

	function onPointerUp(event: PointerEvent) {
		if (!press || event.pointerId !== press.id) return;
		release();
		if (!drag) return;
		// The click that follows a drag must not activate anything inside the item.
		const swallow = (click: Event) => {
			click.preventDefault();
			click.stopPropagation();
		};
		window.addEventListener('click', swallow, true);
		setTimeout(() => window.removeEventListener('click', swallow, true), 0);
		finish(true);
	}

	function onPointerCancel() {
		release();
		finish(false);
	}

	function onKeyDown(event: KeyboardEvent) {
		if (!(event.target instanceof Element) || !event.target.closest('[data-reorder-handle]')) return;
		const item = ownItem(event.target);
		if (!item) return;
		const toggle = event.key === ' ' || event.key === 'Enter';
		if (!drag) {
			if (!toggle) return;
			event.preventDefault();
			const rect = item.getBoundingClientRect();
			if (event.repeat || !begin(item, true, rect.left, rect.top)) return;
			announce(t('reorder.picked', { name: nameOf(item), position: drag!.from + 1, total: drag!.items.length }));
			return;
		}
		if (!drag.keyboard) return;
		const last = drag.items.length - 1;
		const current = drag.slot ?? drag.from;
		const back = axis() === 'x' ? 'ArrowLeft' : 'ArrowUp';
		const forward = axis() === 'x' ? 'ArrowRight' : 'ArrowDown';
		if (event.key === 'Tab') return finish(false);
		if (toggle) {
			event.preventDefault();
			if (!event.repeat) finish(true);
			return;
		}
		const next = event.key === back ? current - 1 : event.key === forward ? current + 1
			: event.key === 'Home' ? 0 : event.key === 'End' ? last : null;
		if (next === null) return;
		event.preventDefault();
		drag.slot = Math.max(0, Math.min(last, next));
		render();
		if (ghost) {
			const base = node.getBoundingClientRect();
			const rect = drag.rects[drag.from];
			const gap = drag.slot === drag.from
				? (axis() === 'x' ? rect.x : rect.y)
				: gapPosition(spans(drag, true), drag.slot, drag.spacing) - (axis() === 'x' ? rect.width : rect.height) / 2;
			follow.x = base.left + (axis() === 'x' ? gap : rect.x);
			follow.y = base.top + (axis() === 'x' ? rect.y : gap);
			ghost.style.transition = `translate ${SETTLE}`;
			place();
		}
		announce(t('reorder.moved', { name: nameOf(item), position: drag.slot + 1, total: drag.items.length }));
	}

	function onFocusOut(event: FocusEvent) {
		if (drag?.keyboard && !(event.relatedTarget instanceof Node && drag.source.contains(event.relatedTarget))) finish(false, true);
	}

	// Handles act on keydown; their synthetic click does nothing.
	const onDragStart = (event: Event) => {
		if (ownItem(event.target)) event.preventDefault();
	};

	node.addEventListener('pointerdown', onPointerDown);
	node.addEventListener('keydown', onKeyDown);
	node.addEventListener('focusout', onFocusOut);
	node.addEventListener('dragstart', onDragStart);
	enable();

	return {
		update(next: ReorderParams) {
			params = next;
			enable();
			if (params.disabled && drag) {
				release();
				finish(false, true);
			}
		},
		destroy() {
			release();
			finish(false, true);
			live?.remove();
			node.removeEventListener('pointerdown', onPointerDown);
			node.removeEventListener('keydown', onKeyDown);
			node.removeEventListener('focusout', onFocusOut);
			node.removeEventListener('dragstart', onDragStart);
		},
	};
}
