/**
 * Names for what a real run creates. A create form marks its name field with `data-tour-name`; during a real run an
 * empty field is filled once with a `tutorial-` name, so that the resource is recognizable later. The person may
 * change it. A marked field with a preset text names that text as the attribute value and it is replaced too.
 */
import type { ResourceKind } from './resources';

export const NAME_PREFIX = 'tutorial-';
/** Kinds whose create form has no name to give. */
const UNNAMED: ReadonlySet<ResourceKind> = new Set(['floatingIp']);
const MARK = 'data-tour-name';

export const hasNameField = (kind: ResourceKind): boolean => !UNNAMED.has(kind);

export function suggestName(): string {
	const bytes = crypto.getRandomValues(new Uint8Array(4));
	return NAME_PREFIX + Array.from(bytes, (byte) => (byte % 36).toString(36)).join('');
}

/** Fills the marked fields that are on the page now or appear later. Returns how to stop. */
export function fillNameFields(name: string): () => void {
	if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return () => {};
	const seen = new WeakSet<HTMLInputElement>();
	const fill = () => {
		for (const input of document.querySelectorAll<HTMLInputElement>(`input[${MARK}]`)) {
			if (seen.has(input) || input.disabled) continue;
			seen.add(input);
			if (input.value && input.value !== input.getAttribute(MARK)) continue;
			input.value = name;
			input.dispatchEvent(new Event('input', { bubbles: true }));
		}
	};
	const observer = new MutationObserver(fill);
	observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
	fill();
	return () => observer.disconnect();
}
