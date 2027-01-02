/** The way without the Clipboard API, for example on plain HTTP. */
function copyBySelection(text: string, boundary: HTMLElement): boolean {
	const focused = document.activeElement;
	const field = document.createElement('textarea');
	field.value = text;
	field.readOnly = true;
	field.tabIndex = -1;
	field.className = 'fixed inset-0 size-px opacity-0 pointer-events-none';
	boundary.append(field);
	try {
		// Not every browser moves the focus with the selection, and only the focused selection is copied.
		field.focus({ preventScroll: true });
		field.select();
		return document.execCommand('copy');
	} catch {
		return false;
	} finally {
		field.remove();
		if (focused instanceof HTMLElement) focused.focus({ preventScroll: true });
	}
}

/** Copies text and reports whether it worked. `near` keeps the temporary selection inside its dialog. */
export async function copyText(text: string, near?: HTMLElement | null): Promise<boolean> {
	try {
		if (window.isSecureContext && navigator.clipboard) {
			await navigator.clipboard.writeText(text);
			return true;
		}
	} catch {
		// Permission can be refused; the selection may still be allowed.
	}
	return copyBySelection(text, near?.closest<HTMLElement>('[role="dialog"]') ?? document.body);
}
