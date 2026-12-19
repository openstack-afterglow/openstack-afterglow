import { defineConfig } from 'vitest/config';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { fileURLToPath, URL } from 'url';

// 날짜 표시 회귀가 실행 호스트의 timezone에 의존하지 않도록 worker 시작 전에 고정한다.
// worker thread 시작 뒤 process.env.TZ를 바꾸는 방식은 Linux V8에 반영되지 않는다.
process.env.TZ = 'Asia/Seoul';

// vitest 전용 설정 — sveltekit() 대신 svelte()를 사용해 browser 모드에서 컴포넌트 테스트 가능하게 함
// @testing-library/svelte의 mount()가 server 버전 Svelte를 로드하는 문제 방지
export default defineConfig({
	plugins: [svelte()],
	resolve: {
		conditions: ['browser'],
		alias: [
			// svelte 메인 진입점을 browser 버전으로 강제 → @testing-library/svelte의 mount() 정상 동작
			{ find: /^svelte$/, replacement: fileURLToPath(new URL('./node_modules/svelte/src/index-client.js', import.meta.url)) },
			{ find: '$lib', replacement: fileURLToPath(new URL('./src/lib', import.meta.url)) },
			// SvelteKit 가상 모듈 스텁 — 테스트에서 vi.mock()으로 재정의 가능
			{
				find: '$app/stores',
				replacement: fileURLToPath(new URL('./src/__mocks__/sveltekit/app-stores.ts', import.meta.url)),
			},
			{
				find: '$app/state',
				replacement: fileURLToPath(new URL('./src/__mocks__/sveltekit/app-state.ts', import.meta.url)),
			},
			{
				find: '$app/environment',
				replacement: fileURLToPath(new URL('./src/__mocks__/sveltekit/app-environment.ts', import.meta.url)),
			},
			{
				find: '$env/dynamic/public',
				replacement: fileURLToPath(new URL('./src/__mocks__/sveltekit/env-dynamic-public.ts', import.meta.url)),
			},
			{
				find: '$app/navigation',
				replacement: fileURLToPath(new URL('./src/__mocks__/sveltekit/app-navigation.ts', import.meta.url)),
			},
		],
	},
	test: {
		include: ['src/**/*.{test,spec}.{js,ts}'],
		environment: 'jsdom',
		setupFiles: ['src/__mocks__/resize-observer.ts', 'src/__mocks__/web-animations.ts', 'src/__mocks__/broadcast-channel.ts'],
		globals: true,
		// 기본 forks 대비 worker_threads 가 파일당 환경·import 비용을 줄인다.
		// 로컬 --maxWorkers=3 측정(CI 실행 아님): 전체 247 파일 2회 모두 통과, 로컬 wall time 약 -14.8%.
		// CI 효과는 OpenSpec ci-critical-path-review-follow-up 의 병합 후 실측으로만 기록한다.
		pool: 'threads',
	},
});
