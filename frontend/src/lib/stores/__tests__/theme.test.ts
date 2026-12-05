import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { get } from 'svelte/store';

vi.mock('$app/environment', () => ({ browser: true }));

const storage: Record<string, string> = {};
vi.stubGlobal('localStorage', {
	getItem: (key: string) => storage[key] ?? null,
	setItem: (key: string, val: string) => {
		storage[key] = val;
	},
	removeItem: (key: string) => {
		delete storage[key];
	},
});

/** Answers only the color-scheme query; the phone query (SYSTEM_THEME_ONLY_QUERY) stays false unless asked. */
function media(dark: boolean | object, phone = false) {
	return vi.fn((query: string) => (query.includes('prefers-color-scheme') ? (typeof dark === 'boolean' ? makeMql(dark) : dark) : makeMql(phone)));
}

function makeMql(matches: boolean) {
	return {
		matches,
		addEventListener: vi.fn(),
		removeEventListener: vi.fn(),
	};
}

describe('theme store', () => {
	let mockMatchMedia: ReturnType<typeof vi.fn>;

	beforeEach(() => {
		Object.keys(storage).forEach((k) => delete storage[k]);

		mockMatchMedia = vi.fn().mockReturnValue(makeMql(false));
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: mockMatchMedia,
		});

		vi.resetModules();
	});

	afterEach(() => {
		vi.restoreAllMocks();
	});

	it('localStorage에 값이 없으면 초기값은 "system"', async () => {
		const { theme } = await import('../theme');
		expect(get(theme)).toBe('system');
	});

	it('localStorage에 저장된 테마로 초기화', async () => {
		storage['afterglow_theme'] = 'dark';
		const { theme } = await import('../theme');
		expect(get(theme)).toBe('dark');
	});

	it('theme.set("dark") 후 localStorage에 저장', async () => {
		const { theme } = await import('../theme');
		theme.set('dark');
		expect(get(theme)).toBe('dark');
		expect(storage['afterglow_theme']).toBe('dark');
	});

	it('theme.set("light") 후 localStorage에 저장', async () => {
		const { theme } = await import('../theme');
		theme.set('light');
		expect(get(theme)).toBe('light');
		expect(storage['afterglow_theme']).toBe('light');
	});

});

describe('resolvedTheme', () => {
	beforeEach(() => {
		Object.keys(storage).forEach((k) => delete storage[k]);
		vi.resetModules();
	});

	it('theme="dark" → resolvedTheme="dark"', async () => {
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: media(false),
		});
		const { theme, resolvedTheme } = await import('../theme');
		theme.set('dark');
		expect(get(resolvedTheme)).toBe('dark');
	});

	it('theme="light" → resolvedTheme="light"', async () => {
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: media(true),
		});
		const { theme, resolvedTheme } = await import('../theme');
		theme.set('light');
		expect(get(resolvedTheme)).toBe('light');
	});

	it('theme="system" + systemPrefersDark=false → resolvedTheme="light"', async () => {
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: media(false),
		});
		const { theme, resolvedTheme } = await import('../theme');
		theme.set('system');
		expect(get(resolvedTheme)).toBe('light');
	});

	it('theme="system" + systemPrefersDark=true → resolvedTheme="dark"', async () => {
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: media(true),
		});
		const { theme, resolvedTheme } = await import('../theme');
		theme.set('system');
		expect(get(resolvedTheme)).toBe('dark');
	});

	it('matchMedia change 이벤트로 resolvedTheme 업데이트', async () => {
		let changeHandler: ((e: { matches: boolean }) => void) | null = null;
		const mql = {
			matches: false,
			addEventListener: vi.fn((event: string, handler: (e: { matches: boolean }) => void) => {
				if (event === 'change') changeHandler = handler;
			}),
			removeEventListener: vi.fn(),
		};
		Object.defineProperty(globalThis, 'matchMedia', {
			writable: true,
			configurable: true,
			value: media(mql),
		});

		const { theme, resolvedTheme } = await import('../theme');
		theme.set('system');
		expect(get(resolvedTheme)).toBe('light');

		// 시스템 다크모드 변경 이벤트 시뮬레이션
		(changeHandler as ((event: { matches: boolean }) => void) | null)?.({ matches: true });
		expect(get(resolvedTheme)).toBe('dark');
	});
});

describe('phones follow the system theme', () => {
	beforeEach(() => {
		Object.keys(storage).forEach((k) => delete storage[k]);
		vi.resetModules();
	});

	it('ignores a stored light/dark choice on phones but keeps it for wider screens', async () => {
		storage['afterglow_theme'] = 'dark';
		Object.defineProperty(globalThis, 'matchMedia', { writable: true, configurable: true, value: media(false, true) });
		const { theme, effectiveTheme, resolvedTheme, themeFollowsSystemOnly, SYSTEM_THEME_ONLY_QUERY } = await import('../theme');
		expect(SYSTEM_THEME_ONLY_QUERY).toBe('(max-width: 767px)');
		expect(get(themeFollowsSystemOnly)).toBe(true);
		expect(get(theme)).toBe('dark');
		expect(get(effectiveTheme)).toBe('system');
		expect(get(resolvedTheme)).toBe('light');
		expect(storage['afterglow_theme']).toBe('dark');
	});

	it('switches between the stored choice and the system theme when the viewport crosses the phone width', async () => {
		storage['afterglow_theme'] = 'light';
		let phoneChange: ((e: { matches: boolean }) => void) | null = null;
		const phone = { matches: false, addEventListener: vi.fn((_: string, handler: (e: { matches: boolean }) => void) => { phoneChange = handler; }), removeEventListener: vi.fn() };
		Object.defineProperty(globalThis, 'matchMedia', { writable: true, configurable: true, value: vi.fn((query: string) => (query.includes('prefers-color-scheme') ? makeMql(true) : phone)) });
		const { resolvedTheme } = await import('../theme');
		expect(get(resolvedTheme)).toBe('light');
		phoneChange!({ matches: true });
		expect(get(resolvedTheme)).toBe('dark');
		phoneChange!({ matches: false });
		expect(get(resolvedTheme)).toBe('light');
	});
});
