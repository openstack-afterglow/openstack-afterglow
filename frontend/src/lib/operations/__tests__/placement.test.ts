import { afterEach, describe, expect, it } from 'vitest';
import { openDialogs, placeDock } from '../placement';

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

describe('open dialogs', () => {
	afterEach(() => { document.body.innerHTML = ''; });
	it('measures the panel and not the backdrop of the whole window', () => {
		document.body.innerHTML = '<div role="dialog" style="position:fixed"><button></button><aside id="panel"></aside></div><div role="alertdialog" id="plain"></div>';
		expect(openDialogs(document).map((element) => element.id)).toEqual(['panel', 'plain']);
	});
});
