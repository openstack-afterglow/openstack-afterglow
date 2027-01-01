// Measures the page header and toolbars in a real browser with the tutorial's mock data.
// PLAYWRIGHT=<path to playwright-core> BASE=http://127.0.0.1:5317 node docs/ui-evidence/toolbar/measure.cjs [out-dir] [locale] [shots]
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('node:fs');
const path = require('node:path');

const BASE = process.env.BASE || 'http://127.0.0.1:5317';
const out = path.resolve(process.argv[2] || __dirname);
const locale = process.argv[3] || 'ko';
const shots = process.argv[4] !== 'no-shots';
const pages = (process.env.PAGES || 'gpu,instances,volumes,networks,routers,security-groups,floating-ips,topology,images,secrets,buckets').split(',');
const paths = {
	gpu: '/dashboard/compute/gpu-reservations', instances: '/dashboard/compute/instances', volumes: '/dashboard/volumes',
	networks: '/dashboard/network/networks', routers: '/dashboard/network/routers', 'security-groups': '/dashboard/network/security-groups',
	'floating-ips': '/dashboard/network/floating-ips', topology: '/dashboard/network/topology', images: '/dashboard/compute/images',
	secrets: '/dashboard/secrets', buckets: '/dashboard/object-storage/buckets',
};
const widths = (process.env.WIDTHS || '360,390,768,1024,1280,1440,1920,2560').split(',').map(Number);
const heights = (process.env.HEIGHTS || '700').split(',').map(Number);

const measure = () => {
	const shown = (el) => el.checkVisibility({ visibilityProperty: true }) && el.getBoundingClientRect().width > 1;
	const issues = [];
	const bars = [...document.querySelectorAll('.page-header, .resource-toolbar, .timeline-toolbar, .mobile-toolbar')].filter(shown);
	const result = bars.map((bar) => {
		const box = bar.getBoundingClientRect();
		const name = bar.classList[0];
		for (const el of [bar, ...bar.querySelectorAll('*')]) {
			if (!shown(el) || el.closest('svg, .sr-only, .action-menu, [role=dialog], select') && !el.matches('select')) continue;
			const style = getComputedStyle(el);
			if (/auto|scroll/.test(style.overflowX + style.overflowY) && (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1)) issues.push(`${name}: scrolls ${el.className || el.tagName}`);
			const r = el.getBoundingClientRect();
			if (r.right > box.right + 1 || r.left < box.left - 1 || r.bottom > box.bottom + 1 || r.top < box.top - 1) issues.push(`${name}: outside ${el.className || el.tagName}`);
		}
		const controls = [...bar.querySelectorAll('button, select, input:not([type=checkbox]), summary')].filter((el) => shown(el) && !el.closest('.action-menu, [role=dialog]'));
		const heights = {};
		for (const el of controls) {
			const r = el.getBoundingClientRect();
			const label = (el.getAttribute('aria-label') || el.textContent || '').trim().slice(0, 24);
			(heights[Math.round(r.height)] ||= []).push(label);
			if (el.scrollWidth > el.clientWidth + 1) issues.push(`${name}: clipped ${label}`);
			if (el.matches('input') && r.width < 120) issues.push(`${name}: squeezed ${label} ${r.width}`);
			const range = document.createRange(); range.selectNodeContents(el);
			if (!el.matches('select, input') && new Set([...range.getClientRects()].filter((q) => q.width > 1 && q.height > 8).map((q) => Math.round((q.top + q.height / 2) / 12))).size > 1) issues.push(`${name}: wraps ${label}`);
			if (el.matches('select')) {
				const ctx = document.createElement('canvas').getContext('2d'); const s = getComputedStyle(el); ctx.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
				const text = ctx.measureText(el.selectedOptions[0]?.text ?? '').width;
				if (text > r.width - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)) issues.push(`${name}: truncated ${label}`);
			}
		}
		if (Object.keys(heights).length > 1) issues.push(`${name}: heights ${JSON.stringify(heights)}`);
		const rows = new Set(controls.map((el) => { const r = el.getBoundingClientRect(); return Math.round((r.top + r.height / 2) / 10); })).size;
		return { name, width: Math.round(box.width), height: Math.round(box.height), rows, control: Object.keys(heights).join('/') };
	});
	if (document.documentElement.scrollWidth > innerWidth + 1) issues.push('page scrolls sideways');
	return { result, issues };
};

(async () => {
	fs.mkdirSync(out, { recursive: true });
	const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined });
	const report = [];
	for (const page of pages) {
		const context = await browser.newContext({ viewport: { width: 1440, height: 700 }, locale: locale });
		await context.addCookies([{ name: 'afterglow_locale', value: locale, url: BASE }]);
		const tab = await context.newPage();
		await tab.goto(`${BASE}${paths[page]}?tutorial=on`, { waitUntil: 'domcontentloaded' });
		await tab.waitForSelector(page === 'gpu' ? '.timeline-toolbar' : '.page-header', { timeout: 60000 });
		await tab.waitForTimeout(2500);
		for (const width of widths) for (const height of heights) {
			await tab.setViewportSize({ width, height });
			await tab.waitForTimeout(900);
			const row = await tab.evaluate(measure);
			report.push({ page, locale, width, height, ...row });
			console.log(`${page} ${width}x${height} ${row.result.map((r) => `${r.name}=${r.width}x${r.height} rows=${r.rows} ctl=${r.control}`).join(' | ')}${row.issues.length ? `\n   ! ${[...new Set(row.issues)].join('\n   ! ')}` : ' OK'}`);
			if (shots) await tab.screenshot({ path: path.join(out, `${page}-${width}x${height}.png`) });
		}
		await context.close();
	}
	fs.writeFileSync(path.join(out, `report-${locale}.json`), `${JSON.stringify(report, null, '\t')}\n`);
	await browser.close();
	process.exitCode = report.some((row) => row.issues.length) ? 1 : 0;
})();
