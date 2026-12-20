// TopologyCanvas 렌더·선택·intent·검색·HUD·수동 배치 계약.
// jsdom 에는 ResizeObserver / PointerEvent / SVG 경로 API 가 없으므로 컴포넌트는 이를 가드하고, 여기서는 그 상태 그대로 검증한다.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import TopologyCanvas from '../TopologyCanvas.svelte';
import { buildGraph, edgeStyle } from '../topologyGraph';
import { edgeIntensity, NO_TELEMETRY_STYLE } from '../canvasHelpers';
import { layoutStorageKey } from '../layoutStorage';
import { K_MIN, autoLayout, computeGeometry } from '../topologyLayout';
import { TOPOLOGY_ENTRANCE_MS } from '../../firstArrival.svelte';
import { MOTION_DURATION_MS, REDUCED_MOTION_QUERY } from '$lib/design/tokens';
import { LABEL_COLLISION_POSITIONS, LABEL_COLLISION_PROJECT, P, makeFixture, makeLabelCollisionFixture, makeTraffic } from './fixtures';

function renderCanvas(props: Partial<Record<string, unknown>> = {}) {
	const callbacks = {
		onSelectInstance: vi.fn(),
		onSelectRouter: vi.fn(),
		onSelectLoadBalancer: vi.fn(),
		onSelectNetwork: vi.fn(),
		onIntentInstance: vi.fn(),
		onIntentRouter: vi.fn(),
		onCancelIntent: vi.fn(),
	};
	const utils = render(TopologyCanvas, {
		props: { data: makeFixture(), traffic: makeTraffic(), projectId: P, showAll: false, ...callbacks, ...props },
	});
	return { ...utils, ...callbacks };
}

// jsdom 에는 PointerEvent 생성자가 없으므로 MouseEvent 에 pointerId·pointerType 을 주입해 포인터 시퀀스를 재현한다.
// (setPointerCapture 는 컴포넌트가 옵셔널 호출 + try/catch 로 감싸므로 스텁이 필요 없다)
function firePointer(
	type: 'pointerdown' | 'pointerup' | 'pointercancel',
	target: Element,
	init: { pointerId: number; clientX?: number; clientY?: number; pointerType?: string; button?: number },
) {
	const ev = new MouseEvent(type, { bubbles: true, cancelable: true, button: init.button ?? 0, clientX: init.clientX ?? 0, clientY: init.clientY ?? 0 });
	Object.defineProperty(ev, 'pointerId', { value: init.pointerId });
	Object.defineProperty(ev, 'pointerType', { value: init.pointerType ?? 'mouse' });
	return fireEvent(target, ev);
}

function pointerMove(init: { pointerId: number; clientX: number; clientY: number }) {
	const ev = new MouseEvent('pointermove', { bubbles: true, cancelable: true, clientX: init.clientX, clientY: init.clientY });
	Object.defineProperty(ev, 'pointerId', { value: init.pointerId });
	Object.defineProperty(ev, 'pointerType', { value: 'mouse' });
	return ev;
}

function fireWheel(target: Element, init: { deltaX?: number; deltaY?: number; deltaMode?: number; ctrlKey?: boolean; metaKey?: boolean; wheelDeltaY?: number }) {
	const ev = new WheelEvent('wheel', {
		bubbles: true, cancelable: true,
		deltaX: init.deltaX ?? 0, deltaY: init.deltaY ?? 0, deltaMode: init.deltaMode ?? 0,
		ctrlKey: init.ctrlKey ?? false, metaKey: init.metaKey ?? false,
		clientX: 200, clientY: 200,
	});
	// 비표준 wheelDeltaY 가 있어도 장치 판별에 쓰지 않는 계약을 재현한다.
	if (init.wheelDeltaY !== undefined) Object.defineProperty(ev, 'wheelDeltaY', { value: init.wheelDeltaY });
	return fireEvent(target, ev);
}

/** 예약된 rAF 프레임을 흘려보낸다(휠은 pendingView 로 모아 프레임마다 한 번 적용된다). */
const flushFrame = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));

const worldEl = () => document.querySelector<HTMLDivElement>('.topology-world')!;
function viewOf() {
	const t = worldEl().style.transform;
	const m = /translate\(([-\d.]+)px, ([-\d.]+)px\) scale\(([\d.]+)\)/.exec(t);
	if (!m) throw new Error(`unexpected world transform: ${t}`);
	return { panX: Number(m[1]), panY: Number(m[2]), k: Number(m[3]) };
}

const nodeCards = () => Array.from(document.querySelectorAll<HTMLButtonElement>('button[data-node-id]'));
const cardOf = (id: string) => document.querySelector<HTMLButtonElement>(`button[data-node-id="${id}"]`);

describe('TopologyCanvas', () => {
	beforeEach(() => {
		localStorage.clear();
	});
	afterEach(() => {
		cleanup();
		localStorage.clear();
	});

	it('노드마다 종류·이름이 담긴 aria-label 을 가진 button 을 하나씩 렌더링한다', () => {
		renderCanvas();
		const graph = buildGraph(makeFixture(), { projectId: P, showAll: false });
		const cards = nodeCards();
		expect(cards).toHaveLength(graph.nodes.size);
		expect(new Set(cards.map((c) => c.dataset.nodeId))).toEqual(new Set(graph.nodes.keys()));
		expect(screen.getByRole('button', { name: /^인스턴스 web-01 · ACTIVE · 10\.10\.1\.11/ })).toBeTruthy();
		expect(screen.getByRole('button', { name: /^라우터 edge-router · ACTIVE/ })).toBeTruthy();
		expect(screen.getByRole('button', { name: /^네트워크 스위치 vSwitch-app-net · ACTIVE · 10\.10\.2\.0\/24/ })).toBeTruthy();
		expect(screen.getByRole('button', { name: /^로드밸런서 web-lb · ACTIVE · 10\.10\.1\.100/ })).toBeTruthy();
		// 다른 프로젝트 리소스는 그려지지 않는다
		expect(cardOf('vm-other-01')).toBeNull();
		// 뷰포트는 키보드 조작이 가능한 application 랜드마크
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		expect(viewport.getAttribute('tabindex')).toBe('0');
		// 첫 라우터 카드만 관리자 투어 셀렉터를 가진다
		const tourCards = document.querySelectorAll('[data-tour="admin-network-resource"]');
		expect(tourCards).toHaveLength(1);
		expect(tourCards[0].getAttribute('data-node-id')).toBe('rtr-edge');
	});

	it('VM 카드 클릭은 onSelectInstance, 스위치 카드 클릭은 onSelectNetwork 를 호출한다', async () => {
		const { onSelectInstance, onSelectNetwork, onSelectRouter } = renderCanvas();
		await fireEvent.click(cardOf('vm-web-01')!);
		expect(onSelectInstance).toHaveBeenCalledWith('vm-web-01');
		await fireEvent.click(cardOf('sw:net-app')!);
		expect(onSelectNetwork).toHaveBeenCalledWith('net-app');
		await fireEvent.click(cardOf('rtr-edge')!);
		expect(onSelectRouter).toHaveBeenCalledWith('rtr-edge');
	});

	it('인터넷은 외부 스위치 위 독립 cloud 노드이며 네트워크 선택만 하고 상태·트래픽·연결 핸들을 표시하지 않는다', async () => {
		const { onSelectNetwork } = renderCanvas({ onConnect: vi.fn(), editable: true });
		const internet = cardOf('internet:net-pub')!;
		const providerSwitch = cardOf('sw:net-pub')!;
		expect(internet).not.toBeNull();
		expect(internet.classList.contains('node-internet')).toBe(true);
		expect(internet.querySelector('.internet-cloud')).not.toBeNull();
		expect(internet.textContent?.trim()).toBe('인터넷');
		expect(internet.getAttribute('aria-label')).not.toMatch(/ACTIVE|DOWN|ERROR|▼|▲/);
		expect(internet.querySelector('[data-link-handle], .node-sub')).toBeNull();
		expect(providerSwitch.querySelector('.node-glyph rect')).not.toBeNull();
		expect(providerSwitch.querySelector('.internet-cloud')).toBeNull();
		expect(providerSwitch.textContent).not.toContain('인터넷');
		const zoneLabel = document.querySelector('[data-zone-label="net-pub"]')!;
		expect(zoneLabel.textContent).not.toContain('인터넷');
		await fireEvent.click(internet);
		expect(onSelectNetwork).toHaveBeenCalledWith('net-pub');
		expect(internet.getAttribute('aria-pressed')).toBe('true');
		await fireEvent.keyDown(internet, { key: 'Escape' });
		expect(onSelectNetwork).toHaveBeenCalledTimes(2);
		expect(internet.getAttribute('aria-pressed')).toBe('false');
	});

	it('외부 네트워크 이름 검색은 Internet 노드와 실제 스위치를 모두 찾는다', async () => {
		renderCanvas();
		await fireEvent.input(screen.getByRole('searchbox', { name: '토폴로지 검색' }), { target: { value: 'public' } });
		expect(cardOf('internet:net-pub')!.classList.contains('is-dim')).toBe(false);
		expect(cardOf('sw:net-pub')!.classList.contains('is-dim')).toBe(false);
		expect(cardOf('sw:net-app')!.classList.contains('is-dim')).toBe(true);
	});

	it('모든 실제 케이블은 직각 경로와 geometry의 양 끝 포트 점을 렌더링한다', () => {
		renderCanvas();
		const graph = buildGraph(makeFixture(), { projectId: P, showAll: false });
		const layout = autoLayout(graph);
		const geometry = computeGeometry(graph, layout);
		for (const edge of graph.edges) {
			const path = document.querySelector<SVGPathElement>(`path.edge[data-key="${edge.key}"]`)!;
			expect(path, edge.key).not.toBeNull();
			expect(path.getAttribute('d')).not.toMatch(/[CQAST]/i);
			const points = geometry.geom.get(edge.key)!;
			for (const [end, point] of [['from', points.a], ['to', points.b]] as const) {
				const port = document.querySelector<SVGCircleElement>(`circle[data-edge-port="${edge.key}"][data-port-end="${end}"]`)!;
				expect(port, `${edge.key}:${end}`).not.toBeNull();
				expect(Number(port.getAttribute('cx'))).toBe(Math.round(point.x * 10) / 10);
				expect(Number(port.getAttribute('cy'))).toBe(Math.round(point.y * 10) / 10);
			}
		}
		expect(document.querySelectorAll('.port-dot')).toHaveLength(graph.edges.length * 2);
	});

	it('선택한 노드의 케이블 끝에만 NIC·포트 식별자를 표시하고 큰 지도의 나머지 케이블에는 라벨을 만들지 않는다', async () => {
		renderCanvas({ selectedId: undefined });
		const graph = buildGraph(makeFixture(), { projectId: P, showAll: false });
		const labels = () => [...document.querySelectorAll('.cable-label')].map((label) => label.getAttribute('data-port-label')!);
		// 케이블이 20개를 넘는 지도는 기본 상태에서 라벨 없이 깨끗하게 유지한다.
		expect(graph.edges.length).toBeGreaterThan(20);
		expect(labels()).toEqual([]);
		await fireEvent.click(cardOf('vm-web-01')!);
		const incident = graph.edges.filter((edge) => edge.from === 'vm-web-01' || edge.to === 'vm-web-01');
		const nicEdges = incident.filter((edge) => edge.kind === 'cable' && edge.nic);
		expect(nicEdges.length).toBeGreaterThan(0);
		for (const edge of nicEdges) {
			expect(labels(), edge.key).toContain(edge.nic!.label);
			if (edge.portId) expect(labels(), edge.key).toContain(edge.portId.slice(0, 8));
		}
		// 라벨은 토폴로지 API가 돌려준 식별자뿐이다. 선택하지 않은 노드의 케이블에는 라벨이 없다.
		const known = new Set(incident.flatMap((edge) => [edge.nic?.label, (edge.portId ?? edge.lbId)?.slice(0, 8), 'VIP']).filter(Boolean));
		for (const label of labels()) expect(known.has(label), label).toBe(true);
		expect(labels().length).toBeLessThanOrEqual(incident.length * 2);
		expect(document.querySelectorAll('.port-dot')).toHaveLength(graph.edges.length * 2);
	});

	it('LB 카드 클릭은 raw TopologyLoadBalancer 를 넘기고 비제어 모드에서 눌린 상태가 된다', async () => {
		const { onSelectLoadBalancer, onSelectInstance, onSelectNetwork } = renderCanvas({ selectedId: undefined });
		await fireEvent.click(cardOf('lb-web')!);
		expect(onSelectLoadBalancer).toHaveBeenCalledTimes(1);
		expect(onSelectLoadBalancer.mock.calls[0][0]).toMatchObject({ id: 'lb-web', vip_address: '10.10.1.100' });
		expect(cardOf('lb-web')!.getAttribute('aria-pressed')).toBe('true');
		expect(onSelectInstance).not.toHaveBeenCalled();
		expect(onSelectNetwork).not.toHaveBeenCalled();
	});

	it('라우터 카드 pointerenter/leave 와 focus/blur 가 intent 콜백을 호출한다', async () => {
		const { onIntentRouter, onIntentInstance, onCancelIntent } = renderCanvas();
		const router = cardOf('rtr-edge')!;
		await fireEvent.pointerEnter(router);
		expect(onIntentRouter).toHaveBeenCalledWith('rtr-edge');
		expect(onCancelIntent).not.toHaveBeenCalled();
		await fireEvent.pointerLeave(router);
		expect(onCancelIntent).toHaveBeenCalledTimes(1);

		const vm = cardOf('vm-app-01')!;
		await fireEvent.focus(vm);
		expect(onIntentInstance).toHaveBeenCalledWith('vm-app-01');
		await fireEvent.blur(vm);
		expect(onCancelIntent).toHaveBeenCalledTimes(2);
	});

	it('selectedId prop 에 네트워크 id 를 주면 해당 스위치가 눌린 상태가 되고 무관한 카드는 흐려진다', () => {
		renderCanvas({ selectedId: 'net-app' });
		expect(cardOf('sw:net-app')!.getAttribute('aria-pressed')).toBe('true');
		expect(cardOf('sw:net-app')!.classList.contains('is-faded')).toBe(false);
		expect(cardOf('vm-app-01')!.classList.contains('is-faded')).toBe(false);
		expect(cardOf('vm-lab-01')!.classList.contains('is-faded')).toBe(true);
	});

	it("검색 '10.10.2.' 는 비매칭 카드를 흐리게 하고 결과 수를 알린다", async () => {
		renderCanvas();
		const input = screen.getByRole('searchbox', { name: '토폴로지 검색' });
		await fireEvent.input(input, { target: { value: '10.10.2.' } });
		expect(cardOf('vm-web-01')!.classList.contains('is-dim')).toBe(true);
		expect(cardOf('vm-app-01')!.classList.contains('is-dim')).toBe(false);
		expect(cardOf('vm-db-01')!.classList.contains('is-dim')).toBe(false);
		expect(cardOf('sw:net-app')!.classList.contains('is-dim')).toBe(false);
		const zoneApp = document.querySelector('rect[data-zone-net="net-app"]')!;
		const zoneWeb = document.querySelector('rect[data-zone-net="net-web"]')!;
		expect(zoneApp.classList.contains('is-match')).toBe(true);
		expect(zoneWeb.classList.contains('is-dim')).toBe(true);

		await fireEvent.keyDown(input, { key: 'Escape' });
		await waitFor(() => expect(cardOf('vm-web-01')!.classList.contains('is-dim')).toBe(false));
	});

	it('존 라벨 버튼이 가시 네트워크마다 있고 클릭하면 onSelectNetwork 를 호출한다', async () => {
		const { onSelectNetwork } = renderCanvas();
		const labels = screen.getAllByRole('button', { name: /^네트워크 .+ 선택$/ });
		const graph = buildGraph(makeFixture(), { projectId: P, showAll: false });
		expect(labels).toHaveLength(graph.nets.length);
		const app = labels.find((l) => l.getAttribute('data-zone-label') === 'net-app')!;
		expect(within(app).getByText('app-net')).toBeTruthy();
		expect(within(app).getByText('내부')).toBeTruthy();
		await fireEvent.click(app);
		expect(onSelectNetwork).toHaveBeenCalledWith('net-app');
		// 사용자 화면에서는 관리자 pill(VLAN/MTU)이 없다
		expect(within(app).queryByText(/^MTU /)).toBeNull();
	});

	it('트렁크 배지는 네트워크를 2개 이상 합칠 때만 그린다', () => {
		renderCanvas();
		const badges = Array.from(document.querySelectorAll<HTMLButtonElement>('button[data-trunk-badge]'));
		// 트렁크는 5개(edge-router: pub+web+app, transit-router: transit+app)지만
		// `trunkNetIds` 가 2개 이상인 것은 edge-router 의 provider uplink(web+app) 하나뿐이다.
		expect(badges).toHaveLength(1);
		const uplink = badges[0];
		expect(uplink.dataset.trunkBadge).toBe('trunk:rtr-edge>sw:net-pub');
		expect(uplink.textContent).toContain('▼ 19.8M');
		expect(uplink.textContent).toContain('▲ 8.0M');

		// tenant 트렁크는 `trunkNetIds` 가 `[netId]` 한 개라 `edgeRate` 가 `networks[netId]` 그대로다.
		// 배지를 그리면 바로 옆 스위치 카드와 **같은 숫자**를 두 번 찍는다 → 접는다.
		expect(badges.some((b) => b.dataset.trunkBadge === 'trunk:rtr-edge>sw:net-app')).toBe(false);
		// transit-router 의 uplink 도 하위 tenant 망이 net-app 하나뿐이라 같은 이유로 접힌다.
		expect(badges.some((b) => b.dataset.trunkBadge === 'trunk:rtr-transit>sw:net-transit')).toBe(false);

		// 접힌 값은 사라지지 않는다 — 스위치 카드가 그대로 들고 있다
		const swApp = document.querySelector<HTMLElement>('button[data-node-id="sw:net-app"]')!;
		expect(swApp.textContent).toContain('▼ 14.0M');

		// 선 자체와 그 설명(hit title)도 남는다 — 링크가 사라지는 게 아니다
		expect(document.querySelector('path[data-edge-key="trunk:rtr-transit>sw:net-transit"]')).toBeTruthy();
	});

	it('한 라우터가 provider 트렁크를 둘 이상 물어도 uplink 배지는 하나다', () => {
		const data = makeFixture();
		const edge = data.routers.find((r) => r.id === 'rtr-edge')!;
		// 게이트웨이(net-pub) 와 별개로 shared provider(net-transit) 에도 인터페이스를 문다
		edge.connected_subnet_ids = [...edge.connected_subnet_ids, 'sn-transit'];
		edge.interface_ips = [...edge.interface_ips, { ip_address: '198.51.100.9', subnet_id: 'sn-transit' }];
		renderCanvas({ data });
		const uplinks = Array.from(document.querySelectorAll<HTMLButtonElement>('button[data-trunk-badge]'))
			.filter((b) => (b.dataset.trunkBadge ?? '').startsWith('trunk:rtr-edge>') && b.textContent?.includes('하위망 합산'));
		// 두 provider 트렁크의 trunkNetIds 가 같아 **같은 합을 두 번** 찍게 된다 → 하나만 남긴다
		expect(uplinks).toHaveLength(1);
	});

	it('하위 tenant 망이 0개인 uplink 도 배지를 그리지 않는다', () => {
		const data = makeFixture();
		const other = data.routers.find((r) => r.id === 'rtr-other')!;
		other.connected_subnet_ids = [];
		other.interface_ips = [];
		renderCanvas({ data, showAll: true, projectId: null });
		// `trunkNetIds` 가 빈 배열이므로 일반 게이트(`length < 2`)가 잡는다 — 합칠 것이 없다
		expect(document.querySelector('button[data-trunk-badge="trunk:rtr-other>sw:net-pub"]')).toBeNull();
		// 선 자체는 남는다
		expect(document.querySelector('path[data-edge-key="trunk:rtr-other>sw:net-pub"]')).toBeTruthy();
	});

	it('배지 숨김 임계와 카드 compact 임계는 같은 배율이다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const seen = new Set<boolean>();
		for (let i = 0; i < 20; i++) {
			const k = viewOf().k;
			const hidden = document.querySelector<HTMLElement>('[data-badges]')!.dataset.badges === 'hidden';
			const compact = worldEl().dataset.lod === 'compact';
			// 두 임계가 어긋나면 카드는 `.node-sub` 가 통째로 숨겨졌는데 배지만 떠 있는
			// 배율 구간이 생긴다(구 0.45 vs 0.5). 값이 아니라 **일치**를 고정한다.
			expect(hidden, `k=${k}`).toBe(compact);
			seen.add(hidden);
			if (hidden) break;
			await fireWheel(viewport, { deltaY: 100, ctrlKey: true });   // ctrl+휠은 항상 확대·축소
			await flushFrame();
		}
		// 두 상태를 다 보지 못했으면 위 단정이 공허하다
		expect([...seen].sort()).toEqual([false, true]);
	});

	it('트렁크 굵기에 하한이 없다 — edgeIntensity 결과가 그대로 stroke-width 가 된다', () => {
		const data = makeFixture();
		const t = makeTraffic();
		t.networks['net-app'] = { rx_bps: 5e3, tx_bps: 4e3 };   // 하한이 있었다면 2.5 로 올라갔을 값
		const graph = buildGraph(data, { projectId: P, showAll: false });
		const appTrunk = graph.edges.find((e) => e.kind === 'trunk' && e.netId === 'net-app' && e.from === 'rtr-edge')!;
		const expected = edgeStyle(appTrunk, t, graph).width;
		expect(expected).toBeLessThan(2.5);
		renderCanvas({ data, traffic: t });
		const path = document.querySelector<SVGPathElement>(`path.edge[data-key="${appTrunk.key}"]`)!;
		expect(Number(path.style.strokeWidth)).toBe(expected);
		expect(Number(path.style.strokeWidth)).toBe(edgeIntensity(edgeStyle(appTrunk, t, graph).bps!).width);
	});

	it('**조용한 케이블은 계측 없는 케이블과 다르게 그려진다** (렌더 레벨)', () => {
		const t = makeTraffic();
		// vm-web-01 은 아주 조용하고, vm-web-03 은 표본 자체가 없다
		t.interfaces!['port-web-01-eth0'] = {
			instance_id: 'vm-web-01', network_id: 'net-web',
			mac_address: 'fa:16:3e:a1:00:11', rx_bps: 12, tx_bps: 8,
		};
		renderCanvas({ traffic: t });
		const w = (key: string) =>
			Number(document.querySelector<SVGPathElement>(`path.edge[data-key^="cable:${key}"]`)!.style.strokeWidth);
		const quiet = w('vm-web-01');
		const none = w('vm-web-03');
		expect(none).toBe(NO_TELEMETRY_STYLE.width);
		expect(quiet).toBeGreaterThan(none);
	});

	it('관리자 보기에서는 존 라벨에 세그먼트·MTU pill 이 붙는다', () => {
		const data = makeFixture();
		const pub = data.networks.find((n) => n.id === 'net-pub')!;
		pub.provider_network_type = 'vlan';
		pub.provider_segmentation_id = 120;
		pub.provider_physical_network = 'physnet1';
		renderCanvas({ data, adminView: true, storageScope: 'admin' });
		const labels = screen.getAllByRole('button', { name: /^네트워크 .+ 선택$/ });
		const pubLabel = labels.find((l) => l.getAttribute('data-zone-label') === 'net-pub')!;
		expect(within(pubLabel).getByText('VLAN 태그 120')).toBeTruthy();
		expect(within(pubLabel).getByText('MTU 1500')).toBeTruthy();
	});

	it('네트워크 이름/CIDR는 실제 chip 크기로 카드의 이름/IP와 분리되고 zoom·키보드 이동 뒤에도 유지된다', async () => {
		const original = HTMLElement.prototype.getBoundingClientRect;
		const measure = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
			if (this.hasAttribute('data-zone-label')) return { x: 0, y: 0, width: 280, height: 44, top: 0, left: 0, right: 280, bottom: 44, toJSON() {} };
			return original.call(this);
		});
		try {
			localStorage.setItem(layoutStorageKey('user', LABEL_COLLISION_PROJECT), JSON.stringify(LABEL_COLLISION_POSITIONS));
			renderCanvas({ data: makeLabelCollisionFixture(), projectId: LABEL_COLLISION_PROJECT, traffic: null });
			const assertSeparated = () => {
				const { panX, panY, k } = viewOf();
				const cards = nodeCards().map((el) => {
					const xy = /translate\((-?[\d.]+)px, (-?[\d.]+)px\)/.exec(el.style.transform)!;
					return { x: Number(xy[1]) * k + panX, y: Number(xy[2]) * k + panY, w: parseFloat(el.style.width) * k, h: parseFloat(el.style.height) * k };
				});
				const chips = [...document.querySelectorAll<HTMLElement>('[data-zone-label]')].map((el) => {
					expect(el.classList.contains('lbl-min')).toBe(false);
					return { x: parseFloat(el.style.getPropertyValue('--sx')), y: parseFloat(el.style.getPropertyValue('--sy')), w: 280, h: 44 };
				});
				expect(chips).toHaveLength(2);
				for (let i = 0; i < chips.length; i++) for (const b of [...cards, ...chips.slice(i + 1)]) {
					const a = chips[i];
					expect(a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h).toBe(false);
				}
			};
			await waitFor(assertSeparated);
			expect(document.querySelector('[data-zone-label="net-transit"] .zone-cidr')!.textContent).toBe('2001:db8:1234:5678::/64');
			for (let i = 0; i < 3; i++) {
				await fireEvent.keyDown(cardOf('vm-ci')!, { key: 'ArrowUp', shiftKey: true });
				await waitFor(assertSeparated);
				await fireWheel(screen.getByRole('application'), { deltaY: 100 });
				await flushFrame();
				await waitFor(assertSeparated);
			}
		} finally { measure.mockRestore(); }
	});

	it('Shift+화살표로 노드를 옮기면 수동 배치 칩이 나타나고 초기화하면 저장소까지 비운다', async () => {
		renderCanvas();
		const key = layoutStorageKey('user', P);
		expect(screen.queryByRole('button', { name: /^수동 배치 \d+개 · 초기화$/ })).toBeNull();
		const card = cardOf('vm-web-01')!;
		const before = card.style.transform;
		await fireEvent.keyDown(card, { key: 'ArrowRight', shiftKey: true });
		expect(card.style.transform).not.toBe(before);
		const chip = await screen.findByRole('button', { name: '수동 배치 1개 · 초기화' });
		expect(JSON.parse(localStorage.getItem(key) ?? '{}')).toHaveProperty('vm-web-01');

		await fireEvent.click(chip);
		await waitFor(() => expect(screen.queryByRole('button', { name: /^수동 배치/ })).toBeNull());
		expect(localStorage.getItem(key)).toBeNull();
		expect(card.style.transform).toBe(before);
	});

	it('저장된 수동 위치는 id 로 복원되고 사라진 id 는 정리된다', () => {
		const key = layoutStorageKey('user', P);
		localStorage.setItem(key, JSON.stringify({ 'vm-web-01': { x: 5, y: 7 }, 'vm-gone': { x: 1, y: 1 } }));
		renderCanvas();
		expect(cardOf('vm-web-01')!.style.transform).toBe('translate(5px, 7px)');
		expect(screen.getByRole('button', { name: '수동 배치 1개 · 초기화' })).toBeTruthy();
		expect(JSON.parse(localStorage.getItem(key) ?? '{}')).toEqual({ 'vm-web-01': { x: 5, y: 7 } });
	});

	it('트래픽 갱신은 위치를 바꾸지 않고 NIC 행·배지 문구만 바꾼다', async () => {
		const { rerender } = renderCanvas();
		const card = cardOf('vm-app-01')!;
		const before = card.style.transform;
		expect(within(card).getByText('↓14.0M ↑6.0M')).toBeTruthy();
		const t = makeTraffic();
		t.interfaces!['port-app-01-eth0'].rx_bps = 2.8e7;
		t.networks['net-app'].rx_bps += 1.4e7;
		await rerender({ data: makeFixture(), traffic: t, projectId: P, showAll: false });
		expect(within(cardOf('vm-app-01')!).getByText('↓28.0M ↑6.0M')).toBeTruthy();
		expect(cardOf('vm-app-01')!.style.transform).toBe(before);
	});

	it('구조 갱신으로 사라진 노드의 stale 호버는 캔버스를 흐리게 하지 않는다', async () => {
		const view = renderCanvas();
		await fireEvent.pointerEnter(cardOf('vm-lab-01')!);
		// 호버가 실제로 등록되어 무관한 카드가 흐려졌는지 먼저 확인한다(반대 단정이 공허해지지 않도록)
		expect(nodeCards().filter((c) => c.classList.contains('is-faded')).length).toBeGreaterThan(0);
		const trimmed = makeFixture();
		trimmed.instances = trimmed.instances.filter((i) => i.id !== 'vm-lab-01');
		await view.rerender({ data: trimmed, traffic: makeTraffic(), projectId: P, showAll: false });
		expect(cardOf('vm-lab-01')).toBeNull();
		expect(nodeCards().filter((c) => c.classList.contains('is-faded')).map((c) => c.dataset.nodeId)).toEqual([]);
	});

	it('핀치가 소비한 시퀀스의 세 번째 포인터는 선택을 발생시키지 않는다', async () => {
		const { onSelectInstance, onSelectNetwork } = renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const card = cardOf('vm-web-01')!;
		await firePointer('pointerdown', viewport, { pointerId: 1, clientX: 100, clientY: 100 });
		await firePointer('pointerdown', viewport, { pointerId: 2, clientX: 240, clientY: 160 });
		await firePointer('pointerdown', card, { pointerId: 3, clientX: 170, clientY: 130 });
		await firePointer('pointerup', viewport, { pointerId: 1, clientX: 100, clientY: 100 });
		await firePointer('pointerup', viewport, { pointerId: 2, clientX: 240, clientY: 160 });
		await firePointer('pointerup', card, { pointerId: 3, clientX: 170, clientY: 130 });
		expect(onSelectInstance).not.toHaveBeenCalled();
		expect(onSelectNetwork).not.toHaveBeenCalled();
		// 대조군: 같은 배선으로 단일 포인터 시퀀스는 선택을 호출한다
		await firePointer('pointerdown', card, { pointerId: 4, clientX: 170, clientY: 130 });
		await firePointer('pointerup', card, { pointerId: 4, clientX: 170, clientY: 130 });
		expect(onSelectInstance).toHaveBeenCalledWith('vm-web-01');
		expect(onSelectInstance).toHaveBeenCalledTimes(1);
	});

	it('드래그가 핀치로 중단되면 대기 중인 위치 프레임을 버린다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const card = cardOf('vm-web-01')!;
		const before = card.style.transform;
		// 마우스로 드래그를 시작해 임계값을 넘기면 다음 rAF 프레임에 반영될 위치가 예약된다
		await firePointer('pointerdown', card, { pointerId: 1, clientX: 100, clientY: 100 });
		await fireEvent(viewport, pointerMove({ pointerId: 1, clientX: 220, clientY: 180 }));
		// 두 번째 포인터가 내려와 핀치로 승격되면 그 예약 프레임은 폐기되어야 한다
		await firePointer('pointerdown', viewport, { pointerId: 2, clientX: 320, clientY: 260 });
		// 예약 프레임을 실제로 흘려보낸다(정리되지 않았다면 여기서 위치가 어긋난다)
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));
		expect(cardOf('vm-web-01')!.style.transform).toBe(before);
		// 핀도 만들어지지 않는다(중단된 드래그는 확정되지 않는다)
		expect(screen.queryByRole('button', { name: /^수동 배치/ })).toBeNull();
	});

	it('다른 블럭 위에 놓으면 겹치지 않는 가까운 자리로 밀려나고 그 좌표가 저장된다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const rectOf = (id: string) => {
			const el = cardOf(id)!;
			const m = /translate\((-?[\d.]+)px, (-?[\d.]+)px\)/.exec(el.style.transform)!;
			return { x: Number(m[1]), y: Number(m[2]), w: parseFloat(el.style.width), h: parseFloat(el.style.height) };
		};
		const target = rectOf('vm-web-01');
		const start = rectOf('vm-web-02');
		// vm-web-02 를 vm-web-01 위로 정확히 끌어다 놓는다(월드 좌표 = 화면 좌표, k=1 · pan=0 가 아닐 수 있어 델타로 옮긴다)
		const dx = target.x - start.x, dy = target.y - start.y;
		const card = cardOf('vm-web-02')!;
		await firePointer('pointerdown', card, { pointerId: 1, clientX: 100, clientY: 100 });
		await fireEvent(viewport, pointerMove({ pointerId: 1, clientX: 100 + dx, clientY: 100 + dy }));
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));
		await firePointer('pointerup', viewport, { pointerId: 1, clientX: 100 + dx, clientY: 100 + dy });

		const dropped = rectOf('vm-web-02');
		const fixed = rectOf('vm-web-01');
		// 겹치지 않는다
		expect(dropped.x < fixed.x + fixed.w && fixed.x < dropped.x + dropped.w
			&& dropped.y < fixed.y + fixed.h && fixed.y < dropped.y + dropped.h).toBe(false);
		// 밀려난 자리는 원래 자리도, 놓은 자리도 아니다(실제로 옮겨졌다)
		expect({ x: dropped.x, y: dropped.y }).not.toEqual({ x: target.x, y: target.y });
		// 저장되는 것은 밀려난 자리가 아니라 사용자가 놓은 자리(의도)다.
		// 해소 결과를 저장하면 구조가 바뀔 때마다 그 값을 다시 해소해 핀이 조금씩 걸어간다.
		const saved = JSON.parse(localStorage.getItem(layoutStorageKey('user', P)) ?? '{}');
		expect(saved['vm-web-02']).toBeTruthy();
		expect(saved['vm-web-02']).not.toEqual({ x: dropped.x, y: dropped.y });
		// 그 저장값은 실제로 겹치는 자리 — 즉 놓은 자리 그대로다
		const sv = saved['vm-web-02'];
		expect(sv.x < fixed.x + fixed.w && fixed.x < sv.x + dropped.w
			&& sv.y < fixed.y + fixed.h && fixed.y < sv.y + dropped.h).toBe(true);
	});

	it('연결선 굵기가 사용량을 연속으로 반영한다(4단계 계단이 아니다)', () => {
		renderCanvas();
		const widths = [...document.querySelectorAll<SVGPathElement>('path.edge[data-key]')]
			.filter((p) => /^(cable|trunk):/.test(p.getAttribute('data-key') ?? ''))
			.map((p) => Number(p.style.strokeWidth))
			.filter((w) => Number.isFinite(w) && w > 0);
		expect(widths.length).toBeGreaterThan(3);
		// 앵커값 집합. 트래픽이 붙은 선 중 적어도 하나는 이 집합 밖(보간값)이어야 한다.
		const steps = new Set([1.5, 1.8, 2.7, 3.6, 4.5]);
		expect(widths.some((w) => !steps.has(w))).toBe(true);
		// 모든 굵기는 "계측 없음"(1.5)과 포화 상한(4.5) 사이에 있다
		for (const w of widths) {
			expect(w).toBeGreaterThanOrEqual(1.5);
			expect(w).toBeLessThanOrEqual(4.5);
		}
		// 트렁크 굵기 하한이 없으므로 트렁크가 무조건 가장 굵지는 않다
		const trunkW = [...document.querySelectorAll<SVGPathElement>('path.edge[data-key^="trunk:"]')]
			.map((p) => Number(p.style.strokeWidth));
		const cableW = [...document.querySelectorAll<SVGPathElement>('path.edge[data-key^="cable:"]')]
			.map((p) => Number(p.style.strokeWidth));
		expect(Math.max(...cableW)).toBeGreaterThan(Math.min(...trunkW));
	});

	it('휠은 장치를 가리지 않고 확대·축소한다 — 트랙패드 모양 이벤트도 마찬가지', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		// 아래 넷은 모두 예전 휴리스틱이 "트랙패드 = 이동"으로 분류하던 프로파일이다.
		// 장치 추정을 버렸으므로 이제 전부 확대·축소다(실제 마우스에서 확대가 안 되던 원인).
		for (const profile of [
			{ deltaX: 40, deltaY: 120 },        // 가로 성분 있음
			{ deltaY: 4.5 },                    // 소수점 — macOS 는 마우스 휠에도 이렇게 보낸다
			{ deltaY: 3 },                      // 한 자릿수
			{ deltaY: -53, wheelDeltaY: 64 },   // 고해상도 휠(120 배수 아님)
		]) {
			const before = viewOf();
			await fireWheel(viewport, profile);
			await flushFrame();
			const after = viewOf();
			const label = JSON.stringify(profile);
			expect(after.k, label).not.toBe(before.k);
			// 아래로 굴리면 축소, 위로 굴리면 확대
			expect(after.k > before.k, label).toBe(profile.deltaY < 0);
		}
	});

	it('휠 버튼(가운데) 드래그는 노드 위에서 눌러도 화면만 이동한다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const card = cardOf('vm-web-01')!;
		const cardBefore = card.style.transform;
		const before = viewOf();
		// 노드 카드 위에서 휠 버튼을 누른다 — 왼쪽 버튼이었다면 노드 드래그가 걸린다
		await firePointer('pointerdown', card, { pointerId: 1, clientX: 100, clientY: 100, button: 1 });
		await fireEvent(viewport, pointerMove({ pointerId: 1, clientX: 160, clientY: 140 }));
		await flushFrame();
		const after = viewOf();
		// 뷰가 커서를 따라 이동하고 배율은 그대로다
		expect(after.k).toBe(before.k);
		expect(after.panX).toBe(before.panX + 60);
		expect(after.panY).toBe(before.panY + 40);
		// 노드는 제자리에 있고 수동 배치 핀도 생기지 않는다
		expect(cardOf('vm-web-01')!.style.transform).toBe(cardBefore);
		await firePointer('pointerup', viewport, { pointerId: 1, clientX: 160, clientY: 140, button: 1 });
		expect(screen.queryByRole('button', { name: /^수동 배치/ })).toBeNull();
	});

	it('휠 버튼을 움직이지 않고 떼면 선택도 선택 해제도 하지 않는다', async () => {
		const onSelectInstance = vi.fn();
		renderCanvas({ onSelectInstance });
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		// 먼저 왼쪽 클릭으로 선택해 둔다
		await firePointer('pointerdown', cardOf('vm-web-01')!, { pointerId: 1, clientX: 100, clientY: 100 });
		await firePointer('pointerup', viewport, { pointerId: 1, clientX: 100, clientY: 100 });
		expect(onSelectInstance).toHaveBeenCalledTimes(1);
		const selected = cardOf('vm-web-01')!.getAttribute('aria-pressed');

		// 배경에서 휠 버튼을 눌렀다 떼도 선택이 풀리지 않아야 한다(왼쪽 버튼이면 clearSelection 이다)
		await firePointer('pointerdown', viewport, { pointerId: 2, clientX: 400, clientY: 400, button: 1 });
		await firePointer('pointerup', viewport, { pointerId: 2, clientX: 400, clientY: 400, button: 1 });
		expect(cardOf('vm-web-01')!.getAttribute('aria-pressed')).toBe(selected);
		expect(onSelectInstance).toHaveBeenCalledTimes(1);
	});

	it('한 프레임에 들어온 휠 델타는 마지막 값이 아니라 합산되어 적용된다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		// 클램프에 걸리면 누적이 아닌 이유로 값이 맞아버린다 — 단정의 전제를 먼저 고정한다
		expect(before.k * Math.exp(-0.36)).toBeGreaterThan(K_MIN);
		// 관성 스크롤은 한 프레임에 여러 이벤트를 보낸다 → pendingView 에 누적되어야 한다.
		// 마지막 값만 적용되면 배율이 한 번치(exp(-0.18))만 줄어든다.
		await fireWheel(viewport, { deltaY: 120 });
		await fireWheel(viewport, { deltaY: 120 });
		await flushFrame();
		expect(viewOf().k).toBeCloseTo(before.k * Math.exp(-0.18) * Math.exp(-0.18), 6);
	});

	it('페이지 단위 휠(deltaMode 2) 한 칸이 줌 전 구간을 건너뛰지 않는다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		// unit 이 뷰포트 높이(420~820)라 상한이 없으면 exp(-820*0.0015)=0.29 배 → 한 번에 K_MIN 으로 처박힌다
		await fireWheel(viewport, { deltaY: 1, deltaMode: 2 });
		await flushFrame();
		const after = viewOf();
		expect(after.k).toBeLessThan(before.k);          // 축소는 된다
		expect(after.k).toBeGreaterThan(K_MIN);          // 바닥까지 가지는 않는다
		// 이벤트 하나가 배율을 1.45배(= exp(250*0.0015)) 넘게 바꾸지 못한다
		expect(before.k / after.k).toBeLessThanOrEqual(Math.exp(250 * 0.0015) + 1e-9);
	});

	it('순수 가로 휠은 배율을 건드리지 않고 가로로만 이동한다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		// deltaY 가 0 이면 exp(0)=1 이라 예전에는 배율도 위치도 그대로인 채 아무 일도 없었다
		await fireWheel(viewport, { deltaX: 60, deltaY: 0 });
		await flushFrame();
		const after = viewOf();
		expect(after.k).toBe(before.k);
		expect(after.panX).toBe(before.panX - 60);
		expect(after.panY).toBe(before.panY);
	});

	it('ctrl+휠(트랙패드 핀치)은 확대하고 브라우저 페이지 줌으로 새지 않는다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		const ev = new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: -100, ctrlKey: true, clientX: 200, clientY: 200 });
		await fireEvent(viewport, ev);
		await flushFrame();
		expect(viewOf().k).toBeGreaterThan(before.k);
		// preventDefault 가 빠지면 캔버스가 아니라 브라우저 전체가 확대된다
		expect(ev.defaultPrevented).toBe(true);
	});

	it('비표준 wheelDeltaY 값이 있는 세로 휠도 커서 기준으로 확대·축소한다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		// 비표준 wheelDeltaY 와 무관하게 세로 deltaY 의 부호로 커서 기준 줌을 결정한다.
		await fireWheel(viewport, { deltaY: -100, wheelDeltaY: 120 });
		await flushFrame();
		const after = viewOf();
		expect(after.k).toBeGreaterThan(before.k);
		expect(after.panX).toBeCloseTo(200 * (1 - after.k), 4);
	});

	it('줄 단위(deltaMode=1) 휠은 줄→픽셀 정규화 후 확대한다', async () => {
		// deltaMode 는 장치 판별이 아니라 델타 크기의 단위만 지정한다.
		const lines = (() => {
			renderCanvas();
			const vp = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
			return { vp, before: viewOf() };
		})();
		await fireWheel(lines.vp, { deltaY: -3, deltaMode: 1 });
		await flushFrame();
		const byLines = viewOf().k;
		expect(byLines).toBeGreaterThan(lines.before.k);
		cleanup();

		// 3줄 × 16px = 48px 과 같은 배율이어야 한다(정규화가 빠지면 3px 로 계산돼 거의 변하지 않는다)
		renderCanvas();
		const vp2 = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		await fireWheel(vp2, { deltaY: -48, wheelDeltaY: 120 });
		await flushFrame();
		expect(viewOf().k).toBeCloseTo(byLines, 6);
	});

	it('Ctrl(⌘)+휠은 커서 기준으로 확대·축소한다', async () => {
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const before = viewOf();
		await fireWheel(viewport, { deltaY: -120, ctrlKey: true });
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));
		const zoomedIn = viewOf();
		expect(zoomedIn.k).toBeGreaterThan(before.k);
		// 커서(200,200) 아래 지점이 고정된다: panX = sx - (sx - panX) * (k2/k), jsdom rect 는 0 이므로 200*(1-k2)
		expect(zoomedIn.panX).toBeCloseTo(200 * (1 - zoomedIn.k), 4);
		expect(zoomedIn.panY).toBeCloseTo(200 * (1 - zoomedIn.k), 4);
		await fireWheel(viewport, { deltaY: 240, metaKey: true });
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(null))));
		expect(viewOf().k).toBeLessThan(zoomedIn.k);
	});

	it('존을 300ms 안에 두 번 누르면 네트워크 선택은 한 번만 발생한다', async () => {
		const { onSelectNetwork } = renderCanvas();
		const zone = () => document.querySelector<SVGRectElement>('rect[data-zone-net="net-app"]')!;
		await firePointer('pointerdown', zone(), { pointerId: 1, clientX: 300, clientY: 300 });
		await firePointer('pointerup', zone(), { pointerId: 1, clientX: 300, clientY: 300 });
		expect(onSelectNetwork).toHaveBeenCalledTimes(1);
		expect(onSelectNetwork).toHaveBeenCalledWith('net-app');
		// 두 번째 pointerup 은 판정에서 제외되고 dblclick 의 fitZone 만 남는다
		await firePointer('pointerdown', zone(), { pointerId: 1, clientX: 300, clientY: 300 });
		await firePointer('pointerup', zone(), { pointerId: 1, clientX: 300, clientY: 300 });
		expect(onSelectNetwork).toHaveBeenCalledTimes(1);
	});

	it('존 라벨 aria-pressed 는 선택만 반영하고 호버 강조는 시각 클래스로만 남는다', async () => {
		const view = renderCanvas();
		const label = (netId: string) => document.querySelector<HTMLButtonElement>(`button[data-zone-label="${netId}"]`)!;
		await fireEvent.pointerEnter(cardOf('vm-app-01')!);
		// 호버 파생 강조(is-active)는 켜지지만 aria-pressed 는 여전히 false 다
		expect(label('net-app').classList.contains('is-active')).toBe(true);
		expect(label('net-app').getAttribute('aria-pressed')).toBe('false');
		expect(label('net-mgmt').getAttribute('aria-pressed')).toBe('false');
		await view.rerender({ data: makeFixture(), traffic: makeTraffic(), projectId: P, showAll: false, selectedId: 'net-app' });
		expect(label('net-app').getAttribute('aria-pressed')).toBe('true');
		expect(label('net-web').getAttribute('aria-pressed')).toBe('false');
	});

	it('FIP 을 가진 VM 을 호버하면 그 FIP 의 외부망 존·라벨도 함께 강조된다', async () => {
		renderCanvas();
		const label = (netId: string) => document.querySelector<HTMLButtonElement>(`button[data-zone-label="${netId}"]`)!;
		const zone = (netId: string) => document.querySelector<SVGRectElement>(`rect[data-zone-net="${netId}"]`)!;
		expect(label('net-pub').classList.contains('is-active')).toBe(false);
		// bastion-01 은 net-transit·net-web NIC + net-pub FIP 을 갖는다 → FIP 선이 향하는 net-pub 도 활성이어야 한다
		await fireEvent.pointerEnter(cardOf('vm-bastion-01')!);
		expect(label('net-pub').classList.contains('is-active')).toBe(true);
		expect(zone('net-pub').classList.contains('is-active')).toBe(true);
		// FIP 이 없는 VM 은 외부망을 강조하지 않는다
		await fireEvent.pointerLeave(cardOf('vm-bastion-01')!);
		await fireEvent.pointerEnter(cardOf('vm-app-01')!);
		expect(label('net-pub').classList.contains('is-active')).toBe(false);
	});

	it('비제어 모드에서 같은 카드를 다시 누르면 선택이 해제된다', async () => {
		const { onSelectInstance } = renderCanvas({ selectedId: undefined });
		await fireEvent.click(cardOf('vm-web-01')!);
		expect(cardOf('vm-web-01')!.getAttribute('aria-pressed')).toBe('true');
		await fireEvent.click(cardOf('vm-web-01')!);
		expect(cardOf('vm-web-01')!.getAttribute('aria-pressed')).toBe('false');
		// 부모도 같은 콜백으로 패널을 닫도록 두 번 발화한다
		expect(onSelectInstance).toHaveBeenCalledTimes(2);
		expect(onSelectInstance.mock.calls.every((c) => c[0] === 'vm-web-01')).toBe(true);
	});

	it('connection animation defaults off and requires explicit opt-in; absent path API produces no dots', async () => {
		renderCanvas();
		const chk = screen.getByRole('checkbox');
		expect((chk as HTMLInputElement).checked).toBe(false);
		await fireEvent.click(chk);
		expect((chk as HTMLInputElement).checked).toBe(true);
		expect(document.querySelectorAll('.flow-dot')).toHaveLength(0);
	});

	it('onConnect 미전달 시 link handle이 렌더링되지 않는다', () => {
		renderCanvas({ editable: false });
		expect(document.querySelector('[data-link-handle]')).toBeNull();
	});

	it('onConnect 전달 시 핸들 드래그 앤 드롭으로 연결 요청을 발생시킨다', async () => {
		const onConnect = vi.fn();
		renderCanvas({ onConnect, editable: true });

		const vmCard = cardOf('vm-web-01')!;
		const handle = vmCard.querySelector<HTMLSpanElement>('[data-link-handle]')!;
		expect(handle).not.toBeNull();

		const initialTransform = vmCard.style.transform;

		// 포인터 다운: 드래그 시작
		firePointer('pointerdown', handle, { pointerId: 1, clientX: 10, clientY: 10 });
		expect(document.querySelector('.layer-link .edge-link')).not.toBeNull();
		expect(document.querySelector('.edge-link')!.getAttribute('d')).not.toMatch(/[CQAST]/i);
		expect(document.querySelector('.link-endpoint')).not.toBeNull();
		expect(cardOf('sw:net-app')!.classList.contains('is-link-target')).toBe(true);
		expect(cardOf('rtr-edge')!.classList.contains('is-faded')).toBe(true);

		// 타깃 스위치로 이동
		const swCard = cardOf('sw:net-app')!;
		fireEvent(swCard, pointerMove({ pointerId: 1, clientX: 300, clientY: 300 }));
		expect(document.querySelector('.edge-link.is-snapped')).not.toBeNull();
		expect(document.querySelector('.edge-link.is-snapped')!.getAttribute('d')).not.toMatch(/[CQAST]/i);

		// 포인터 업: 연결 요청 완료
		firePointer('pointerup', swCard, { pointerId: 1, clientX: 300, clientY: 300 });
		expect(onConnect).toHaveBeenCalledTimes(1);
		expect(onConnect).toHaveBeenCalledWith({
			kind: 'vm-net',
			instanceId: 'vm-web-01',
			instanceName: expect.any(String),
			networkId: 'net-app',
			networkName: expect.any(String),
		});

		// 노드 위치는 불변이며 러버밴드는 사라짐
		expect(vmCard.style.transform).toBe(initialTransform);
		expect(document.querySelector('.layer-link .edge-link')).toBeNull();
	});

	it('핸들 드래그 중 Escape를 누르면 연결이 취소된다', () => {
		const onConnect = vi.fn();
		renderCanvas({ onConnect, editable: true });

		const handle = cardOf('vm-web-01')!.querySelector<HTMLSpanElement>('[data-link-handle]')!;
		firePointer('pointerdown', handle, { pointerId: 1, clientX: 10, clientY: 10 });
		expect(document.querySelector('.layer-link .edge-link')).not.toBeNull();

		const viewport = document.querySelector<HTMLDivElement>('.viewport')!;
		fireEvent.keyDown(viewport, { key: 'Escape' });

		expect(document.querySelector('.layer-link .edge-link')).toBeNull();
		expect(onConnect).not.toHaveBeenCalled();
	});

	it('유효하지 않은 카드에 드롭하면 onConnect를 호출하지 않는다', () => {
		const onConnect = vi.fn();
		renderCanvas({ onConnect, editable: true });

		const handle = cardOf('vm-web-01')!.querySelector<HTMLSpanElement>('[data-link-handle]')!;
		firePointer('pointerdown', handle, { pointerId: 1, clientX: 10, clientY: 10 });

		const invalidCard = cardOf('vm-app-01')!;
		firePointer('pointerup', invalidCard, { pointerId: 1, clientX: 300, clientY: 300 });

		expect(onConnect).not.toHaveBeenCalled();
	});

	it('pendingLink 전달 시 점선 고스트 케이블(.edge-pending)이 렌더링된다', () => {
		renderCanvas({
			pendingLink: {
				kind: 'vm-net',
				instanceId: 'vm-web-01',
				instanceName: 'web-01',
				networkId: 'net-app',
				networkName: 'app-net',
			},
		});
		expect(document.querySelectorAll('.layer-link .edge-pending')).toHaveLength(1);
		expect(document.querySelector('.edge-pending')!.getAttribute('d')).not.toMatch(/[CQAST]/i);
	});

	it('onCreate 전달 시 툴바에 리소스 생성 버튼이 노출되고 클릭 시 컨텍스트와 함께 호출된다', async () => {
		const onCreate = vi.fn();
		renderCanvas({ onCreate });

		const addInstanceBtn = screen.getByRole('button', { name: '+ 인스턴스' });
		expect(addInstanceBtn).not.toBeNull();

		// 스위치 카드 선택
		await fireEvent.click(cardOf('sw:net-app')!);

		// 인스턴스 생성 버튼 클릭
		await fireEvent.click(addInstanceBtn);
		expect(onCreate).toHaveBeenCalledWith('instance', {
			networkId: 'net-app',
			networkName: expect.any(String),
		});
	});
});

describe('TopologyCanvas 모션', () => {
	/** 월드 안 진입 흔적: 노드·존·포트 페이드, 실선 draw-in(pathLength), HUD 페이드 */
	const entranceMarks = () =>
		document.querySelectorAll('.topology-world .motion-fade, .topology-world .motion-draw, .hud.motion-fade').length +
		[...document.querySelectorAll('path.edge')].filter((p) => p.hasAttribute('pathLength')).length;
	const reducedMotion = () =>
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: query === REDUCED_MOTION_QUERY,
			media: query,
			addEventListener() {},
			removeEventListener() {},
		}));

	beforeEach(() => {
		localStorage.clear();
	});
	afterEach(() => {
		cleanup();
		vi.useRealTimers();
		vi.unstubAllGlobals();
		localStorage.clear();
	});

	it('첫 그래프 도착에만 노드·존이 페이드하고 실선이 그려지며, 진입 뒤 데이터 갱신은 다시 재생하지 않는다', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
		const view = renderCanvas();
		expect(cardOf('vm-web-01')!.classList.contains('motion-fade')).toBe(true);
		expect(document.querySelector('rect[data-zone-net="net-app"]')!.classList.contains('motion-fade')).toBe(true);
		const drawn = [...document.querySelectorAll<SVGPathElement>('path.edge.motion-draw')];
		expect(drawn.length).toBeGreaterThan(0);
		// draw-in 은 대시가 없는 실선에만: 점선은 페이드로 들어온다
		expect(drawn.every((p) => p.getAttribute('pathLength') === '1' && !p.style.strokeDasharray)).toBe(true);

		await vi.advanceTimersByTimeAsync(TOPOLOGY_ENTRANCE_MS);
		await view.rerender({ data: makeFixture(), traffic: makeTraffic(), projectId: P, showAll: false });
		expect(nodeCards().length).toBeGreaterThan(0);
		expect(entranceMarks()).toBe(0);
	});

	it('진입 창 중 데이터 갱신도 draw-in 과 페이드를 종료한다', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
		const view = renderCanvas();
		expect(entranceMarks()).toBeGreaterThan(0);
		await view.rerender({ data: makeFixture(), traffic: makeTraffic(), projectId: P, showAll: false });
		expect(nodeCards().length).toBeGreaterThan(0);
		expect(entranceMarks()).toBe(0);
	});

	it('reduced-motion 이면 진입 모션이 없고 확대 버튼은 카메라 전환 없이 바로 도착한다', async () => {
		reducedMotion();
		renderCanvas();
		expect(entranceMarks()).toBe(0);
		await fireEvent.click(screen.getByRole('button', { name: '확대' }));
		await waitFor(() => expect(viewOf().k).toBeCloseTo(1.2));
	});

	it('확대 버튼은 프레임에 걸쳐 카메라를 옮기고, 직접 조작(포인터)이 시작되면 그 자리에서 멈춘다', async () => {
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame', 'performance'] });
		renderCanvas();
		const viewport = screen.getByRole('application', { name: '네트워크 토폴로지 캔버스' });
		const zoomIn = screen.getByRole('button', { name: '확대' });

		await fireEvent.click(zoomIn);
		expect(viewOf().k).toBe(1);
		await vi.advanceTimersByTimeAsync(MOTION_DURATION_MS.panel + 50);
		expect(viewOf().k).toBeCloseTo(1.2);

		await fireEvent.click(zoomIn);
		await vi.advanceTimersByTimeAsync(50);
		const mid = viewOf().k;
		expect(mid).toBeGreaterThan(1.2);
		expect(mid).toBeLessThan(1.44);
		await firePointer('pointerdown', viewport, { pointerId: 1, clientX: 10, clientY: 10 });
		await vi.advanceTimersByTimeAsync(MOTION_DURATION_MS.data);
		expect(viewOf().k).toBe(mid);
		await firePointer('pointerup', viewport, { pointerId: 1, clientX: 10, clientY: 10 });
	});
});
