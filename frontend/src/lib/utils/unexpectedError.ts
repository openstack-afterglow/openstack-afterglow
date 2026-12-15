/**
 * Short reference that ties an unexpected-error page to its log line. `getRandomValues`
 * (unlike `randomUUID`) also exists on plain-HTTP development origins.
 */
export function newErrorId(): string {
	const bytes = crypto.getRandomValues(new Uint8Array(6));
	return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** Only server faults get a reference and a log line; 4xx here is SvelteKit's own not-found/method errors. */
export function isReportableStatus(status: number): boolean {
	return status >= 500;
}

function describe(error: unknown): { type: string; message: string; stack?: string } {
	if (error instanceof Error) return { type: error.name, message: error.message, stack: error.stack };
	return { type: typeof error, message: String(error) };
}

/** One JSON line for the container log. The path excludes the query string, which can carry tokens. */
export function unexpectedErrorLogLine(input: {
	errorId: string;
	status: number;
	method: string;
	path: string;
	routeId: string | null;
	error: unknown;
}): string {
	const error = describe(input.error);
	return JSON.stringify({
		level: 'error',
		logger: 'afterglow.frontend',
		message: 'Unhandled server error',
		error_id: input.errorId,
		status: input.status,
		method: input.method,
		path: input.path,
		route_id: input.routeId,
		error_type: error.type,
		error_message: error.message,
		stack: error.stack,
	});
}
