import { afterEach, describe, expect, it } from 'vitest';
import { liftDock, openDialogs, placeDock } from '../placement';

const box = (left: number, right: number) => ({ left, right, top: 0, bottom: 900 });

describe('place of the cards', () => {
	it('is the corner while nothing is open', () => expect(placeDock(1280, [], 240)).toEqual({ right: 16 }));
	it('stays in the corner beside a dialog in the middle of a wide screen', () => expect(placeDock(1920, [box(640, 1280)], 240)).toEqual({ right: 16 }));
	it('moves beside a panel at the right edge', () => expect(placeDock(1920, [box(896, 1920)], 240)).toEqual({ right: 1040 }));
	it('is nowhere when there is no room', () => {
		expect(placeDock(1280, [box(320, 1280)], 240)).toBeNull();
		expect(placeDock(1280, [box(320, 960)], 240)).toBeNull();
		expect(placeDock(1920, [box(896, 1920), box(600, 1300)], 240)).toBeNull();
		expect(placeDock(390, [box(0, 390)], 0)).toBeNull();
	});
});

describe('height of the cards', () => {
	const bar = (left: number, right: number, top: number, bottom: number) => ({ left, right, top, bottom });
	it('is the edge while no bar is there', () => {
		expect(liftDock(1280, 720, 16, [])).toBe(16);
		expect(liftDock(390, 844, 8, [])).toBe(8);
	});
	it('is over a bar in the same column', () => {
		expect(liftDock(1280, 720, 16, [bar(260, 1020, 640, 700)])).toBe(96);
		expect(liftDock(390, 844, 8, [bar(16, 374, 700, 824)])).toBe(152);
	});
	it('is over the highest one of several bars', () => expect(liftDock(1280, 720, 16, [bar(260, 1020, 640, 700), bar(300, 980, 600, 704)])).toBe(136));
	it('stays at the edge beside a bar, and when the bar is hidden or elsewhere', () => {
		expect(liftDock(1920, 1080, 16, [bar(580, 1340, 1000, 1060)])).toBe(16);
		expect(liftDock(1280, 720, 16, [bar(0, 0, 0, 0)])).toBe(16);
		expect(liftDock(1280, 720, 16, [bar(260, 1020, 900, 960)])).toBe(16);
		expect(liftDock(1280, 720, 16, [bar(260, 1020, 80, 140)])).toBe(16);
	});
	it('follows the place beside a panel', () => expect(liftDock(1920, 1080, 1040, [bar(580, 1340, 1000, 1060)])).toBe(96));
	it('is nowhere when a tall bar leaves no room', () => expect(liftDock(390, 400, 8, [bar(0, 390, 120, 400)])).toBeNull());
});

describe('open dialogs', () => {
	afterEach(() => { document.body.innerHTML = ''; });
	it('measures the panel and not the backdrop of the whole window', () => {
		document.body.innerHTML = '<div role="dialog" style="position:fixed"><button></button><aside id="panel"></aside></div><div role="alertdialog" id="plain"></div>';
		expect(openDialogs(document).map((element) => element.id)).toEqual(['panel', 'plain']);
	});
});
