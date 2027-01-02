<script lang="ts">
	import RichText from '$lib/i18n/RichText.svelte';
	import { t } from '$lib/i18n/ns/topology';
	// 캔버스형 토폴로지 뷰. 순수 모듈(topologyGraph/topologyLayout)에 파생을 맡기고 이 컴포넌트는
	// 상호작용(팬/줌/드래그/검색/선택)과 DOM 배선만 담당한다. 콜백 계약은 GlobalTopology 와 동일하며 onSelectNetwork 만 추가된다.
	import { onMount, untrack, tick } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import Button from '$lib/components/ui/Button.svelte';
	import { MOTION_DURATION_MS, REDUCED_MOTION_QUERY } from '$lib/design/tokens';
	import type { TopologyData, TopologyLoadBalancer, TopologyTraffic } from '$lib/types/topology';
	import { prefersReducedMotion } from '$lib/utils/motion';
	import { fmtRate, fmtRateShort, KIND_LABEL, NET_KIND_LABEL, clamp } from './canvasHelpers';
	import CanvasEdgeLayer, { type EdgeRenderItem } from './CanvasEdgeLayer.svelte';
	import CanvasHud, { type HudBadgeItem, type HudLabelItem } from './CanvasHud.svelte';
	import CanvasNodeCard from './CanvasNodeCard.svelte';
	import CanvasToolbar from './CanvasToolbar.svelte';
	import CanvasOwnershipOverview from './CanvasOwnershipOverview.svelte';
	import CanvasLegend from './CanvasLegend.svelte';
	import CanvasZoneLayer, { type ZoneRenderItem } from './CanvasZoneLayer.svelte';
	import CanvasDomainLayer from './CanvasDomainLayer.svelte';
	import { domainGroupLabel } from '../domainGroups';
	import { clearManualPositions, layoutStorageKey, loadManualPositions, saveManualPositions, type LayoutScope } from './layoutStorage';
	import {
		assignTenantColors,
		buildGraph,
		buildMemberEdges,
		colorOfNet,
		edgeRate,
		edgeStyle,
		allocateFlowDots,
		flowStreams,
		isUplinkTrunk,
		matchesQuery,
		relatedSet,
		switchId,
		trunkNetIds,
	} from './topologyGraph';
	import { FIT_K_MAX, K_MAX, K_MIN, applyManualPositions, autoLayout, center, computeGeometry, contentBounds, orthogonal, fitTransform, nodeBounds, packDomainGroups, resolveManualOverlap, sideFor, slotAnchor, zoomAt as zoomAtPure } from './topologyLayout';
	import type { CanvasEdge, CanvasNet, EdgeStyle, ManualPositions, Pt, Rect, Side, ViewState } from './types';
	import { createViewport, easeEmphasized, interpolateView } from './viewport.svelte';
	import { createRefitTrigger } from '$lib/utils/surfaceRefit';
	import { createFirstArrival, enterStep } from '../firstArrival.svelte';
	import { canLink, linkRequest, type TopologyLinkRequest } from './link-types';
	import { canStartLink, linkTargets, resolveLink, type LinkRequest } from './topologyLink';
	import type { CreateKind } from './CanvasToolbar.svelte';

	interface Props {
		data: TopologyData;
		traffic?: TopologyTraffic | null;
		projectId?: string | null;
		showAll?: boolean;
		arrivalScope?: string;
		/** 부모가 전달하면 controlled(GlobalTopology 와 동일). 네트워크 id 를 주면 해당 스위치를 강조한다. */
		selectedId?: string | null;
		/** 관리자 화면: 존 라벨에 VLAN/VXLAN·MTU pill 표시 */
		adminView?: boolean;
		/** 사용자 토폴로지에서만 실제 OpenStack 변경을 노출한다. */
		editable?: boolean;
		storageScope?: LayoutScope;
		onSelectInstance?: (id: string) => void;
		onSelectRouter?: (id: string) => void;
		onSelectLoadBalancer?: (lb: TopologyLoadBalancer) => void;
		onSelectNetwork?: (networkId: string) => void;
		onConnect?: (req: LinkRequest) => void;
		pendingLink?: LinkRequest | null;
		onCreate?: (kind: CreateKind, ctx: { networkId: string | null; networkName: string | null }) => void;
		onCreateCable?: (request: TopologyLinkRequest) => void | Promise<void>;
		onCreateNetwork?: () => void;
		onCreateRouter?: () => void;
		onCreateInstance?: (networkId: string | null) => void;
		onCreateLoadBalancer?: () => void;
		onCreateDatabase?: () => void;
		onIntentInstance?: (id: string) => void;
		onIntentRouter?: (id: string) => void;
		onCancelIntent?: () => void;

	}
	let {
		data,
		traffic = null,
		projectId = null,
		showAll = false,
		arrivalScope = projectId ?? '',
		selectedId: selectedIdProp = undefined,
		adminView = false,
		editable = false,
		storageScope = 'user',
		onSelectInstance,
		onSelectRouter,
		onSelectLoadBalancer,
		onSelectNetwork,
		onConnect,
		pendingLink = null,
		onCreate,
		onCreateCable,
		onCreateNetwork,
		onCreateRouter,
		onCreateInstance,
		onCreateLoadBalancer,
		onCreateDatabase,
		onIntentInstance,
		onIntentRouter,
		onCancelIntent,
	}: Props = $props();

	// ───────── 그래프·자동 배치(구조 변경에만 반응, traffic 은 읽지 않는다)
	const built = $derived.by(() => {
		const graph = buildGraph(data, { projectId, showAll, adminView });
		const layout = autoLayout(graph);
		assignTenantColors(graph, [...layout.order.lower, ...layout.order.solo]);
		return { graph, layout };
	});
	const graph = $derived(built.graph);
	const layout = $derived(built.layout);
	const storageKey = $derived(layoutStorageKey(storageScope, projectId));

	let query = $state('');
	let ownershipOverview = $state(false);
	let legendOpen = $state(false);
	$effect(() => {
		void storageScope; void arrivalScope; void projectId;
		ownershipOverview = adminView && showAll;
	});
	async function leaveOverview(): Promise<boolean> {
		const scope = storageKey;
		ownershipOverview = false;
		await tick();
		if (scope !== storageKey || ownershipOverview) return false;
		const { w, h } = measure();
		vw = w;
		vh = h;
		if (needsInitialFit && w > 0 && h > 0) {
			needsInitialFit = false;
			fitAll(false);
		}
		return true;
	}
	function withVisibleGraph(action: () => void) {
		if (!ownershipOverview) { action(); return; }
		void leaveOverview().then((ready) => { if (ready) action(); });
	}
	async function openResource(id: string) {
		if (!await leaveOverview() || !graph.nodes.has(id)) return;
		if (selectedId !== id) select(id);
		focusNode(id, 0.65, 1.2);
		viewportEl?.focus({ preventScroll: true });
	}
	// ───────── 진입 모션: 스코프(저장 범위·프로젝트·전체 보기)별 첫 그래프 도착에만. 자동 갱신·드래그·검색·카메라 이동은 다시 켜지 않는다.
	const arrival = createFirstArrival({
		scope: () => `${storageScope}|${arrivalScope}`,
		data: () => data,
		filter: () => `${projectId ?? ''}|${showAll}|${query}`,
		ready: () => graph.nodes.size > 0,
	});
	/** 진입 cascade 단계: 자동 배치의 위→아래 줄 순서(상한 MOTION_STAGGER_LIMIT). 진입 창 밖에서는 만들지 않는다. */
	const enterBands = $derived.by(() => {
		if (!arrival.active) return null;
		const rows = [...new Set([...layout.pos.values()].map((r) => Math.round(r.y)))].sort((a, b) => a - b);
		const rank = new Map(rows.map((y, i) => [y, enterStep(i)]));
		const bands = new Map<string, number>();
		for (const [id, r] of layout.pos) bands.set(id, rank.get(Math.round(r.y)) ?? 0);
		return bands;
	});

	/** 현재 노드 위치(수동 배치 반영). 드래그는 항목 단위로 갱신해 해당 카드만 다시 그린다. */
	const pos = new SvelteMap<string, Rect>();
	let manual = $state<ManualPositions>({});
	const manualCount = $derived(Object.keys(manual).length);
	let lastStorageKey: string | null = null;
	/** 마지막으로 저장소에 기록한(또는 저장소에서 읽은) 수동 위치. 같으면 localStorage 쓰기를 생략한다. */
	let lastSaved: ManualPositions | null = null;
	/** 수동 배치를 적용하기 전의 순수 자동 배치 좌표(applyManualPositions 가 layout.pos 를 제자리 수정하므로 따로 보관). */
	let autoPos = new Map<string, { x: number; y: number }>();
	let slotOrderCache: Map<string, string[]> | undefined;
	let needsInitialFit = true;
	/** 드래그 중인 노드 id($effect.pre 가 초기화 시점에 동기 실행되므로 그보다 먼저 선언한다) */
	let draggingId = $state<string | null>(null);

	function sameManual(a: ManualPositions, b: ManualPositions): boolean {
		const keys = Object.keys(a);
		if (keys.length !== Object.keys(b).length) return false;
		for (const k of keys) {
			const p = a[k], q = b[k];
			if (!q || p.x !== q.x || p.y !== q.y) return false;
		}
		return true;
	}

	function persistManual(key: string, next: ManualPositions) {
		if (lastSaved && sameManual(next, lastSaved)) return;
		saveManualPositions(key, next);
		lastSaved = next;
	}

	// 구조 변경: 수동 위치를 id 로 유지하고 새 id 는 자동 배치, 사라진 id 는 정리 후 저장한다.
	$effect.pre(() => {
		const { layout: fresh } = built;
		const key = storageKey;
		untrack(() => {
			const sameKey = key === lastStorageKey;
			const source = sameKey ? manual : loadManualPositions(key);
			if (!sameKey) lastSaved = source;
			lastStorageKey = key;
			autoPos = new Map([...fresh.pos].map(([id, r]) => [id, { x: r.x, y: r.y }]));
			const pruned = applyManualPositions(fresh, source);
			packDomainGroups(graph, fresh, false);
			manual = pruned;
			persistManual(key, pruned);
			slotOrderCache = undefined;
			for (const id of [...pos.keys()]) if (!fresh.pos.has(id)) pos.delete(id);
			for (const [id, r] of fresh.pos) {
				// 드래그 중인 노드는 손가락 아래 위치를 유지한다(놓을 때 commitManual 이 확정)
				if (id === draggingId) continue;
				const cur = pos.get(id);
				if (!cur || cur.x !== r.x || cur.y !== r.y || cur.w !== r.w || cur.h !== r.h) pos.set(id, { ...r });
			}
		});
	});

	// ───────── 뷰포트
	const vp = createViewport();
	let viewportEl = $state<HTMLDivElement | null>(null);
	let flowGroupEl = $state<SVGGElement | null>(null);
	let searchElement = $state<HTMLInputElement | null>(null);
	let vw = $state(0);
	let vh = $state(0);
	let panning = $state(false);
	let gesturing = $state(false);
	let armedId = $state<string | null>(null);

	const lod = $derived(vp.k >= 0.9 ? 'full' : vp.k >= 0.65 ? 'nobps' : vp.k >= 0.5 ? 'noip' : 'compact');
	// `compact`(k < 0.5) 는 카드의 `.node-sub` 를 통째로 숨긴다 = 카드의 rate 가 사라진다.
	// 배지 임계를 같은 값에 맞춰 "이 배율 아래에서는 트래픽 숫자를 읽지 않는다" 를 한 규칙으로 둔다
	// (존 라벨의 CIDR·VLAN·MTU 는 HUD 라 LOD 와 무관하게 남는다).
	// 남은 uplink 배지는 카드에 없는 값을 들고 있으므로 중복 때문이 아니라 **가독성** 때문에 접는다 —
	// 0.45 였을 때는 [0.45, 0.5) 에서 카드가 전부 비어 있는데 배지만 떠 근거 없이 눈에 띄었다.
	const badgesHidden = $derived(vp.k < 0.5);
	const worldTransform = $derived(`translate(${vp.panX}px, ${vp.panY}px) scale(${vp.k})`);
	const gridSize = $derived(`${120 * vp.k}px ${120 * vp.k}px, ${120 * vp.k}px ${120 * vp.k}px, ${24 * vp.k}px ${24 * vp.k}px, ${24 * vp.k}px ${24 * vp.k}px`);
	const gridPosition = $derived(`${vp.panX}px ${vp.panY}px`);

	function measure(): { w: number; h: number } {
		return { w: viewportEl?.clientWidth ?? 0, h: viewportEl?.clientHeight ?? 0 };
	}

	// ───────── 선택·호버·검색
	let internalSel = $state<string | null>(null);
	let hoveredId = $state<string | null>(null);
	let hoveredNicKey = $state<string | null>(null);
	let hoveredEdgeKey = $state<string | null>(null);
	let matchIdx = -1;
	let liveText = $state('');
	let liveTimer: ReturnType<typeof setTimeout> | null = null;
	let link = $state<{ sourceId: string; pt: Pt; targets: Set<string>; hoverId: string | null } | null>(null);
	function connectionSide(id: string, peerId: string, rect: Rect, peer: Rect): Side {
		const node = graph.nodes.get(id), other = graph.nodes.get(peerId);
		if (node?.kind === 'switch') {
			return other?.kind === 'router' && graph.netById.get(node.netId)?.tier !== 'provider' ? 'TOP' : 'BOTTOM';
		}
		const a = center(rect), b = center(peer);
		return sideFor(b.x - a.x, b.y - a.y);
	}
	const linkPath = $derived.by(() => {
		if (!link) return null;
		const p = pos.get(link.sourceId);
		if (!p) return null;
		const sa: Side = graph.nodes.get(link.sourceId)?.kind === 'switch' ? 'BOTTOM' : 'RIGHT';
		const a = slotAnchor(p, sa, 0, 1);
		const tp = link.hoverId ? pos.get(link.hoverId) : null;
		const sb = tp && link.hoverId ? connectionSide(link.hoverId, link.sourceId, tp, p) : sideFor(a.x - link.pt.x, a.y - link.pt.y);
		const b = tp ? slotAnchor(tp, sb, 0, 1) : link.pt;
		return { ...orthogonal(a, sa, b, sb), snapped: Boolean(tp) };
	});
	const pendingPath = $derived.by(() => {
		if (!pendingLink) return null;
		const [aId, bId] =
			pendingLink.kind === 'vm-net'
				? [pendingLink.instanceId, switchId(pendingLink.networkId)]
				: [pendingLink.routerId, switchId(pendingLink.networkId)];
		const pa = pos.get(aId),
			pb = pos.get(bId);
		if (!pa || !pb) return null;
		const sa = connectionSide(aId, bId, pa, pb), sb = connectionSide(bId, aId, pb, pa);
		return orthogonal(slotAnchor(pa, sa, 0, 1), sa, slotAnchor(pb, sb, 0, 1), sb);
	});
	const linkFrom = $derived(link?.sourceId ?? null);
	const linkTargetIds = $derived(link ? link.targets : new Set<string>());

	function resolveSelected(id: string | null | undefined): string | null {
		if (!id) return null;
		if (graph.nodes.has(id)) return id;
		if (graph.netById.has(id)) return switchId(id);
		return null;
	}
	const selectedId = $derived(
		selectedIdProp !== undefined
			? resolveSelected(selectedIdProp)
			: resolveSelected(internalSel),
	);
	// 구조 갱신으로 사라진 노드의 stale hoveredId 가 캔버스 전체를 흐리게 하지 않도록 현재 그래프에 있는 경우만 활성으로 본다
	const activeId = $derived(selectedId ?? (hoveredId && graph.nodes.has(hoveredId) ? hoveredId : null));
	const activeNode = $derived(activeId ? (graph.nodes.get(activeId) ?? null) : null);
	const selectedNode = $derived(selectedId ? (graph.nodes.get(selectedId) ?? null) : null);
	/** 존 라벨 aria-pressed 용: 스위치(네트워크)가 선택된 경우에만 채운다(호버 파생 activeNets 와 분리) */
	const selectedNetId = $derived(selectedNode?.kind === 'switch' ? selectedNode.netId : null);
	const related = $derived(activeId ? relatedSet(graph, layout, activeId) : null);
	const createCtx = $derived(
		selectedNetId
			? { networkId: selectedNetId, networkName: graph.netById.get(selectedNetId)?.name ?? null }
			: { networkId: null, networkName: null }
	);
	const activeNets = $derived.by(() => {
		const set = new Set<string>();
		if (!activeNode || !activeId) return set;
		if (activeNode.kind === 'switch') set.add(activeNode.netId);
		for (const nid of activeNode.netIds) set.add(nid);
		// FIP 선은 그 IP 가 속한 외부망 스위치로 이어진다 → 그 외부망 존·라벨도 함께 강조해야
		// 선·카드만 켜지고 존 틴트는 꺼지는 반쪽 강조가 생기지 않는다
		if (activeNode.kind === 'vm') {
			for (const nic of activeNode.nics) for (const f of nic.fips) if (f.netId) set.add(f.netId);
		}
		for (const [nid, members] of layout.zoneMembers) if (members.includes(activeId)) set.add(nid);
		return set;
	});
	const match = $derived(matchesQuery(graph, query));
	const matchList = $derived(match ? layout.domOrder.filter((id) => match.nodes.has(id)) : []);

	function announce(msg: string) {
		if (liveTimer) clearTimeout(liveTimer);
		liveText = '';
		liveTimer = setTimeout(() => { liveText = msg; }, 30);
	}

	function select(id: string) {
		const node = graph.nodes.get(id);
		if (!node) return;
		// 같은 노드를 다시 누르면 선택 해제다 — 부모 핸들러도 토글이므로 두 모드에서 aria-pressed 와 패널 상태가 일치한다
		if (selectedId === id) { clearSelection(); return; }
		announce(t('canvas.selected', { kind: KIND_LABEL[node.kind], name: node.name }));
		internalSel = id;
		if (node.kind === 'vm') onSelectInstance?.(node.id);
		else if (node.kind === 'router') onSelectRouter?.(node.id);
		else if (node.kind === 'lb') onSelectLoadBalancer?.(node.raw);
		else if (node.kind === 'switch' || node.kind === 'internet') onSelectNetwork?.(node.netId);
	}

	function selectNetwork(netId: string) {
		if (!graph.netById.has(netId)) return;
		select(switchId(netId));
	}

	function clearSelection() {
		const cur = selectedId;
		if (!cur) return;
		const node = graph.nodes.get(cur);
		internalSel = null;
		if (!node) return;
		if (node.kind === 'vm') onSelectInstance?.(node.id);
		else if (node.kind === 'router') onSelectRouter?.(node.id);
		else if (node.kind === 'lb') onSelectLoadBalancer?.(node.raw);
		else if (node.kind === 'switch' || node.kind === 'internet') onSelectNetwork?.(node.netId);
	}
	function fireIntent(id: string) {
		const node = graph.nodes.get(id);
		if (node?.kind === 'vm') onIntentInstance?.(id);
		else if (node?.kind === 'router') onIntentRouter?.(id);
	}

	function setHover(id: string | null) {
		if (link) return;
		if (hoveredId === id) return;
		if (hoveredId) onCancelIntent?.();
		hoveredId = id;
		if (id) fireIntent(id);
	}

	function onNodeFocus(id: string) {
		ensureVisible(id);
		fireIntent(id);
	}

	function onNodeBlur() {
		onCancelIntent?.();
	}


	// ───────── 기하·스타일 파생
	const memberEdges = $derived(activeNode?.kind === 'lb' ? buildMemberEdges(graph, activeNode.id, pos) : []);
	const allEdges = $derived([...graph.edges, ...memberEdges]);
	const geometry = $derived.by(() => {
		const res = computeGeometry(graph, { pos, zoneMembers: layout.zoneMembers }, memberEdges, slotOrderCache);
		slotOrderCache = res.slotOrder;
		return res;
	});
	const canvasBounds = $derived(contentBounds(geometry.zones, pos, geometry.domains));
	const svgW = $derived(Math.max(canvasBounds.x + canvasBounds.w + 800, 1600));
	const svgH = $derived(Math.max(canvasBounds.y + canvasBounds.h + 1200, 1600));
	const baseStyles = $derived.by(() => {
		const m = new Map<string, EdgeStyle>();
		for (const e of allEdges) m.set(e.key, edgeStyle(e, traffic, graph));
		return m;
	});
	const nicRates = $derived.by(() => {
		const m = new Map<string, string>();
		for (const e of graph.edges) if (e.kind === 'cable' && e.nic) m.set(e.nic.key, fmtRateShort(edgeRate(e, traffic, graph)));
		return m;
	});

	const edgeRender = $derived.by((): EdgeRenderItem[] => {
		const out: EdgeRenderItem[] = [];
		const q = match;
		const active = activeId;
		const bands = enterBands;
		for (const e of allEdges) {
			const g = geometry.geom.get(e.key);
			const base = baseStyles.get(e.key);
			if (!g || !base) continue;
			let op = base.opacity, w = base.width;
			const incident = Boolean(active) && (e.from === active || e.to === active);
			const hovered = hoveredEdgeKey === e.key || (hoveredNicKey != null && e.nic?.key === hoveredNicKey);
			if (active) { op = incident ? Math.max(0.8, Math.min(1, op * 1.4)) : selectedId ? 0.12 : 0.2; if (incident) w = Math.max(w, 1.75); }
			else if (q && !(q.nodes.has(e.from) || q.nodes.has(e.to))) op = 0.15;
			if (hovered) { op = 1; w = base.width + 0.5; }
			const net = graph.netById.get(e.netId);
			// Cable-end labels are the resource's own port identifiers (NIC name, router port, VIP and
			// the Neutron port id prefix). They appear on the focused cable, or everywhere on a small map.
			const source = graph.nodes.get(e.from);
			const nearLabel = e.nic?.label
				?? (source?.kind === 'router' ? source.ports.find((port) => port.netId === e.netId)?.label : undefined)
				?? (e.kind === 'lbvip' ? 'VIP' : undefined);
			const labelsVisible = vp.k >= 0.85 && (incident || hovered || (!active && graph.edges.length <= 20));
			const farId = e.kind === 'cable' || e.kind === 'trunk' || e.kind === 'lbvip' ? (e.portId ?? e.lbId) : undefined;
			out.push({
				key: e.key,
				kind: e.kind,
				netId: e.netId,
				d: g.d,
				color: colorOfNet(graph, e.netId),
				opacity: op,
				// 실선 draw-in 동안은 non-scaling-stroke 를 끄므로(CanvasEdgeLayer) 월드 굵기로 넘겨 화면 굵기를 유지한다
				width: bands && !base.dash ? w / vp.k : w,
				dash: base.dash,
				forced: e.kind === 'fip' && incident,
				hitTitle: e.kind === 'trunk'
					? t(isUplinkTrunk(e, graph) ? 'canvas.trunkUplink' : 'canvas.trunkConnected', { name: net?.name ?? '' })
					: null,
				ports: [{ ...g.a, end: 'from', side: g.sa, label: labelsVisible ? nearLabel : undefined },
					{ ...g.b, end: 'to', side: g.sb, label: labelsVisible && farId ? farId.slice(0, 8) : undefined }],
				// 위쪽 끝 노드가 들어오는 단계에서 함께 그려진다
				enter: bands ? Math.min(bands.get(e.from) ?? 0, bands.get(e.to) ?? 0) : null,
			});
		}
		return out;
	});

	const zoneRender = $derived.by((): ZoneRenderItem[] =>
		graph.nets
			.map((n) => ({ n, rect: geometry.zones.get(n.id) }))
			.filter((z): z is { n: CanvasNet; rect: Rect } => Boolean(z.rect))
			.sort((a, b) => b.rect.w * b.rect.h - a.rect.w * a.rect.h)
			.map(({ n, rect }) => ({
				netId: n.id,
				name: n.name,
				rect,
				color: n.color,
				active: activeNets.has(n.id),
				dim: Boolean(match) && !match!.nets.has(n.id),
				match: Boolean(match) && match!.nets.has(n.id),
				down: n.status !== 'ACTIVE',
				enter: enterBands ? (enterBands.get(switchId(n.id)) ?? 0) : null,
			})),
	);

	function segmentLabel(n: CanvasNet): string | null {
		const r = n.raw;
		if (r.provider_segmentation_id == null) return null;
		return t(r.provider_network_type === 'vlan' ? 'canvas.segmentVlan' : 'canvas.segmentVxlan', { id: r.provider_segmentation_id });
	}

	const networkInstanceCounts = $derived.by(() => {
		const counts = new Map<string, number>();
		for (const node of graph.nodes.values()) if (node.kind === 'vm') {
			for (const netId of node.netIds) counts.set(netId, (counts.get(netId) ?? 0) + 1);
		}
		return counts;
	});
	const hudLabels = $derived.by((): HudLabelItem[] => {
		const { panX, panY, k } = vp;
		const out: HudLabelItem[] = [];
		// Anchors belong to their own zones. CanvasHud packs measured screen-space
		// text against every card/header and HUD item, not the previous world zone.
		for (const list of [layout.order.provider, ...layout.bands.rows.map((r) => r.netIds)]) {
			for (const nid of list) {
				const z = geometry.zones.get(nid);
				const n = graph.netById.get(nid);
				if (!z || !n) continue;
				const sx = (z.x + 12) * k + panX, sy = z.y * k + panY;
				const avail = Math.max(160, z.w * k - 20);
				const adminPills: string[] = [];
				if (adminView) {
					const seg = segmentLabel(n);
					if (seg) adminPills.push(seg);
					if (n.raw.mtu != null) adminPills.push(`MTU ${n.raw.mtu}`);
				}
				const dimBySearch = Boolean(match) && !match!.nets.has(nid);
				const dimByActive = !match && Boolean(activeId) && !activeNets.has(nid) && !(related?.has(switchId(nid)) ?? false);
				out.push({
					netId: nid,
					name: n.name,
					cidrText: k < 0.5 ? t('summary.instances', { count: networkInstanceCounts.get(nid) ?? 0 }) : n.cidrs.length > 1 ? t('canvas.moreCidrs', { cidr: n.cidrs[0], count: n.cidrs.length - 1 }) : (n.cidrs[0] ?? ''),
					summary: k < 0.5,
					kindLabel: NET_KIND_LABEL[n.kind],
					isolated: n.isolated,
					statusText: n.status !== 'ACTIVE' ? n.status : null,
					adminPills,
					color: n.color,
					sx,
					sy,
					avail,
					active: activeNets.has(nid),
					dim: dimBySearch || dimByActive,
				});
			}
		}
		return out;
	});
	const hudObstacles = $derived.by((): Rect[] => {
		const { panX, panY, k } = vp;
		const rects = [...pos.values()].map((r) => ({ x: r.x * k + panX, y: r.y * k + panY, w: r.w * k, h: r.h * k }));
		for (const r of geometry.domains.values()) rects.push({ x: r.x * k + panX + 10, y: r.y * k + panY + 4, w: Math.max(1, r.w * k - 20), h: 24 });
		return rects;
	});

	const hudBadges = $derived.by((): HudBadgeItem[] => {
		const { panX, panY, k } = vp;
		const out: HudBadgeItem[] = [];
		const seenUplinkRouters = new Set<string>();
		for (const e of graph.edges) {
			if (e.kind !== 'trunk') continue;
			// 배지는 **스위치 카드가 못 보여주는 것**, 즉 2개 이상 네트워크의 합만 그린다.
			// `trunkNetIds` 가 한 개면 `edgeRate` 가 `traffic.networks[netId]` 그대로라
			// 그 옆 스위치 카드(`fmtRate(traffic.networks[node.netId])`)와 **같은 숫자**다.
			// tenant 트렁크는 `trunkNetIds` 가 항상 `[e.netId]` 한 개이므로 여기서 전부 걸러지고,
			// 살아남는 배지는 정의상 언제나 uplink 다(`CanvasHud` 가 캡션 분기를 두지 않는 이유).
			// 실측(2026-09-13, Neutron 라우터 30개 전수): tenant 망을 2개 이상 무는 라우터는 0개.
			// The midpoint is only an anchor; CanvasHud moves the measured badge
			// away from cards, network labels and other badges.
			if (trunkNetIds(e, graph).length < 2) continue;
			// 한 라우터가 provider 트렁크를 둘 이상 물면(게이트웨이 + shared interface)
			// `trunkNetIds` 가 같아 **같은 합을 provider 마다 반복**한다. 하나만 남긴다.
			if (isUplinkTrunk(e, graph)) {
				if (seenUplinkRouters.has(e.from)) continue;
				seenUplinkRouters.add(e.from);
			}
			const g = geometry.geom.get(e.key);
			if (!g) continue;
			const incident = Boolean(activeId) && (e.from === activeId || e.to === activeId);
			out.push({
				key: e.key,
				netId: e.netId,
				netName: graph.netById.get(e.netId)?.name ?? '',
				sx: g.mid.x * k + panX,
				sy: g.mid.y * k + panY,
				rateText: fmtRate(edgeRate(e, traffic, graph)),
				dim: (Boolean(activeId) && !incident) || (Boolean(match) && !match!.nets.has(e.netId)),
			});
		}
		return out;
	});

	const offscreen = $derived.by(() => {
		if (vw <= 0 || vh <= 0) return false;
		const b = contentBounds(geometry.zones, pos, geometry.domains);
		const { panX, panY, k } = vp;
		const x1 = b.x * k + panX, y1 = b.y * k + panY, x2 = x1 + b.w * k, y2 = y1 + b.h * k;
		return x2 < 0 || y2 < 0 || x1 > vw || y1 > vh;
	});

	// ───────── rAF 스케줄러(프레임당 뷰 1회 + 드래그 위치 1회)
	let raf = 0;
	let pendingView: ViewState | null = null;
	let pendingDrag: { id: string; x: number; y: number } | null = null;
	const rafFn = (cb: FrameRequestCallback): number =>
		typeof requestAnimationFrame === 'function' ? requestAnimationFrame(cb) : (setTimeout(() => cb(performance.now()), 16) as unknown as number);
	const cafFn = (id: number) => { if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(id); else clearTimeout(id); };
	function schedule() { if (!raf) raf = rafFn(frame); }
	function flushPending() {
		if (pendingView) { vp.set(pendingView); pendingView = null; }
		if (pendingDrag) {
			const cur = pos.get(pendingDrag.id);
			if (cur) pos.set(pendingDrag.id, { ...cur, x: pendingDrag.x, y: pendingDrag.y });
			pendingDrag = null;
		}
	}
	function frame() { raf = 0; flushPending(); }
	function currentView(): ViewState { return pendingView ?? vp.view; }

	// ───────── 카메라 전환(맞춤·확대/축소·초기화·검색 이동). emphasized 곡선의 rAF 보간이며,
	// 사용자가 포인터·휠·키보드로 직접 화면을 움직이면 즉시 멈춘다. reduced-motion 이면 바로 도착한다.
	let camera = 0;
	/** 진행 중인 전환의 도착 뷰. 연속 확대는 중간 뷰가 아니라 여기서 이어 계산한다. */
	let cameraTarget: ViewState | null = null;
	function cancelCamera() {
		if (camera) cafFn(camera);
		camera = 0;
		cameraTarget = null;
	}
	function moveCamera(target: ViewState, duration: number) {
		cancelCamera();
		const from = currentView();
		pendingView = null;
		if (prefersReducedMotion() || (from.k === target.k && from.panX === target.panX && from.panY === target.panY)) {
			vp.set(target);
			return;
		}
		const { w, h } = measure();
		// 진행률은 rAF 타임스탬프끼리만 잰다(첫 프레임이 0). performance.now() 와 섞으면 시계가 어긋날 수 있다.
		let t0 = -1;
		cameraTarget = target;
		const step = (now: number) => {
			if (t0 < 0) t0 = now;
			const t = Math.min(1, (now - t0) / duration);
			vp.set(interpolateView(from, target, easeEmphasized(t), w, h));
			if (t < 1) camera = rafFn(step);
			else { camera = 0; cameraTarget = null; }
		};
		camera = rafFn(step);
	}

	// ───────── 뷰 조작
	/** 마지막 화면 맞춤의 뷰. 현재 뷰가 그대로면 사용자가 카메라를 건드리지 않은 것이다. */
	let fittedView: ViewState | null = null;
	function fitAll(animate = true) {
		const { w, h } = measure();
		const target = fitTransform(contentBounds(geometry.zones, pos, geometry.domains), w, h, 40, K_MIN, FIT_K_MAX);
		fittedView = target;
		if (animate) moveCamera(target, MOTION_DURATION_MS.data);
		else { cancelCamera(); pendingView = null; vp.set(target); }
	}
	function fitZone(nid: string) {
		const z = geometry.zones.get(nid);
		if (!z) return;
		const { w, h } = measure();
		moveCamera(fitTransform(z, w, h, 48, K_MIN, 1.4), MOTION_DURATION_MS.data);
	}
	function zoomBy(f: number) {
		const { w, h } = measure();
		const base = cameraTarget ?? currentView();
		moveCamera(zoomAtPure(base, w / 2, h / 2, base.k * f), MOTION_DURATION_MS.panel);
	}
	function focusNode(id: string, kMin = K_MIN, kMax = FIT_K_MAX) {
		const b = nodeBounds(id, { pos, zoneMembers: layout.zoneMembers }, geometry.zones);
		if (!b) return;
		const { w, h } = measure();
		moveCamera(fitTransform(b, w, h, 48, kMin, kMax), MOTION_DURATION_MS.data);
	}
	function ensureVisible(id: string) {
		const p = pos.get(id);
		if (!p) return;
		const { w, h } = measure();
		if (w <= 0 || h <= 0) return;
		const { panX, panY, k } = cameraTarget ?? currentView();
		const sx1 = p.x * k + panX, sy1 = p.y * k + panY, sx2 = sx1 + p.w * k, sy2 = sy1 + p.h * k;
		if (sx1 >= 0 && sy1 >= 0 && sx2 <= w && sy2 <= h) return;
		cancelCamera();
		pendingView = { k, panX: w / 2 - (p.x + p.w / 2) * k, panY: h / 2 - (p.y + p.h / 2) * k };
		schedule();
	}

	function commitManual(id: string) {
		flushPending();
		const dropped = pos.get(id);
		if (!dropped) return;
		// 저장하는 것은 **사용자가 놓은 자리(의도)** 다. 밀어낸 결과를 저장하면 다음 구조 갱신 때
		// 그 값을 다시 해소해 핀이 조금씩 걸어간다. 의도를 두면 해소가 (의도, 자동 배치)의 순수 함수가 된다.
		const r = { ...dropped };
		// 화면에는 겹치지 않는 가까운 자리를 보여준다(방금 놓은 노드만 움직인다).
		const moved = resolveManualOverlap(pos, [id]);
		if (moved[id]) {
			pos.set(id, { ...pos.get(id)!, ...moved[id] });
			announce(t('canvas.moved', { name: graph.nodes.get(id)?.name ?? t('canvas.node') }));
		}
		packDomainGroups(graph, { pos, zoneMembers: layout.zoneMembers }, false);
		const auto = autoPos.get(id);
		if (auto && auto.x === r.x && auto.y === r.y) {
			// 자동 배치 좌표와 같으면 핀을 만들지 않는다(이미 있던 핀은 해제)
			if (!(id in manual)) return;
			const rest = { ...manual };
			delete rest[id];
			manual = rest;
		} else {
			manual = { ...manual, [id]: { x: r.x, y: r.y } };
		}
		persistManual(storageKey, manual);
	}

	function resetLayout() {
		const fresh = autoLayout(graph);
		manual = {};
		clearManualPositions(storageKey);
		lastSaved = {};
		slotOrderCache = undefined;
		pendingDrag = null;
		for (const [id, r] of fresh.pos) pos.set(id, { ...r });
		fitAll();
		announce(t('canvas.resetDone'));
	}

	function nudge(id: string, dx: number, dy: number) {
		flushPending();
		const r = pos.get(id);
		if (!r) return;
		pos.set(id, { ...r, x: r.x + dx, y: r.y + dy });
		commitManual(id);
	}

	function onSearchKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') {
			query = '';
			matchIdx = -1;
			if (ownershipOverview) {
				e.preventDefault();
				(e.target as HTMLInputElement | null)?.focus({ preventScroll: true });
				return;
			}
			(e.target as HTMLInputElement | null)?.blur();
			viewportEl?.focus({ preventScroll: true });
		} else if (e.key === 'Enter' && matchList.length) {
			e.preventDefault();
			matchIdx = (matchIdx + 1) % matchList.length;
			const id = matchList[matchIdx];
			withVisibleGraph(() => {
				if (!graph.nodes.has(id)) return;
				focusNode(id);
				announce(`${matchIdx + 1}/${matchList.length} ${graph.nodes.get(id)?.name ?? id}`);
			});
		}
	}

	// 검색어 변경: 결과 수를 aria-live 로 알린다
	$effect(() => {
		const m = match;
		const n = matchList.length;
		untrack(() => {
			matchIdx = -1;
			if (m) announce(n ? t('canvas.results', { count: n }) : t('canvas.noResults'));
		});
	});

	// ───────── 포인터·키보드(모두 뷰포트 한 곳에, 명령형 등록: wheel passive:false, a11y 린트 회피가 아니라 단일 제스처 모델 유지 목적)
	type Gesture = {
		id: string | null;
		target: 'node' | 'zone' | 'edge' | 'bg';
		zoneNet: string | null;
		c0: { x: number; y: number };
		p0: Rect | null;
		view0: ViewState;
		moved: boolean;
		type: string;
		dragArmed: boolean;
		/** 휠 버튼 드래그: 노드를 잡지도, 놓을 때 선택하지도 않고 오직 화면만 이동한다. */
		panOnly: boolean;
	};
	type Pinch = { k0: number; view0: ViewState; mid0: { x: number; y: number }; dist0: number };
	let pinching = false;
	/** 존/배경 더블클릭 억제용: 직전 클릭 판정의 대상과 시각 */
	const DBL_SUPPRESS_MS = 300;
	/**
	 * 휠 한 이벤트가 배율에 기여할 수 있는 최대 `|deltaY * unit|`(px). 250 이면 이벤트당 최대 1.45배다.
	 * 상한이 없으면 `deltaMode: 2`(페이지 단위)에서 `unit` 이 뷰포트 높이(420~820)라
	 * **한 칸 굴린 것만으로** 줌 전 구간(`ln(K_MAX/K_MIN)/0.0015 ≈ 1226`)을 넘어 반대쪽 끝에 처박힌다.
	 */
	const ZOOM_DELTA_CAP = 250;

	$effect(() => {
		const el = viewportEl;
		if (!el) return;
		const pointers = new Map<number, { x: number; y: number }>();
		let gesture: Gesture | null = null;
		let pinch: Pinch | null = null;
		// 핀치가 한 번이라도 시작된 멀티터치 시퀀스: 남은 포인터는 클릭·드래그로 해석하지 않는다(모든 포인터가 떨어지면 해제)
		let pinchConsumed = false;
		let lastClick: { key: string; t: number } | null = null;
		let longPress: ReturnType<typeof setTimeout> | null = null;
		const clearLongPress = () => { if (longPress) { clearTimeout(longPress); longPress = null; } };
		const closest = (t: EventTarget | null, sel: string): HTMLElement | SVGElement | null =>
			t instanceof Element ? (t.closest(sel) as HTMLElement | SVGElement | null) : null;
		const toWorld = (e: PointerEvent | MouseEvent) => {
			const r = el.getBoundingClientRect();
			const v = currentView();
			return { x: (e.clientX - r.left - v.panX) / v.k, y: (e.clientY - r.top - v.panY) / v.k };
		};

		const onDown = (e: PointerEvent) => {
			// 휠 버튼(button 1)은 화면 이동 전용이다. 브라우저 기본 자동 스크롤(가운데 클릭 후 커서 추종)을
			// 막아야 뷰가 두 번 움직이지 않는다 — pointerdown 만으로는 부족해 mousedown·auxclick 도 함께 막는다.
			const panOnly = e.pointerType === 'mouse' && e.button === 1;
			if (e.pointerType === 'mouse' && e.button !== 0 && !panOnly) return;
			if (panOnly) e.preventDefault();
			if (closest(e.target, '[data-hud-control]')) return;
			// 직접 조작이 시작되면 진행 중인 카메라 전환은 그 자리에서 멈춘다
			cancelCamera();
			const handleEl = panOnly ? null : closest(e.target, '[data-link-handle]') || closest(e.target, '[data-link-source]');
			if (handleEl && (onConnect || onCreateCable)) {
				const sourceId = handleEl.getAttribute('data-link-handle') || closest(handleEl, '[data-node-id]')?.getAttribute('data-node-id');
				if (sourceId) {
					try { el.releasePointerCapture?.(e.pointerId); } catch { /* jsdom */ }
					pointers.delete(e.pointerId);
					link = { sourceId, pt: toWorld(e), targets: linkTargets(graph, sourceId, projectId), hoverId: null };
					gesture = null; draggingId = null; armedId = null; pendingDrag = null; stopFlow();
					announce(t('canvas.linkStart', { name: graph.nodes.get(sourceId)?.name ?? '' }));
					e.preventDefault();
					return;
				}
			}
			try { el.setPointerCapture?.(e.pointerId); } catch { /* jsdom 등 미지원 환경 */ }
			if (pointers.size === 0) pinchConsumed = false;
			pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
			if (pointers.size === 2) {
				const pts = [...pointers.values()];
				const r = el.getBoundingClientRect();
				pinch = {
					k0: currentView().k,
					view0: { ...currentView() },
					mid0: { x: (pts[0].x + pts[1].x) / 2 - r.left, y: (pts[0].y + pts[1].y) / 2 - r.top },
					dist0: Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y)),
				};
				pinching = true;
				pinchConsumed = true;
				gesture = null;
				draggingId = null;
				armedId = null;
				// 중단된 드래그의 대기 프레임은 버린다(반영되면 manual 핀 없이 위치만 어긋난다)
				pendingDrag = null;
				// 팬이 핀치로 승격되면 팬 상태(.is-panning)도 해제한다
				panning = false;
				clearLongPress();
				stopFlow();
				return;
			}
			// 세 번째 이후 포인터는 새 제스처를 만들지 않는다(놓을 때 select/clearSelection 오발화 방지)
			if (pinchConsumed) return;
			// 휠 버튼은 노드 위에서 눌러도 노드를 잡지 않는다 — 대상을 배경으로 고정해 이동 경로로만 보낸다
			const nodeEl = panOnly ? null : closest(e.target, '[data-node-id]');
			const zoneEl = panOnly ? null : closest(e.target, '[data-zone-net]');
			const edgeEl = panOnly ? null : closest(e.target, '[data-edge-net]');
			const id = nodeEl?.getAttribute('data-node-id') ?? null;
			const p = id ? pos.get(id) : null;
			gesture = {
				id,
				target: nodeEl ? 'node' : zoneEl ? 'zone' : edgeEl ? 'edge' : 'bg',
				zoneNet: zoneEl?.getAttribute('data-zone-net') ?? edgeEl?.getAttribute('data-edge-net') ?? null,
				c0: { x: e.clientX, y: e.clientY },
				p0: p ? { ...p } : null,
				view0: { ...currentView() },
				moved: false,
				type: e.pointerType,
				dragArmed: Boolean(id) && e.pointerType !== 'touch',
				panOnly,
			};
			if (!nodeEl) el.focus({ preventScroll: true });
			if (nodeEl && e.pointerType === 'touch') {
				longPress = setTimeout(() => {
					if (gesture && !gesture.moved) { gesture.dragArmed = true; armedId = gesture.id; }
				}, 350);
			}
			gesturing = true;
		};

		const onMove = (e: PointerEvent) => {
			if (link) {
				const hit = document.elementFromPoint?.(e.clientX, e.clientY) ?? e.target;
				const id = closest(hit, '[data-node-id]')?.getAttribute('data-node-id') ?? null;
				link = { ...link, pt: toWorld(e), hoverId: id && link.targets.has(id) ? id : null };
				return;
			}
			if (!pointers.has(e.pointerId)) return;
			pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
			if (pinch) {
				const pts = [...pointers.values()];
				if (pts.length < 2) return;
				const r = el.getBoundingClientRect();
				const mid = { x: (pts[0].x + pts[1].x) / 2 - r.left, y: (pts[0].y + pts[1].y) / 2 - r.top };
				const dist = Math.max(1, Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y));
				const k2 = clamp((pinch.k0 * dist) / pinch.dist0, K_MIN, K_MAX);
				const { mid0, view0, k0 } = pinch;
				pendingView = { k: k2, panX: mid.x - (mid0.x - view0.panX) * (k2 / k0), panY: mid.y - (mid0.y - view0.panY) * (k2 / k0) };
				schedule();
				return;
			}
			const g = gesture;
			if (!g) return;
			const dx = e.clientX - g.c0.x, dy = e.clientY - g.c0.y;
			const thr = g.type === 'touch' ? 8 : 4;
			if (!g.moved) {
				if (Math.hypot(dx, dy) < thr) return;
				g.moved = true;
				if (g.dragArmed && g.id) draggingId = g.id;
				else { clearLongPress(); g.dragArmed = false; panning = true; }
			}
			if (g.dragArmed && g.id && g.p0) {
				const k = g.view0.k;
				pendingDrag = { id: g.id, x: g.p0.x + dx / k, y: g.p0.y + dy / k };
			} else {
				pendingView = { k: g.view0.k, panX: g.view0.panX + dx, panY: g.view0.panY + dy };
			}
			schedule();
		};

		const onEnd = (e: PointerEvent) => {
			if (link) {
				const l = link;
				link = null;
				resumeFlow();
				const hit = document.elementFromPoint?.(e.clientX, e.clientY) ?? e.target;
				const hitId = closest(hit, '[data-node-id]')?.getAttribute('data-node-id') ?? null;
				const targetId = l.hoverId ?? (hitId && l.targets.has(hitId) ? hitId : null);
				if (e.type !== 'pointercancel' && targetId) {
					const req = resolveLink(graph, l.sourceId, targetId, projectId);
					if (req) {
						if (onConnect) {
							onConnect(req);
						} else if (onCreateCable) {
							const legacyReq = linkRequest(graph, l.sourceId, targetId, projectId);
							if (legacyReq) onCreateCable(legacyReq);
						}
						announce(t('canvas.linkSent'));
					}
				} else {
					announce(t('canvas.linkCanceled'));
				}
				return;
			}
			pointers.delete(e.pointerId);
			clearLongPress();
			if (pinch) {
				if (pointers.size < 2) { pinch = null; pinching = false; panning = false; gesturing = false; resumeFlow(); }
				if (pointers.size === 0) pinchConsumed = false;
				return;
			}
			if (pinchConsumed) {
				// 핀치가 소비한 시퀀스의 잔여 포인터: 클릭·드래그 판정 없이 상태만 정리한다
				gesture = null;
				draggingId = null;
				armedId = null;
				pendingDrag = null;
				panning = false;
				if (pointers.size === 0) { pinchConsumed = false; gesturing = false; }
				return;
			}
			const g = gesture;
			if (!g) return;
			gesture = null;
			draggingId = null;
			armedId = null;
			panning = false;
			gesturing = false;
			// 취소된 제스처는 대기 중인 드래그 프레임을 반영하지 않고 버린다
			if (e.type === 'pointercancel') { pendingDrag = null; return; }
			// 휠 버튼은 움직이지 않고 떼도 아무 일이 없어야 한다 — 선택도 선택 해제도 하지 않는다
			if (g.panOnly) return;
			if (!g.moved) {
				if (g.target === 'node' && g.id) {
					select(g.id);
					lastClick = null;
				} else {
					// 같은 존/배경을 300ms 안에 다시 클릭한 경우(더블클릭 두 번째 up)는 판정하지 않는다 → dblclick 이 fitZone/fitAll 만 수행
					const key = `${g.target}:${g.zoneNet ?? ''}`;
					const now = performance.now();
					if (lastClick && lastClick.key === key && now - lastClick.t < DBL_SUPPRESS_MS) {
						lastClick = null;
					} else {
						lastClick = { key, t: now };
						if ((g.target === 'zone' || g.target === 'edge') && g.zoneNet) selectNetwork(g.zoneNet);
						else clearSelection();
					}
				}
			} else if (g.dragArmed && g.id) {
				commitManual(g.id);
			}
		};

		/**
		 * 휠은 세로 성분이 있으면 **장치를 가리지 않고 항상** 커서 기준 확대·축소다.
		 * 예전에는 `wheelIntent`/`isMouseWheel` 이 이벤트 하나만 보고 마우스 휠과 트랙패드
		 * 두 손가락 스크롤을 갈라 후자를 이동으로 보냈는데, 브라우저가 장치를 알려주지 않아
		 * 맞출 수 없었다 — macOS 는 마우스 휠에도 부드러운 스크롤을 적용해 소수점 `deltaY` 를
		 * 보내므로 "소수점 = 트랙패드" 규칙에 먼저 걸려 **휠로 확대가 되지 않았다**.
		 * 배율은 `exp(step * 0.0015)`(`step` = 이벤트당 상한을 건 `-deltaY * unit`)이라
		 * 델타에 비례하고, 작은 델타는 작은 확대로 부드럽게 누적된다.
		 */
		const onWheel = (e: WheelEvent) => {
			e.preventDefault();
			cancelCamera();
			// deltaMode: 0 픽셀, 1 줄, 2 페이지
			const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? el.clientHeight || window.innerHeight : 1;
			const v = currentView();
			// 순수 가로 제스처는 **정의상 확대가 아니다** — 장치 추정 없이 가로 이동으로 보낸다.
			// (`Shift`+휠도 브라우저가 deltaX 로 보고한다.) 이 분기가 없으면 exp(0)=1 이라
			// 배율도 위치도 그대로인 채 preventDefault 만 먹어 캔버스가 멈춘 것처럼 보인다.
			if (e.deltaY === 0 && e.deltaX !== 0) {
				pendingView = { k: v.k, panX: v.panX - e.deltaX * unit, panY: v.panY };
				schedule();
				return;
			}
			// 세로 성분이 있으면 장치를 가리지 않고 커서 기준 확대·축소다(ctrl/⌘+휠·핀치 포함).
			// 배율이 델타에 비례하므로 트랙패드의 작은 델타는 작은 확대로 부드럽게 누적된다.
			// 지수부는 이벤트 하나 단위로 자른다 — `deltaMode: 2`(페이지)면 `unit` 이 뷰포트 높이라
			// 한 칸 굴린 것만으로 0.35~2.2 전 구간(ln(6.286)/0.0015 ≈ 1226)을 넘어 반대쪽 끝에 처박힌다.
			const step = clamp(-e.deltaY * unit, -ZOOM_DELTA_CAP, ZOOM_DELTA_CAP);
			const r = el.getBoundingClientRect();
			pendingView = zoomAtPure(v, e.clientX - r.left, e.clientY - r.top, v.k * Math.exp(step * 0.0015));
			schedule();
		};

		const onDbl = (e: MouseEvent) => {
			if (closest(e.target, '[data-node-id], [data-hud-control]')) return;
			const zoneEl = closest(e.target, '[data-zone-net]');
			const nid = zoneEl?.getAttribute('data-zone-net');
			if (nid) fitZone(nid); else fitAll();
		};

		// NIC 행·트렁크 히트 경로 호버는 위임으로 처리한다(정적 요소에 핸들러를 두지 않기 위해)
		const onOver = (e: PointerEvent) => {
			const nic = closest(e.target, '[data-nic]')?.getAttribute('data-nic') ?? null;
			const edge = closest(e.target, '[data-edge-key]')?.getAttribute('data-edge-key') ?? null;
			if (nic !== hoveredNicKey) hoveredNicKey = nic;
			if (edge !== hoveredEdgeKey) hoveredEdgeKey = edge;
		};
		const onOut = (e: PointerEvent) => {
			if (e.relatedTarget instanceof Node && el.contains(e.relatedTarget)) return;
			hoveredNicKey = null;
			hoveredEdgeKey = null;
		};

		const onKey = (e: KeyboardEvent) => {
			const target = e.target as HTMLElement | null;
			if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return;
			const nodeEl = closest(target, '[data-node-id]');
			const nodeId = nodeEl?.getAttribute('data-node-id') ?? null;
			const arrow = ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<string, [number, number] | undefined>)[e.key];
			let handled = true;
			if (arrow && nodeId && e.shiftKey) nudge(nodeId, arrow[0] * 8, arrow[1] * 8);
			else if (arrow) {
				cancelCamera();
				const step = e.shiftKey ? 200 : 40;
				const v = currentView();
				pendingView = { k: v.k, panX: v.panX - arrow[0] * step, panY: v.panY - arrow[1] * step };
				schedule();
			} else if (e.key === '+' || e.key === '=') zoomBy(1.2);
			else if (e.key === '-' || e.key === '_') zoomBy(1 / 1.2);
			else if (e.key === '0' || e.key === 'f' || e.key === 'F') fitAll();
			else if (e.key === 'r' || e.key === 'R') resetLayout();
			else if (e.key === 'Escape') {
				if (link) {
					link = null;
					resumeFlow();
					announce(t('canvas.linkCanceled'));
					handled = true;
				}
				else if (selectedId) clearSelection();
				else handled = false;
			}
			else if (e.key === '/') searchElement?.focus();
			else handled = false;
			if (handled) e.preventDefault();
		};

		const onLeave = () => { if (link) { link = null; resumeFlow(); } };
		// Windows·Linux Chrome 은 가운데 버튼 mousedown 에서 자동 스크롤 위젯을 띄운다.
		// pointerdown 의 preventDefault 만으로는 막히지 않아 mousedown 을, 그리고 떼는 순간의
		// auxclick(가운데 클릭 = 새 탭 열기 등)도 함께 막는다.
		const onAuxDown = (e: MouseEvent) => { if (e.button === 1) e.preventDefault(); };
		const onAuxClick = (e: MouseEvent) => { if (e.button === 1) e.preventDefault(); };
		el.addEventListener('mousedown', onAuxDown);
		el.addEventListener('auxclick', onAuxClick);
		el.addEventListener('pointerleave', onLeave);
		el.addEventListener('pointerdown', onDown);
		el.addEventListener('pointermove', onMove);
		el.addEventListener('pointerup', onEnd);
		el.addEventListener('pointercancel', onEnd);
		el.addEventListener('wheel', onWheel, { passive: false });
		el.addEventListener('dblclick', onDbl);
		el.addEventListener('pointerover', onOver);
		el.addEventListener('pointerout', onOut);
		el.addEventListener('keydown', onKey);
		return () => {
			clearLongPress();
			el.removeEventListener('pointerdown', onDown);
			el.removeEventListener('pointermove', onMove);
			el.removeEventListener('pointerup', onEnd);
			el.removeEventListener('pointercancel', onEnd);
			el.removeEventListener('wheel', onWheel);
			el.removeEventListener('dblclick', onDbl);
			el.removeEventListener('pointerover', onOver);
			el.removeEventListener('pointerout', onOut);
			el.removeEventListener('keydown', onKey);
			el.removeEventListener('pointerleave', onLeave);
			el.removeEventListener('mousedown', onAuxDown);
			el.removeEventListener('auxclick', onAuxClick);
		};
	});

	// ───────── 뷰포트 크기·초기 맞춤
	onMount(() => {
		// 뷰포트가 아직 측정되지 않았으면(k=1 유지) 크기가 잡힌 뒤 첫 화면 맞춤을 수행한다
		const refit = createRefitTrigger();
		const sync = () => {
			const { w, h } = measure();
			const prevW = vw, prevH = vh;
			vw = w;
			vh = h;
			if (w <= 0 || h <= 0) return;
			// 첫 화면 맞춤은 진입 모션과 겹치지 않도록 카메라 전환 없이 바로 맞춘다
			if (needsInitialFit) { needsInitialFit = false; fitAll(false); return; }
			if (prevW <= 0 || prevH <= 0 || (prevW === w && prevH === h)) return;
			const view = cameraTarget ?? currentView();
			const untouched = fittedView !== null && view.k === fittedView.k && view.panX === fittedView.panX && view.panY === fittedView.panY;
			if (refit.armed || untouched) { fitAll(false); return; }
			// 사용자가 확대·이동한 화면은 배율을 유지하고 가운데만 따라간다
			cancelCamera();
			pendingView = null;
			vp.set({ k: view.k, panX: view.panX + (w - prevW) / 2, panY: view.panY + (h - prevH) / 2 });
		};
		sync();
		let ro: ResizeObserver | null = null;
		if (typeof ResizeObserver === 'function' && viewportEl) {
			ro = new ResizeObserver(sync);
			ro.observe(viewportEl);
		}
		const onVis = () => { if (document.visibilityState === 'visible') resumeFlow(); else stopFlow(); };
		document.addEventListener('visibilitychange', onVis);
		let mq: MediaQueryList | null = null;
		const onMq = () => { reducedMotion = prefersReducedMotion(); };
		if (typeof window.matchMedia === 'function') {
			mq = window.matchMedia(REDUCED_MOTION_QUERY);
			mq.addEventListener?.('change', onMq);
		}
		return () => {
			ro?.disconnect();
			refit.destroy();
			document.removeEventListener('visibilitychange', onVis);
			mq?.removeEventListener?.('change', onMq);
			stopFlow();
			if (raf) { cafFn(raf); raf = 0; }
			cancelCamera();
			if (liveTimer) clearTimeout(liveTimer);
		};
	});

	// 구조 애니메이션은 명시적으로 켠 경우에만 재생하며 reduced-motion 에서는 완전히 중지한다.
	let flowOn = $state(false);
	let reducedMotion = $state(prefersReducedMotion());
	type FlowDot = { el: SVGCircleElement; key: string; t: number; dir: boolean; speed: number };
	type FlowPath = { path: SVGPathElement; d: string; len: number };
	const flow = { dots: [] as FlowDot[], paths: new Map<string, FlowPath>(), raf: 0, last: 0 };
	const hasPathApi = typeof SVGPathElement !== 'undefined' && 'getPointAtLength' in SVGPathElement.prototype && 'getTotalLength' in SVGPathElement.prototype;
	/** 실제 애니메이션 게이트: 토글 on 이고 reduced-motion 이 아닐 때만. flowOn 자체는 effect 에서 쓰지 않는다(체크박스는 툴바가 disabled 처리). */
	const flowActive = $derived(flowOn && !reducedMotion && !ownershipOverview);
	const flowAllowed = () =>
		hasPathApi && flowActive && !pinching && (typeof document === 'undefined' || document.visibilityState === 'visible');

	function stopFlow() {
		if (flow.raf) cafFn(flow.raf);
		flow.raf = 0;
	}
	function resumeFlow() {
		if (flow.dots.length && !flow.raf && flowAllowed()) {
			flow.last = performance.now();
			flow.raf = rafFn(flowStep);
		}
	}
	function flowStep(ts: number) {
		flow.raf = 0;
		if (!flowAllowed()) return;
		const dt = Math.min(0.05, (ts - flow.last) / 1000);
		flow.last = ts;
		for (const d of flow.dots) {
			const fp = flow.paths.get(d.key);
			if (!fp) continue;
			const cur = fp.path.getAttribute('d') ?? '';
			if (cur !== fp.d) { fp.d = cur; fp.len = fp.path.getTotalLength() || 1; }
			d.t = (d.t + (dt * d.speed) / fp.len) % 1;
			const p = fp.path.getPointAtLength((d.dir ? d.t : 1 - d.t) * fp.len);
			d.el.setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`);
		}
		flow.raf = rafFn(flowStep);
	}
	function rebuildFlow() {
		stopFlow();
		const g = flowGroupEl;
		if (g) g.replaceChildren();
		flow.dots = [];
		flow.paths.clear();
		if (!g || !flowAllowed() || !viewportEl) return;
		for (const p of viewportEl.querySelectorAll<SVGPathElement>('path.edge[data-key]')) {
			const key = p.getAttribute('data-key');
			if (key) flow.paths.set(key, { path: p, d: p.getAttribute('d') ?? '', len: p.getTotalLength() || 1 });
		}
		const cands: { e: CanvasEdge; bps: number; streams: ReturnType<typeof flowStreams> }[] = [];
		for (const e of graph.edges) {
			if (e.kind !== 'cable') continue;
			const rate = baseStyles.get(e.key)?.rate;
			if (!rate) continue;
			const from = graph.nodes.get(e.from);
			if (from?.kind === 'vm' && from.status === 'SHUTOFF') continue;
			const streams = flowStreams(e, rate, graph.netById.get(e.netId)?.isolated === true);
			if (!streams.length) continue;
			cands.push({ e, bps: streams.reduce((sum, stream) => sum + stream.bps, 0), streams });
		}
		cands.sort((a, b) => b.bps - a.bps);
		const r = (2.5 / Math.max(vp.k, K_MIN)).toFixed(2);
		const emit = (key: string, netId: string, n: number, dir: boolean, speed: number, internal: boolean) => {
			for (let i = 0; i < n; i++) {
				const el = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
				el.setAttribute('class', internal ? 'flow-dot is-internal' : 'flow-dot');
				el.setAttribute('data-edge-key', key);
				el.setAttribute('data-flow-direction', dir ? 'tx' : 'rx');
				el.setAttribute('r', r);
				el.style.setProperty('--net', colorOfNet(graph, netId));
				g.append(el);
				flow.dots.push({ el, key, t: i / n, dir, speed });
			}
		};
		// 점 개수는 경로 길이에 맞춰 정한다 — 목표는 개수가 아니라 통과 **빈도**다.
		// 예산 배정 규칙은 `allocateFlowDots` 가 갖는다(순수 함수라 테스트로 고정된다).
		const alloc = allocateFlowDots(
			cands.flatMap((c) => {
				const p = flow.paths.get(c.e.key);
				if (!p) return [];
				return [{ key: c.e.key, netId: c.e.netId, len: p.len, streams: c.streams }];
			}),
		);
		for (const a of alloc) emit(a.key, a.netId, a.n, a.dir, a.speed, a.internal);
		resumeFlow();
	}
	// 게이트(토글+reduced-motion)·구조·트래픽 변화에만 재생성한다(드래그·팬은 점 개수를 바꾸지 않는다)
	$effect(() => {
		void flowActive; void built; void baseStyles; void flowGroupEl;
		untrack(rebuildFlow);
		return stopFlow;
	});
	$effect(() => {
		const r = (2.5 / Math.max(vp.k, K_MIN)).toFixed(2);
		untrack(() => { for (const d of flow.dots) d.el.setAttribute('r', r); });
	});

	// ───────── DOM 순서·투어 셀렉터
	const firstRouterId = $derived(layout.domOrder.find((id) => graph.nodes.get(id)?.kind === 'router') ?? null);
	const helpId = 'topology-canvas-help';
</script>

{#snippet keyboardKey(text: string)}<span class="mono">{text}</span>{/snippet}

<div class="canvas-view">
	<CanvasToolbar
		bind:query
		bind:flowOn
		bind:searchElement
		oncreate={onCreate ? (kind) => onCreate(kind, createCtx) : undefined}
		createContextName={createCtx.networkName}
		oncreatenetwork={onCreateNetwork}
		oncreaterouter={onCreateRouter}
		oncreateinstance={() => onCreateInstance?.(selectedNetId)}
		oncreateloadbalancer={onCreateLoadBalancer}
		oncreatedatabase={onCreateDatabase}
		onsearchkeydown={onSearchKeydown}
		{reducedMotion}
		editable={editable || Boolean(onCreate)}
		matchCount={match ? matchList.length : null}
		onfit={() => withVisibleGraph(fitAll)}
		onzoomin={() => withVisibleGraph(() => zoomBy(1.2))}
		onzoomout={() => withVisibleGraph(() => zoomBy(1 / 1.2))}
		onoverview={adminView && showAll ? () => { ownershipOverview = true; } : undefined}
		{ownershipOverview}
		{legendOpen}
		onlegend={() => { legendOpen = !legendOpen; }}
		onreset={() => withVisibleGraph(resetLayout)}
	/>

	<div class="stage">
		{#if legendOpen}<div class="stage-legend"><CanvasLegend /></div>{/if}
		{#if ownershipOverview}<CanvasOwnershipOverview {graph} {query} onopen={openResource} />{/if}
		<!-- role=application 은 WAI-ARIA 위젯 컨테이너이며 포커스를 받아 키보드 조작을 위임한다. aria-query 분류 때문에 svelte 가 오탐한다. -->
		<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
		<div
			bind:this={viewportEl}
			class="viewport"
			hidden={ownershipOverview}
			class:is-panning={panning}
			class:is-linking={Boolean(link)}
			role="application"
			tabindex="0"
			aria-label={t('canvas.label')}
			aria-describedby={helpId}
			data-badges={badgesHidden ? 'hidden' : 'shown'}
			data-linking={link ? 'true' : undefined}
			style:background-size={gridSize}
			style:background-position={gridPosition}
		>
			<div class="world topology-world" class:is-gesturing={gesturing} data-lod={lod} style:transform={worldTransform} data-linking={link ? 'true' : undefined}>
				<CanvasDomainLayer groups={graph.domainGroups ?? []} rects={geometry.domains} {query} {domainGroupLabel} panX={vp.panX} panY={vp.panY} k={vp.k} world={true} />
				<CanvasZoneLayer zones={zoneRender} width={svgW} height={svgH} />
				<CanvasEdgeLayer edges={edgeRender} width={svgW} height={svgH} />
				<svg class="layer-link" aria-hidden="true" width={svgW} height={svgH}>
					{#if pendingPath}<path class="edge-pending" d={pendingPath.d} />{/if}
					{#if linkPath}
						<path class="edge-link" class:is-snapped={linkPath.snapped} d={linkPath.d} />
						<circle class="link-endpoint" cx={linkPath.b.x} cy={linkPath.b.y} r="3" />
					{/if}
				</svg>
				<svg class="layer-flow" class:is-entering={arrival.active} aria-hidden="true" width={svgW} height={svgH}><g bind:this={flowGroupEl}></g></svg>
				<div class="layer-nodes">
					{#each layout.domOrder as id (id)}
						{@const node = graph.nodes.get(id)}
						{@const rect = pos.get(id)}
						{#if node && rect}
							<CanvasNodeCard
								{node}
								{rect}
								{graph}
								selected={id === selectedId}
								dim={Boolean(match) && !match!.nodes.has(id)}
								faded={!match && Boolean(activeId) && !(related?.has(id) ?? true)}
								dragging={draggingId === id}
								armed={armedId === id}
								{nicRates}
								rateText={node.kind === 'switch' ? fmtRate(traffic?.networks?.[node.netId]) : node.kind === 'lb' ? fmtRate(traffic?.load_balancers?.[id]) : null}
								dataTour={id === firstRouterId ? 'admin-network-resource' : undefined}
								enterIndex={enterBands?.get(id) ?? null}
								setSelected={select}
								linkable={Boolean(onConnect || onCreateCable) && canStartLink(graph, id, projectId)}
								linkTarget={link ? (id === link.sourceId ? null : link.targets.has(id) ? 'valid' : 'invalid') : null}
								onselect={select}
								onhover={setHover}
								onfocusnode={onNodeFocus}
								onblurnode={onNodeBlur}
							/>
						{/if}
					{/each}
				</div>
			</div>
			<CanvasDomainLayer groups={graph.domainGroups ?? []} rects={geometry.domains} {query} {domainGroupLabel} panX={vp.panX} panY={vp.panY} k={vp.k} />
			<CanvasHud labels={hudLabels} badges={hudBadges} obstacles={hudObstacles} viewportWidth={vw} viewportHeight={vh} {badgesHidden} {selectedNetId} onselectnet={selectNetwork} entering={arrival.active} />


			{#if offscreen}
				<div class="offscreen-hint" data-hud-control>
					<Button variant="secondary" size="sm" onclick={() => fitAll()}>{t('canvas.returnContent')}</Button>
				</div>
			{/if}
			{#if manualCount > 0}
				<div class="manual-chip" data-hud-control>
					<Button variant="subtle" size="xs" onclick={resetLayout}>{t('canvas.manualLayout', { count: manualCount })}</Button>
				</div>
			{/if}
		</div>
		{#if selectedId && !ownershipOverview}<p class="selection-note">{t('canvas.directConnections')}</p>{/if}
		<details class="stage-help">
			<summary>{t('canvas.helpTitle')}</summary>
			<p id={helpId}><RichText segments={t.rich('canvas.help')} tags={{ key: keyboardKey }} /></p>
		</details>
	</div>

	<div class="sr-only" aria-live="polite" aria-atomic="true">{liveText}</div>
</div>

<style>
	/* 작업 영역을 가득 채운다: 툴바 한 줄 + 남는 높이를 모두 쓰는 면. 범례·안내·도움말은 면 위에 얹는다. */
	.canvas-view { display: flex; flex: 1 1 0; flex-direction: column; min-width: 0; min-height: 0; container-type: inline-size; }
	.selection-note {
		position: absolute;
		left: 50%;
		bottom: 3.5rem;
		transform: translateX(-50%);
		width: max-content;
		max-width: calc(100% - 1rem);
		margin: 0;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
		padding: 0.25rem 0.625rem;
		font-size: 0.8125rem;
		color: var(--color-ink-2);
		pointer-events: none;
	}
	.stage-legend {
		position: absolute;
		top: 0.5rem;
		right: 0.5rem;
		z-index: 6;
		max-width: min(40rem, calc(100% - 1rem));
		max-height: calc(100% - 1rem);
		overflow: auto;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
		padding: 0.75rem;
		box-shadow: var(--shadow-restraint);
	}
	.mono { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
	.stage { position: relative; display: flex; flex: 1 1 0; flex-direction: column; min-height: 8rem; overflow: hidden; }
	:global(.light) .viewport { background-color: var(--color-surface-base); }
	.viewport {
		position: relative;
		overflow: hidden;
		flex: 1 1 0;
		min-height: 0;
		background-color: var(--color-surface-canvas);
		background-image:
			linear-gradient(var(--color-topology-grid-major) 1px, transparent 1px),
			linear-gradient(90deg, var(--color-topology-grid-major) 1px, transparent 1px),
			linear-gradient(var(--color-topology-grid-minor) 1px, transparent 1px),
			linear-gradient(90deg, var(--color-topology-grid-minor) 1px, transparent 1px);
		touch-action: none;
		cursor: grab;
		user-select: none;
		-webkit-user-select: none;
		outline: none;
	}
	.viewport:focus-visible { box-shadow: inset 0 0 0 2px var(--color-line-2); }
	.viewport.is-panning { cursor: grabbing; }
	.world { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
	.world.is-gesturing { will-change: transform; }
	.layer-flow { position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }
	/* 첫 도착 때 패킷은 경로 draw-in(cascade 상한 + data)이 끝난 뒤에 나타난다 */
	.layer-flow.is-entering {
		animation: motion-fade var(--motion-duration-panel) var(--motion-ease-out)
			calc(var(--motion-duration-stagger) * 8 + var(--motion-duration-data)) backwards;
	}
	.layer-flow :global(.flow-dot) { fill: var(--net); stroke: var(--color-surface-base); stroke-width: 1; pointer-events: none; }
	.viewport.is-linking { cursor: crosshair; }
	.layer-link { position: absolute; left: 0; top: 0; overflow: visible; pointer-events: none; }
	.edge-link { fill: none; stroke: var(--color-accent); stroke-width: 2; stroke-dasharray: 6 4; stroke-linecap: round; vector-effect: non-scaling-stroke; }
	.edge-link.is-snapped { stroke-dasharray: none; stroke-width: 2.5; }
	.edge-pending { fill: none; stroke: var(--color-topology-link); stroke-width: 2; stroke-dasharray: 4 4; vector-effect: non-scaling-stroke; }
	.link-endpoint { fill: var(--color-accent); stroke: var(--color-surface-base); stroke-width: 1; }
	/* 라우터 없는 격리 망의 기존 점 표시를 유지한다. 방향은 모든 NIC에서 각각의 TX/RX 측정값을 따른다. */
	.layer-flow :global(.flow-dot.is-internal) { stroke: none; }
	.layer-nodes { position: absolute; left: 0; top: 0; width: 0; height: 0; }
	.offscreen-hint { position: absolute; left: 50%; top: 0.75rem; transform: translateX(-50%); }
	.manual-chip { position: absolute; left: 0.75rem; bottom: 0.75rem; }
	.stage-help {
		position: absolute;
		right: 0.5rem;
		bottom: 0.5rem;
		z-index: 5;
		max-width: min(32rem, calc(100% - 1rem));
		max-height: calc(100% - 1rem);
		overflow: auto;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
		padding: 0 0.625rem;
		font-size: 0.8125rem;
		color: var(--color-ink-2);
	}
	.stage-help summary { cursor: pointer; min-height: 36px; display: list-item; align-content: center; }
	.stage-help summary:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.stage-help p { max-width: 75ch; margin: 0.375rem 0; }
	.viewport[hidden] { display: none; }
	.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
	@media (forced-colors: active) {
		.viewport:focus-visible { outline: 2px solid CanvasText; }
	}
</style>
