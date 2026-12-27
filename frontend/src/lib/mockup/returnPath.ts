import { MOCKUP_QUERY_KEY, MOCKUP_SESSION_KEY, MOCKUP_STORAGE_KEY, isMockupProfileId } from './contracts';

const RETURN_KEY = 'afterglow_mockup_return';

function returnUrl(source: string, origin: string): URL | null {
	if (!source) return null;
	try {
		const url = new URL(source, origin);
		if (url.origin !== origin || url.username || url.password || url.pathname.startsWith('//')) return null;
		if (isMockupProfileId(url.searchParams.get(MOCKUP_QUERY_KEY))) return null;
		// Do not replay single-use flow URLs or an explicit sign-out.
		if (/^\/(?:api|auth|invitations|oauth|registrations|logout)(?:\/|$)|^\/(?:signup|recover)(?:\/|\?)/.test(url.pathname + url.search)) return null;
		url.searchParams.delete(MOCKUP_QUERY_KEY);
		url.searchParams.delete('tour');
		return url;
	} catch {
		return null;
	}
}

export function rememberMockupReturn(from: URL | null, referrer: string, origin: string): void {
	try {
		// A committed same-tab entry wins. A fresh noopener tab has only its same-origin referrer;
		// a reload of that tab keeps the original return URL instead of using the latest referrer.
		const source = from ? returnUrl(from.href, origin) :
			!sessionStorage.getItem(RETURN_KEY) ? returnUrl(referrer, origin) : null;
		if (source) sessionStorage.setItem(RETURN_KEY, source.href);
	} catch { /* private/storage-disabled browsing falls back to landing */ }
}

export function clearMockupReturn(): void {
	try { sessionStorage.removeItem(RETURN_KEY); } catch { /* storage may be disabled */ }
}

export function exitMockup(origin = location.origin): void {
	let destination = new URL('/', origin);
	try {
		destination = returnUrl(sessionStorage.getItem(RETURN_KEY) ?? '', origin) ?? destination;
		sessionStorage.removeItem(MOCKUP_SESSION_KEY);
		sessionStorage.removeItem(MOCKUP_STORAGE_KEY);
		clearMockupReturn();
	} catch { /* storage may be disabled */ }
	// Discard mock UI/tour state and let normal SSR plus tab/peer/cookie session bootstrap run.
	// Never publish the synthetic session into the real store or log out the original tab.
	location.replace(destination.href);
}
