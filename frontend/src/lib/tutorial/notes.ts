import { t } from '$lib/i18n/ns/tutorial';
import type { ResourceKind } from './resources';

export const NOTE_REASONS = ['waiting', 'loading', 'error', 'permission', 'absent', 'noResource', 'createFailed', 'left', 'notShown', 'skippedEnd'] as const;
export type NoteReason = (typeof NOTE_REASONS)[number];

export const kindLabel = (kind: ResourceKind): string => t(`kinds.${kind}`);

/** What the screen itself says about a step whose element is not there. */
export function diagnoseScreen({ canWrite, needsWrite }: { canWrite: boolean; needsWrite: boolean }): { reason: NoteReason; detail: string } {
	const main = document.querySelector('#main-content') ?? document.body;
	const visible = (node: Element) => node.getClientRects().length > 0 && !node.closest('[data-tour-ui]');
	const alert = [...main.querySelectorAll('[role="alert"]')].find((node) => visible(node) && node.textContent?.trim());
	if (alert) return { reason: 'error', detail: alert.textContent!.replace(/\s+/g, ' ').trim().slice(0, 200) };
	if ([...main.querySelectorAll('.loading-state, [aria-busy="true"]')].some(visible)) return { reason: 'loading', detail: '' };
	if (needsWrite && !canWrite) return { reason: 'permission', detail: '' };
	return { reason: 'absent', detail: '' };
}

/** The control of a click step when the person cannot press it now. */
export function blockedControl(target: Element | null): HTMLElement | null {
	if (!target) return null;
	const buttons = target.matches('button, a, input') ? [target] : [...target.querySelectorAll('button')];
	const control = buttons.length === 1 ? buttons[0] : null;
	return control instanceof HTMLElement && (control.matches(':disabled') || control.getAttribute('aria-disabled') === 'true') ? control : null;
}
