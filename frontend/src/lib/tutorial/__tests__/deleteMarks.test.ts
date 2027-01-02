import { describe, expect, it } from 'vitest';
import { isConfirmStep, stepEffect, TOUR_POLICY } from '../policy';
import { getTour, TOUR_IDS } from '../tours';

const sources = Object.values(import.meta.glob<string>(['/src/routes/**/*.svelte', '/src/lib/**/*.svelte'], { query: '?raw', import: 'default', eager: true }));

/** Stop and delete targets of tours that run on real resources; the shared confirmation dialog is not a row. */
const marks = TOUR_IDS.flatMap((id) => {
	const { real, kind } = TOUR_POLICY[id];
	const { steps } = getTour(id)!;
	if (!real) return [];
	return steps.flatMap((step, index) => ['stop', 'delete'].includes(stepEffect(steps, index) ?? '') && !isConfirmStep(steps, index)
		? [{ id, kind, mark: /"([^"]+)"/.exec(step.advanceElement ?? step.element)![1] }] : []);
});

describe('stop and delete marks of real tours', () => {
	it.each(marks)('$mark sits only on a row that the record of the run names', ({ kind, mark }) => {
		expect(sources.some((source) => source.includes(`tourTargetId('${kind}'`))).toBe(true);
		// The two administrator lists build their marks from a prefix.
		const owners = sources.filter((source) => source.includes(`'${mark}'`) || (mark.startsWith('admin-user-') && source.includes('? `${anchor}-delete`')));
		expect(owners.length).toBeGreaterThan(0);
		// Always a condition on the row: a fixed attribute would mark every row.
		for (const source of sources) expect(source).not.toMatch(new RegExp(`(?:data-tour|dataTour)="${mark}"`));
	});

	it('covers every real tour that deletes something', () => {
		expect(new Set(marks.map(({ id }) => id)).size).toBeGreaterThanOrEqual(17);
	});

	it('never takes what a page remembers without asking the record', () => {
		const pages = sources.filter((source) => source.includes('tourTargetId('));
		expect(pages.length).toBeGreaterThanOrEqual(20);
		for (const source of pages) expect(source).not.toMatch(/(?:=== |highlight(?:Id|Name)=\{)(?:lastCreated\w*|lastIssuedId)\b/);
	});
});
