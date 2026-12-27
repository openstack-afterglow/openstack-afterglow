import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { tick } from 'svelte';
import { gapPosition, insertionSlot, moveItem, reorderable, rippleDelay, rippleOffset } from '../reorder';

function mount(onReorder = vi.fn(), count = 4, axis: 'x' | 'y' = 'y') {
	const list = document.createElement('ul');
	list.getBoundingClientRect = () => new DOMRect(0, 0, 200, count * 50);
	for (let i = 0; i < count; i += 1) {
		const item = document.createElement('li');
		item.dataset.reorderItem = '';
		item.dataset.reorderName = `row ${i}`;
		item.innerHTML = '<button data-reorder-handle>grip</button><button class="other">x</button>';
		item.getBoundingClientRect = () => axis === 'y' ? new DOMRect(0, i * 50, 200, 40) : new DOMRect(i * 50, 0, 40, 40);
		list.append(item);
	}
	document.body.append(list);
	const action = reorderable(list, { onReorder, axis });
	const items = [...list.children] as HTMLElement[];
	const handle = (i: number) => items[i].querySelector<HTMLButtonElement>('[data-reorder-handle]')!;
	const key = (i: number, name: string) =>
		handle(i).dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true }));
	return { list, items, action, handle, key, onReorder };
}
const pointer = (target: EventTarget, type: string, x: number, y: number) => {
	const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0 });
	Object.defineProperties(event, { pointerId: { value: 1 }, pointerType: { value: 'mouse' } });
	target.dispatchEvent(event);
};
const line = () => document.querySelector<HTMLElement>('.reorder-line');
const status = () => document.querySelector('[data-reorder-status]')?.textContent ?? '';

beforeEach(() => vi.stubGlobal('matchMedia', () => ({ matches: false })));
afterEach(() => {
	document.body.innerHTML = '';
	document.documentElement.className = '';
	vi.unstubAllGlobals();
});

describe('reorder math', () => {
	it('leans items away from the line by A × 0.7ⁿ with a 24 ms × n delay', () => {
		expect([0, 1, 2, 3].map((i) => Number(rippleOffset(i, 2, 8).toFixed(3)))).toEqual([-5.6, -8, 8, 5.6]);
		expect(rippleOffset(2, 2, 10)).toBe(10);
		expect(rippleOffset(4, 2, 10)).toBeCloseTo(4.9);
		expect([0, 1, 2, 3].map((i) => rippleDelay(i, 2))).toEqual([24, 0, 0, 24]);
		expect(rippleDelay(100, 0)).toBe(192);
	});
	it('finds the slot and the middle of its gap', () => {
		const others = [{ start: 0, size: 40 }, { start: 50, size: 40 }];
		expect([10, 45, 90].map((p) => insertionSlot(p, others))).toEqual([0, 1, 2]);
		expect([0, 1, 2].map((s) => gapPosition(others, s, 10))).toEqual([-5, 45, 95]);
		expect(moveItem(['a', 'b', 'c'], 0, 2)).toEqual(['b', 'c', 'a']);
		expect(moveItem(['a', 'b'], 5, 0)).toEqual(['a', 'b']);
	});
});

describe('keyboard reorder', () => {
	it('picks up, moves, shows one line and drops', async () => {
		const { items, key, onReorder, list } = mount();
		expect(list.hasAttribute('data-reorder-enabled')).toBe(true);
		key(0, ' ');
		expect(line()!.classList.contains('is-visible')).toBe(false); // own slot
		expect(items[0].style.visibility).toBe('hidden');
		expect(items[1].style.translate).toBe('0px -50px'); // old slot closed
		key(0, 'ArrowDown');
		key(0, 'ArrowDown');
		expect(line()!.classList.contains('is-visible')).toBe(true);
		expect(items[2].style.translate).toBe('0px -58px');
		expect(items[3].style.translate).toBe('0px -42px');
		expect(status()).toContain('3');
		key(0, 'Enter');
		await tick();
		expect(onReorder).toHaveBeenCalledWith(0, 2);
		expect(line()).toBeNull();
		expect(items[0].style.visibility).toBe('');
	});

	it('cancels with Escape without letting the dialog see it', async () => {
		const { items, key, handle, onReorder } = mount();
		const outer = vi.fn();
		document.addEventListener('keydown', outer);
		key(1, 'Enter');
		key(1, 'ArrowDown');
		outer.mockClear();
		handle(1).dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
		document.removeEventListener('keydown', outer);
		await tick();
		expect(outer).not.toHaveBeenCalled();
		expect(onReorder).not.toHaveBeenCalled();
		expect(line()).toBeNull();
		expect(items[2].style.translate).toBe('');
	});

	it('uses left and right arrows in a row', () => {
		const { key, onReorder } = mount(vi.fn(), 3, 'x');
		key(2, ' ');
		key(2, 'ArrowLeft');
		expect(line()!.dataset.axis).toBe('x');
		key(2, ' ');
		expect(onReorder).toHaveBeenCalledWith(2, 1);
	});

	it('ignores a disabled list', () => {
		const { key, action, onReorder } = mount();
		action.update({ onReorder, disabled: true });
		key(0, ' ');
		expect(line()).toBeNull();
	});
});

describe('pointer reorder', () => {
	it('drags an item to the gap under the pointer', () => {
		const { items, onReorder } = mount();
		pointer(items[0], 'pointerdown', 10, 20);
		pointer(window, 'pointermove', 10, 120);
		expect(document.documentElement.classList.contains('reorder-grabbing')).toBe(true);
		expect(document.querySelector('.reorder-ghost')).not.toBeNull();
		pointer(window, 'pointerup', 10, 120);
		expect(onReorder).toHaveBeenCalledWith(0, 2);
		expect(document.querySelector('.reorder-ghost')).toBeNull();
		expect(document.documentElement.classList.contains('reorder-grabbing')).toBe(false);
	});

	it('cancels when dropped outside the list', () => {
		const { items, onReorder } = mount();
		pointer(items[0], 'pointerdown', 10, 20);
		pointer(window, 'pointermove', 600, 120);
		expect(line()!.classList.contains('is-visible')).toBe(false);
		pointer(window, 'pointerup', 600, 120);
		expect(onReorder).not.toHaveBeenCalled();
		expect(items[1].style.translate).toBe('');
	});

	it('does not start on a control inside the item, and a plain click stays a click', () => {
		const { items } = mount();
		pointer(items[0].querySelector('.other')!, 'pointerdown', 10, 20);
		pointer(window, 'pointermove', 10, 120);
		expect(line()).toBeNull();
		pointer(items[0], 'pointerdown', 10, 20);
		pointer(window, 'pointermove', 11, 21);
		expect(line()).toBeNull();
		pointer(window, 'pointerup', 11, 21);
	});

	it('keeps only the line when motion is reduced', () => {
		vi.stubGlobal('matchMedia', () => ({ matches: true }));
		const { items, onReorder } = mount();
		pointer(items[0], 'pointerdown', 10, 20);
		pointer(window, 'pointermove', 10, 120);
		expect(document.querySelector('.reorder-ghost')).toBeNull();
		expect(items.map((item) => item.style.translate)).toEqual(['', '', '', '']);
		expect(items[0].style.visibility).toBe('');
		expect(line()!.classList.contains('is-visible')).toBe(true);
		pointer(window, 'pointerup', 10, 120);
		expect(onReorder).toHaveBeenCalledWith(0, 1);
	});
});
