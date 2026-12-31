// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { isPageNarrow, planInsetPanel } from '../insetPanel';

const open = (fold: boolean) => !fold;
describe('inset pane plan (page never below 560px)', () => {
	it('keeps the sidebar while the pane has room, then folds it, then covers', () => {
		expect(planInsetPanel({ viewport: 1440, preferred: null, sidebar: 'open', expanded: open })).toEqual({ inset: true, width: 624, fold: false });
		expect(planInsetPanel({ viewport: 1280, preferred: null, sidebar: 'open', expanded: open })).toEqual({ inset: true, width: 636, fold: true });
		expect(planInsetPanel({ viewport: 1024, preferred: null, sidebar: 'open', expanded: open })).toEqual({ inset: true, width: 380, fold: true });
		expect(planInsetPanel({ viewport: 1023, preferred: null, sidebar: 'open', expanded: open })).toEqual({ inset: false, width: 0, fold: false });
	});
	it('folds for a pane dragged wider than the room beside the sidebar', () => {
		expect(planInsetPanel({ viewport: 1440, preferred: 700, sidebar: 'open', expanded: open })).toEqual({ inset: true, width: 796, fold: true });
	});
	it('covers instead of squeezing when the person unfolds beside a narrow page', () => {
		expect(planInsetPanel({ viewport: 1024, preferred: null, sidebar: 'open', expanded: () => true })).toEqual({ inset: false, width: 208, fold: true });
	});
});

describe('list columns beside an inset pane', () => {
	it('drops secondary columns only while an open pane leaves less than a full table', () => {
		expect(isPageNarrow({ viewport: 1440, column: 240, reserved: 640 })).toBe(true);
		expect(isPageNarrow({ viewport: 1920, column: 240, reserved: 1120 })).toBe(true);
		expect(isPageNarrow({ viewport: 2560, column: 240, reserved: 784 })).toBe(false);
		expect(isPageNarrow({ viewport: 1024, column: 68, reserved: 0 })).toBe(false);
	});
});
