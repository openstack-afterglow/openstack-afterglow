// Lumen 채팅 목업: 실제 컴포넌트를 vite 로 빌드한 뒤 JS/CSS 를 한 HTML 로 묶는다.
// 사용: npm --prefix frontend run mockup:chat  → docs/mockups/lumen-chat.html
import { build } from 'vite';
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
await build({ configFile: join(here, 'vite.config.ts'), logLevel: 'warn' });

const dist = join(here, 'dist');
const assets = readdirSync(join(dist, 'assets'));
const js = assets.find((file) => file.endsWith('.js'));
const css = assets.find((file) => file.endsWith('.css'));
if (!js || !css) throw new Error('mockup build did not emit one JS and one CSS file');

// </script> 가 문자열 안에 있으면 인라인 스크립트가 끊기므로 이스케이프한다.
const script = readFileSync(join(dist, 'assets', js), 'utf8').replace(/<\/script/gi, '<\\/script');
const style = readFileSync(join(dist, 'assets', css), 'utf8').replace(/<\/style/gi, '<\\/style');
let html = readFileSync(join(dist, 'index.html'), 'utf8');
html = html
	.replace(/<link rel="stylesheet"[^>]*>/, () => `<style>${style}</style>`)
	.replace(/<script type="module"[^>]*><\/script>/, () => `<script type="module">${script}</script>`);
if (html.includes('assets/index-')) throw new Error('mockup inline step left an external script reference');

const out = join(here, '..', '..', '..', 'docs', 'mockups', 'lumen-chat.html');
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, html);
console.log(`wrote ${out} (${Math.round(html.length / 1024)} KiB)`);
