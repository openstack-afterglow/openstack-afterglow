import { writable, derived } from 'svelte/store';
import { browser } from '$app/environment';

export type ThemePreference = 'dark' | 'light' | 'system';

function createThemeStore() {
	const initial: ThemePreference = browser
		? ((localStorage.getItem('afterglow_theme') as ThemePreference) ?? 'system')
		: 'system';

	const { subscribe, set } = writable<ThemePreference>(initial);

	return {
		subscribe,
		set(value: ThemePreference) {
			if (browser) localStorage.setItem('afterglow_theme', value);
			set(value);
		},
	};
}

export const theme = createThemeStore();

/** Phones (below the 768px `md` breakpoint) show no theme control, so they always follow the system theme. */
export const SYSTEM_THEME_ONLY_QUERY = '(max-width: 767px)';

function mediaStore(query: string, fallback: boolean) {
	const store = writable(browser && typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : fallback);
	if (browser && typeof window.matchMedia === 'function') {
		window.matchMedia(query).addEventListener?.('change', (e) => store.set(e.matches));
	}
	return { subscribe: store.subscribe };
}

/**
 * `true` on phones: the theme controls are hidden and the stored preference is kept (for wider screens)
 * but not applied, so the page matches the device's light/dark setting.
 */
export const themeFollowsSystemOnly = mediaStore(SYSTEM_THEME_ONLY_QUERY, false);

/** The preference in effect: the stored one, or `system` on phones. */
export const effectiveTheme = derived([theme, themeFollowsSystemOnly], ([$theme, $systemOnly]): ThemePreference => ($systemOnly ? 'system' : $theme));

/** 시스템 설정 기반 실제 적용 테마 */
function createResolvedTheme() {
	const systemPrefersDark = mediaStore('(prefers-color-scheme: dark)', true);
	return derived([effectiveTheme, systemPrefersDark], ([$theme, $dark]) => {
		if ($theme === 'system') return $dark ? 'dark' : 'light';
		return $theme;
	});
}

export const resolvedTheme = createResolvedTheme();
