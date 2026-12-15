import { describe, expect, it } from 'vitest';
import { httpErrorHomeHref, httpErrorPresentation } from './httpErrorPresentation';

describe('httpErrorPresentation', () => {
	it.each([
		[400, 'badRequest', 'home'],
		[401, 'unauthorized', 'login'],
		[403, 'forbidden', 'home'],
		[404, 'notFound', 'home'],
		[410, 'notFound', 'home'],
		[408, 'timeout', 'retry'],
		[429, 'tooManyRequests', 'retry'],
		[500, 'server', 'retry'],
		[502, 'badGateway', 'retry'],
		[503, 'unavailable', 'retry'],
		[504, 'gatewayTimeout', 'retry'],
	])('maps %i to %s with %s recovery', (status, kind, recovery) => {
		expect(httpErrorPresentation(status)).toMatchObject({ kind, recovery });
	});

	it('falls back by status class so an unlisted code never reads as success', () => {
		expect(httpErrorPresentation(418)).toMatchObject({ kind: 'client', recovery: 'home' });
		expect(httpErrorPresentation(507)).toMatchObject({ kind: 'server', recovery: 'retry' });
		expect(httpErrorPresentation(200)).toMatchObject({ kind: 'server', recovery: 'retry' });
	});
});

describe('httpErrorHomeHref', () => {
	it('sends signed-out visitors to the public entry page', () => {
		expect(httpErrorHomeHref('/dashboard/compute', false)).toBe('/');
	});

	it('keeps signed-in visitors in the console they came from', () => {
		expect(httpErrorHomeHref('/admin/users/x', true)).toBe('/admin');
		expect(httpErrorHomeHref('/admin', true)).toBe('/admin');
		expect(httpErrorHomeHref('/administration', true)).toBe('/dashboard');
		expect(httpErrorHomeHref('/dashboard/missing', true)).toBe('/dashboard');
	});
});
