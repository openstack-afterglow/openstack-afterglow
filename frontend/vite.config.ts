import adapter from '@sveltejs/adapter-node';
import { relative, sep } from 'node:path';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import { readFileSync } from 'fs';
import { fileURLToPath, URL } from 'url';

const pkg = JSON.parse(readFileSync('./package.json', 'utf-8'));
const isDocker = process.env.DOCKER === 'true';
const impeccableLiveDev: 'http://localhost:8400'[] =
	process.env.NODE_ENV === 'development' ? ['http://localhost:8400'] : [];

export default defineConfig({
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				// defaults to rune mode for the project, except for `node_modules`. Can be removed in svelte 6.
				runes: ({ filename }) => {
					const relativePath = relative(import.meta.dirname, filename);
					const pathSegments = relativePath.toLowerCase().split(sep);
					const isExternalLibrary = pathSegments.includes('node_modules');

					return isExternalLibrary ? undefined : true;
				}
			},
			adapter: adapter(),
			// SvelteKit stamps its generated scripts with a per-response nonce (hashes when prerendered).
			csp: {
				mode: 'auto',
				directives: { 'script-src': ['self', ...impeccableLiveDev] }
			},
			// SvelteKit 3 polls hourly by default; keep detection tied to failed navigations.
			version: { pollInterval: 0 }
		})
	],
	define: { __APP_VERSION__: JSON.stringify(pkg.version) },
	// SvelteKit 3 no longer creates $lib itself; tsconfig.json `paths` mirrors this.
	resolve: { alias: { $lib: fileURLToPath(new URL('./src/lib', import.meta.url)) } },
	build: {
		// Chat, Mermaid and Shiki are route/on-demand chunks; the largest emitted chunk
		// is under 800 kB minified and remains independently lazy-loaded.
		chunkSizeWarningLimit: 800,
	},
	server: isDocker
		? {
			host: '0.0.0.0',
			port: 3000,
			watch: {
				usePolling: true /* Docker 볼륨 마운트에서 파일 변경 감지 */,
				interval: 1000
			},
			hmr: { clientPort: 3000 /* 브라우저 HMR WebSocket 포트 */ }
		}
		: undefined,
});
