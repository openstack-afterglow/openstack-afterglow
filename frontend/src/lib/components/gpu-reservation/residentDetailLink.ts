export function residentDetailHref(id: string): string {
	return `/dashboard/compute/gpu-reservations/resident/${encodeURIComponent(id)}`;
}

export function residentSettingsHref(id: string): string {
	return `${residentDetailHref(id)}/settings`;
}

export function interceptResidentDetail(event: MouseEvent, id: string, open?: (id: string) => void) {
	if (!open || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
	event.preventDefault();
	// Some browsers do not focus clicked links. SlidePanel captures the focused opener.
	if (event.currentTarget instanceof HTMLElement) event.currentTarget.focus({ preventScroll: true });
	open(id);
}
