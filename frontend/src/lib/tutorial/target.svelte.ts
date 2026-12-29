import { fromStore } from 'svelte/store';
import type { ResourceKind } from './resources';
import { realRun } from './run';

const run = fromStore(realRun);

/**
 * The id whose row may carry the stop, delete or "created" mark of a guide.
 *
 * On real resources only the record of this run counts: a page also remembers what it created before the guide
 * started, or guesses it from a changed list, and such a row may belong to somebody else. After a reload the record
 * marks the row again. With example data, and without a guide, the page's own memory decides as before.
 */
export function tourTargetId(kind: ResourceKind, pageMark: string | null): string | null {
	const active = run.current;
	return active ? active.resources.findLast((row) => row.kind === kind && !row.deleted)?.id ?? null : pageMark;
}
