import { writable } from 'svelte/store';

function createSidebarStore(initialOpen = false) {
	const { subscribe, set, update } = writable(initialOpen);
	return {
		subscribe,
		open()  { set(true); },
		close() { set(false); },
		toggle() { update(v => !v); },
	};
}

export const sidebarOpen = createSidebarStore();

/** Read by the inline script in `app.html`, so that the first frame already has the remembered state. */
export const SIDEBAR_EXPANDED_KEY = 'afterglow.sidebar.expanded';

function readExpanded(key: string): boolean | null {
	try {
		const value = localStorage.getItem(key);
		return value === null ? null : value !== '0';
	} catch { return null; }
}
function writeExpanded(key: string, value: boolean): void {
	try { localStorage.setItem(key, value ? '1' : '0'); } catch { /* Folding still works without storage. */ }
}

/**
 * What is shown is the person's remembered choice, except while the window is narrow or a pane needs the room.
 * Then the sidebar folds by itself, a press changes only that temporary state, and the choice returns afterwards.
 */
function createExpandedStore() {
	let choice = readExpanded(SIDEBAR_EXPANDED_KEY) ?? true;
	let owner = '';
	let narrow = false;
	let paneNeedsRoom = false;
	let temporary = false;
	const constrained = () => narrow || paneNeedsRoom;
	const current = () => (constrained() ? temporary : choice);
	const { subscribe, set } = writable(current());

	function choose(value: boolean) {
		if (constrained()) temporary = value;
		else {
			choice = value;
			writeExpanded(SIDEBAR_EXPANDED_KEY, value);
			if (owner) writeExpanded(`${SIDEBAR_EXPANDED_KEY}.${owner}`, value);
		}
		set(current());
	}
	function constrain(apply: () => void) {
		const was = constrained();
		apply();
		if (!was && constrained()) temporary = false;
		set(current());
	}
	return {
		subscribe,
		/** The person's remembered choice, whatever the window or a pane shows right now. */
		chosen: () => choice,
		open: () => choose(true),
		close: () => choose(false),
		toggle: () => choose(!current()),
		setNarrow: (value: boolean) => constrain(() => { narrow = value; }),
		setPaneNeedsRoom: (value: boolean) => constrain(() => { paneNeedsRoom = value; }),
		/** Restores what this person chose; a person without a stored choice keeps the current one. */
		setOwner(value: string) {
			owner = value;
			if (!owner) return;
			const stored = readExpanded(`${SIDEBAR_EXPANDED_KEY}.${owner}`);
			if (stored !== null) {
				choice = stored;
				writeExpanded(SIDEBAR_EXPANDED_KEY, stored);
			}
			set(current());
		},
	};
}

export const sidebarExpanded = createExpandedStore();
