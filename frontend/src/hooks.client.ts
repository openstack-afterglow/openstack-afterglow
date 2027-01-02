import type { HandleClientError } from '@sveltejs/kit/hooks';
import { isReportableStatus, newErrorId } from '$lib/utils/unexpectedError';

// A render or load fault after hydration gets the same reference treatment as a server fault; the
// console line is what a user can copy when they report the reference code shown on the page.
export const handleError: HandleClientError = (caught) => {
	// SvelteKit 3 also reports errors thrown with `error(...)`; those keep their own body.
	if (caught.kind === 'app') return;
	const { status, message } = caught.kind === 'framework' ? caught.error : { status: 500, message: 'Internal Error' };
	if (!isReportableStatus(status)) return;
	const errorId = newErrorId();
	console.error(`Unhandled client error (ref ${errorId})`, caught.error);
	return { message, errorId };
};
