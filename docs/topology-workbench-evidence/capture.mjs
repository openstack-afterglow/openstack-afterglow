// Browser evidence for the topology workbench. Synthetic data only; see README.md for how to run it.
// node --experimental-strip-types capture.mjs <base url> <playwright-core dir> <fixtures.ts> <output dir>
import { pathToFileURL } from 'node:url';
import { writeFileSync } from 'node:fs';
import { resolve } from 'node:path';

const [base, playwright, fixtures, out] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(resolve(playwright, 'index.mjs')).href);
const { sampleHistory, sampleTopology, sampleTraffic } = await import(pathToFileURL(resolve(fixtures)).href);
const browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] });
const report = [];

/** Runs in the page: real boxes of cards and of the visible text inside them. */
function measure() {
	const rect = r => ({ x: r.left, y: r.top, r: r.right, b: r.bottom });
	const hit = (a, b, slack = .5) => a.x < b.r - slack && b.x < a.r - slack && a.y < b.b - slack && b.y < a.b - slack;
	const view = rect(document.querySelector('.viewport').getBoundingClientRect());
	const cards = [...document.querySelectorAll('.device')].map(el => ({ el, name: el.querySelector('strong').textContent, ...rect(el.getBoundingClientRect()) }));
	const labels = [...document.querySelectorAll('.device strong, .device .meta, .device .chip, .viewport .title, .camera button, .camera [role=status], .canvas > .legend > *')]
		.filter(el => el.getClientRects().length).map(el => ({ el, text: el.textContent.trim(), ...rect(el.getBoundingClientRect()) }));
	// The canvas clips what is panned out of it, so only the visible part can cover other text.
	const visible = labels.map(l => l.el.closest('.viewport') ? { ...l, x: Math.max(l.x, view.x), y: Math.max(l.y, view.y), r: Math.min(l.r, view.r), b: Math.min(l.b, view.b) } : l).filter(l => l.r > l.x && l.b > l.y);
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
		cardOverlaps: pairs(cards), labelOverlaps: pairs(visible), titleOnCard: labels.filter(l => l.el.matches('.title') && cards.some(c => hit(l, c))).map(l => l.text),
		spilled: labels.filter(l => { const c = l.el.closest('.device')?.getBoundingClientRect(); return c && (l.x < c.left - 1 || l.r > c.right + 1 || l.y < c.top - 1 || l.b > c.bottom + 1); }).map(l => l.text),
		cablesBehindCards: behind.length,
		addresses: document.querySelectorAll('.chip.fip').length,
		clippedAddresses: [...document.querySelectorAll('.chip.fip span')].filter(el => el.scrollWidth > el.clientWidth).map(el => el.textContent),
		addressPx: +Math.min(...[...document.querySelectorAll('.chip.fip span')].map(el => parseFloat(getComputedStyle(el).fontSize) * world.a)).toFixed(1),
		arrowsOnCards: [...document.querySelectorAll('.edges polygon')].map(el => rect(el.getBoundingClientRect())).filter(a => cards.some(c => hit(a, c))).length,
		measuredLinks: document.querySelectorAll('.rest .load:not(.none)').length, unmeasuredLinks: document.querySelectorAll('.rest .load.none').length,
		zoom: +world.a.toFixed(2), namePx: +(parseFloat(getComputedStyle(document.querySelector('.device strong')).fontSize) * world.a).toFixed(1),
		pageScroll: document.documentElement.scrollHeight > innerHeight + 1 || document.documentElement.scrollWidth > innerWidth + 1,
	};
}

const sizes = { 1440: [1440, 900], 1920: [1920, 1080], 390: [390, 844] };
const runs = [
	{ name: 'user', admin: false, spec: { projects: 1, networks: 7, instances: 20 } },
	{ name: 'admin', admin: true, spec: { projects: 3, networks: 7, instances: 20 } },
	{ name: 'user-100', admin: false, spec: { projects: 1, networks: 12, instances: 100 } },
	{ name: 'admin-100', admin: true, spec: { projects: 8, networks: 20, instances: 100 } },
];
/** Only these steps are kept as images; every step is measured. */
const keep = /^((user|admin)-1440-(open|fip|instance|network|unattached|no-data|off)|(user|admin)-(100-1440|100-1920|390)-open)$/;
async function open(run, width, { traffic = true, reducedMotion = 'reduce' } = {}) {
	const context = await browser.newContext({ viewport: { width: sizes[width][0], height: sizes[width][1] }, locale: 'ko-KR', hasTouch: width === 390, reducedMotion });
	const page = await context.newPage(), problems = [], requests = [];
	page.on('console', m => { if (['error', 'warning'].includes(m.type())) problems.push(m.text().slice(0, 200)); });
	page.on('pageerror', e => problems.push(String(e).slice(0, 200)));
	page.on('request', r => { if (r.url().includes('/api/')) requests.push(r.url()); });
	const data = sampleTopology({ ...run.spec, admin: run.admin });
	const histories = Object.fromEntries(data.networks.map(n => [n.id, sampleHistory(data, n.id)]));
	const rounds = traffic ? Array.from({ length: 8 }, (_, i) => sampleTraffic(data, 1_798_600_000 + i * 15, i)) : null;
	await page.addInitScript(value => { globalThis.__tarsusTopology = value.data; globalThis.__tarsusHistories = value.histories; globalThis.__tarsusTraffic = value.rounds; }, { data, histories, rounds });
	const url = `${base}${run.admin ? '/admin/topology?tutorial=admin' : '/dashboard/network/topology?tutorial=on'}`;
	// A development host may drop a page load when its container networks change.
	for (let attempt = 1; ; attempt++) {
		problems.length = 0;
		await page.goto(url);
		if (await page.waitForSelector('.device', { timeout: 60000 }).then(() => true, () => false)) break;
		if (attempt === 3) throw new Error(`${page.url()} ${JSON.stringify(problems).slice(0, 600)}`);
	}
	await page.waitForTimeout(1200);
	// The tutorial welcome dialog is not part of the workbench.
	await page.keyboard.press('Escape');
	await page.mouse.move(2, 2);
	return { context, page, problems, requests, data };
}

for (const run of runs) for (const width of [1440, 1920, 390]) {
	const { context, page, problems, data } = await open(run, width);
	const step = async label => {
		await page.waitForTimeout(400);
		const view = `${run.name}-${width}-${label}`;
		if (keep.test(view)) await page.screenshot({ path: `${out}/traffic-${view}.png` });
		report.push({ view, ...await page.evaluate(measure) });
	};
	const tap = id => page.locator(`[data-node="${id}"]`).click(), close = async () => { await page.locator('.inspector .close').click(); await page.waitForTimeout(300); };
	const toggle = name => page.locator('.camera button', { hasText: new RegExp(`^${name}$`) }).click();
	await step('open');
	const fip = data.floating_ips[1], loose = data.floating_ips.at(-1), docked = await page.locator(`[data-node="fip:${loose.id}"]`).count();
	await tap(`fip:${fip.id}`); await step('fip'); await close();
	if (docked) { await tap(`fip:${loose.id}`); await step('unattached'); await close(); }
	// The sparkline of an instance needs a few rounds of the page's own 15-second poll.
	await tap(`instance:${data.instances[3].id}`); await page.waitForTimeout(width === 1440 && !run.name.includes('100') ? 34000 : 300); await step('instance'); await close();
	await tap(`network:${data.networks[2].id}`); await page.waitForTimeout(800); await step('network'); await close();
	await toggle('트래픽'); await step('off'); await toggle('트래픽');
	await toggle('Floating IP'); await step('no-fip'); await toggle('Floating IP');
	for (let i = 0; i < 4; i++) await page.locator('.zoom button').nth(1).click();
	await step('zoomed');
	if (problems.length) report.push({ view: `${run.name}-${width}`, problems: [...new Set(problems)] });
	await context.close();
}
for (const run of runs.slice(0, 2)) {
	const { context, page } = await open(run, 1440, { traffic: false });
	await page.screenshot({ path: `${out}/traffic-${run.name}-1440-no-data.png` });
	report.push({ view: `${run.name}-1440-no-data`, message: await page.locator('.canvas > .legend [role=status]').textContent(), loads: await page.locator('.load').count(), ...await page.evaluate(measure) });
	await context.close();
}
// With motion allowed: dashes really move, and the page keeps its frame rate.
for (const run of runs.slice(2)) {
	const { context, page } = await open(run, 1440, { reducedMotion: 'no-preference' });
	const motion = await page.evaluate(async () => {
		const dash = document.querySelector('.rest .dash'), before = getComputedStyle(dash).strokeDashoffset;
		const frames = await new Promise(done => { const at = []; const tick = t => { at.push(t); if (at.length > 240) done(at); else requestAnimationFrame(tick); }; requestAnimationFrame(tick); });
		const gaps = frames.slice(1).map((t, i) => t - frames[i]).sort((a, b) => a - b);
		return { dashes: document.querySelectorAll('.rest .dash').length, moving: before !== getComputedStyle(dash).strokeDashoffset, medianFrameMs: +gaps[120].toFixed(1), p95FrameMs: +gaps[228].toFixed(1) };
	});
	report.push({ view: `${run.name}-1440-motion`, ...motion });
	await context.close();
}
await browser.close();
writeFileSync(`${out}/traffic-measurements.json`, `${JSON.stringify(report, null, '\t')}\n`);
for (const r of report) console.log(JSON.stringify(r));
