import type { HandleClientError } from '@sveltejs/kit';
import { isReportableStatus, newErrorId } from '$lib/utils/unexpectedError';

// A render or load fault after hydration gets the same reference treatment as a server fault; the
// console line is what a user can copy when they report the reference code shown on the page.
export const handleError: HandleClientError = ({ error, status, message }) => {
	if (!isReportableStatus(status)) return { message };
	const errorId = newErrorId();
	console.error(`Unhandled client error (ref ${errorId})`, error);
	return { message, errorId };
};
