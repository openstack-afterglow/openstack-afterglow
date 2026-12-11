/**
 * Lumen 채팅 목업 빌드 — 실제 Afterglow 채팅 컴포넌트와 layout.css 테마를 fixture 데이터로
 * 렌더해 단일 HTML(docs/mockups/lumen-chat.html)로 만든다. 운영 번들과 무관하다.
 *   npm --prefix frontend run mockup:chat
 */
import { svelte } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import { fileURLToPath } from 'node:url';

const here = (path: string) => fileURLToPath(new URL(path, import.meta.url));

export default defineConfig({
	root: here('.'),
	base: './',
	publicDir: false,
	plugins: [tailwindcss(), svelte({ configFile: false, compilerOptions: { runes: true } })],
	resolve: {
		alias: [
			{ find: '$lib/stores/servicePermissions', replacement: here('./stubs/service-permissions.ts') },
			{ find: /^\$lib\//, replacement: here('../../src/lib/') },
			{ find: '$app/environment', replacement: here('./stubs/app-environment.ts') },
			{ find: '$app/navigation', replacement: here('./stubs/app-navigation.ts') },
			{ find: '$app/stores', replacement: here('./stubs/app-stores.ts') },
			{ find: '$app/state', replacement: here('./stubs/app-state.ts') },
			{ find: '$env/dynamic/public', replacement: here('./stubs/env-public.ts') },
			{ find: /^shiki$/, replacement: here('./stubs/shiki.ts') },
			{ find: /^mermaid$/, replacement: here('./stubs/mermaid.ts') }
		]
	},
	define: { __APP_VERSION__: JSON.stringify('mockup') },
	build: {
		outDir: here('./dist'),
		emptyOutDir: true,
		// 폰트(woff/ttf)는 인라인하지 않는다 — 단일 HTML 크기를 줄이고 시스템 폰트로 대체된다.
		assetsInlineLimit: (file: string) => !/\.(woff2?|ttf|otf|eot)$/.test(file),
		cssCodeSplit: false,
		modulePreload: false,
		chunkSizeWarningLimit: 4000,
		rollupOptions: { output: { inlineDynamicImports: true } }
	}
});
