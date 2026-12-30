// Browser evidence for the topology workbench. Synthetic data only; see README.md for how to run it.
// node --experimental-strip-types capture.mjs <base url> <playwright-core dir> <fixtures.ts> <output dir>
import { pathToFileURL } from 'node:url';
import { writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

const [base, playwright, fixtures, out] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(resolve(playwright, 'index.mjs')).href);
const { sampleTopology } = await import(pathToFileURL(resolve(fixtures)).href);
const browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] });
const report = [];

/** Runs in the page: real boxes of cards and of the visible text inside them. */
function measure() {
	const rect = r => ({ x: r.left, y: r.top, r: r.right, b: r.bottom });
	const hit = (a, b, slack = .5) => a.x < b.r - slack && b.x < a.r - slack && a.y < b.b - slack && b.y < a.b - slack;
	const view = rect(document.querySelector('.viewport').getBoundingClientRect());
	const cards = [...document.querySelectorAll('.device')].map(el => ({ el, name: el.querySelector('strong').textContent, ...rect(el.getBoundingClientRect()) }));
	const labels = [...document.querySelectorAll('.device strong, .device .meta, .device .chip, .viewport .title')]
		.filter(el => el.getClientRects().length).map(el => ({ el, text: el.textContent.trim(), ...rect(el.getBoundingClientRect()) }));
	const pairs = list => list.flatMap((a, i) => list.slice(i + 1).filter(b => !a.el.contains(b.el) && hit(a, b)).map(b => `${a.text ?? a.name} × ${b.text ?? b.name}`));
	const world = new DOMMatrix(getComputedStyle(document.querySelector('.world')).transform);
	const behind = [...document.querySelectorAll('.rest path:not(.halo)')].flatMap(path => [...path.getAttribute('d').matchAll(/M[^M]+/g)].flatMap(([line]) => {
		const points = [...line.matchAll(/(-?[\d.]+) (-?[\d.]+)/g)].map(m => new DOMPoint(+m[1], +m[2]).matrixTransform(world)).map(p => ({ x: p.x + view.x, y: p.y + view.y }));
		return points.slice(1).flatMap((b, i) => {
			const a = points[i], s = { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), r: Math.max(a.x, b.x), b: Math.max(a.y, b.y) };
			return cards.filter(c => s.x < c.r - 1 && c.x + 1 < s.r + .01 && s.y < c.b - 1 && c.y + 1 < s.b + .01);
		});
	}));
	return {
		cards: cards.length, cables: [...document.querySelectorAll('.rest g')].reduce((n, g) => n + g.children.length / 2, 0),
		outside: cards.filter(c => c.x < view.x - 1 || c.y < view.y - 1 || c.r > view.r + 1 || c.b > view.b + 1).length,
		cardOverlaps: pairs(cards), labelOverlaps: pairs(labels), titleOnCard: labels.filter(l => l.el.matches('.title') && cards.some(c => hit(l, c))).map(l => l.text),
		spilled: labels.filter(l => { const c = l.el.closest('.device')?.getBoundingClientRect(); return c && (l.x < c.left - 1 || l.r > c.right + 1 || l.y < c.top - 1 || l.b > c.bottom + 1); }).map(l => l.text),
		cablesBehindCards: behind.length,
		zoom: +world.a.toFixed(2), namePx: +(parseFloat(getComputedStyle(document.querySelector('.device strong')).fontSize) * world.a).toFixed(1),
		pageScroll: document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1,
	};
}

const sizes = { 1440: [1440, 900], 1920: [1920, 1080], 390: [390, 844] };
const runs = [
	{ name: 'user', admin: false, spec: { projects: 1, networks: 7, instances: 20 }, widths: [1440, 1920, 390] },
	{ name: 'admin', admin: true, spec: { projects: 3, networks: 7, instances: 20 }, widths: [1440, 1920, 390] },
	{ name: 'admin-100', admin: true, spec: { projects: 8, networks: 20, instances: 100 }, widths: [1440, 1920, 390] },
];
for (const run of runs) for (const width of run.widths) {
	const context = await browser.newContext({ viewport: { width: sizes[width][0], height: sizes[width][1] }, locale: 'ko-KR', hasTouch: width === 390, reducedMotion: 'reduce' });
	const page = await context.newPage(), problems = [];
	page.on('console', m => { if (['error', 'warning'].includes(m.type())) problems.push(m.text().slice(0, 200)); });
	page.on('pageerror', e => problems.push(String(e).slice(0, 200)));
	const data = sampleTopology({ ...run.spec, admin: run.admin });
	await page.addInitScript(value => { globalThis.__tarsusTopology = value; }, data);
	const step = async (label, shot = true) => {
		await page.waitForTimeout(350);
		if (shot) await page.screenshot({ path: `${out}/${run.name}-${width}-${label}.png` });
		report.push({ view: `${run.name}-${width}-${label}`, ...await page.evaluate(measure) });
	};
	const url = `${base}${run.admin ? '/admin/topology?tutorial=admin' : '/dashboard/network/topology?tutorial=on'}`;
	// A development host may drop a page load when its container networks change.
	for (let attempt = 1; ; attempt++) {
		problems.length = 0;
		await page.goto(url);
		if (await page.waitForSelector('.device', { timeout: 30000 }).then(() => true, () => false)) break;
		if (attempt === 3) throw new Error(`${page.url()} ${JSON.stringify(problems).slice(0, 600)}`);
	}
	await page.waitForTimeout(1200);
	// The tutorial welcome dialog is not part of the workbench.
	await page.keyboard.press('Escape');
	await page.mouse.move(2, 2);
	await step('open');
	const busiest = data.networks[2], vm = data.instances[3], tap = id => page.locator(`[data-node="${id}"]`).click();
	await tap(`network:${busiest.id}`); await step('switch');
	if (run.name !== 'admin-100') {
		await page.locator('.inspector .close').click(); await page.waitForTimeout(300);
		await tap(`instance:${vm.id}`); await step('instance');
		await page.locator('.inspector .close').click();
		await page.fill('.search input', 'gpu'); await step('search', width === 1440); await page.fill('.search input', '');
	}
	if (width === 1440 && run.name === 'user') {
		const card = page.locator(`[data-card="instance:${vm.id}"]`), before = await card.boundingBox();
		await card.hover(); await step('hover');
		await page.mouse.down(); await page.mouse.move(before.x + before.width / 2 - 60, before.y + before.height + 160, { steps: 8 }); await page.mouse.up();
		await page.mouse.move(2, 2);
		const dropped = await card.evaluate(el => el.style.left + el.style.top);
		await page.reload(); await page.waitForSelector('.device'); await page.waitForTimeout(800); await page.keyboard.press('Escape');
		await step('dragged', false);
		report.push({ view: 'drag persisted after reload', ok: dropped === await card.evaluate(el => el.style.left + el.style.top) });
	}
	if (problems.length) report.push({ view: `${run.name}-${width}`, problems: [...new Set(problems)] });
	await context.close();
}
await browser.close();
writeFileSync(`${out}/measurements.json`, `${JSON.stringify(report, null, '\t')}\n`);
for (const r of report) console.log(JSON.stringify(r));
