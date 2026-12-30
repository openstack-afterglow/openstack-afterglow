import { api } from '$lib/api/client';
import type { Locale } from '$lib/i18n/locales';

const SAVED_KEY = 'afterglow.locale.saved';

/**
 * Tells the server which language this person reads, for mail it sends without a browser.
 * Best effort and at most once per person and language in this browser: the console itself uses the cookie.
 */
export async function rememberLocale(locale: Locale, owner: { token: string; userId: string; project?: string }): Promise<void> {
	const saved = `${owner.userId}:${locale}`;
	try {
		if (localStorage.getItem(SAVED_KEY) === saved) return;
		await api.put('/api/v1/profile/locale', { locale }, owner.token, owner.project, { replayOnUnauthorized: false });
		localStorage.setItem(SAVED_KEY, saved);
	} catch {
		// The next page load or language change tries again.
	}
}
