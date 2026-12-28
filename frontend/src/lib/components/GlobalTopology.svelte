<script lang="ts">
	import { t } from '$lib/i18n/ns/topology';
	import { domainGroupLabel, groupNetworksByDomain } from './topology/domainGroups';
	import { onMount, untrack, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import NetworkLane from './topology/NetworkLane.svelte';
	import ConnectionOverlay from './topology/ConnectionOverlay.svelte';
	import TopologyHeader from './topology/TopologyHeader.svelte';
	import TopologySidebar from './topology/TopologySidebar.svelte';
	import { createTopologyDerivedController } from './topology/topologyDerivedController.svelte.ts';
	import { createFirstArrival } from './topology/firstArrival.svelte.ts';
	import { LANE_GAP, LANE_PAD, SIDEBAR_W, SIDEBAR_W_NARROW, fitLaneWidth } from './topology/topologyHelpers.ts';
	import type {
		TopologyData, TopologyTraffic, TopologyLoadBalancer, ItemRow,
	} from './topology/types.ts';

	let {
		data,
		projectId = null,
		showAll = false,
		arrivalScope = projectId ?? '',
		adminView = false,
		fitWidth: _fitWidth = false,
		traffic = null,
		selectedId: selectedIdProp = undefined as string | null | undefined,
		onSelectInstance = undefined,
		onSelectRouter = undefined,
		onSelectLoadBalancer = undefined,
		onIntentInstance = undefined,
		onIntentRouter = undefined,
		onCancelIntent = undefined,
	}: {
		data: TopologyData;
		projectId?: string | null;
		showAll?: boolean;
		arrivalScope?: string;
		adminView?: boolean;
		fitWidth?: boolean;
		traffic?: TopologyTraffic | null;
		selectedId?: string | null;
		onSelectInstance?: (id: string) => void;
		onSelectRouter?: (id: string) => void;
		onSelectLoadBalancer?: (lb: TopologyLoadBalancer) => void;
		onIntentInstance?: (id: string) => void;
		onIntentRouter?: (id: string) => void;
		onCancelIntent?: () => void;
	} = $props();

	// selectedId: 부모가 prop 으로 전달하면 controlled, 아니면 내부 상태 사용
	let _selectedId = $state<string | null>(null);
	const selectedId = $derived(selectedIdProp !== undefined ? selectedIdProp : _selectedId);
	let hoveredId = $state<string | null>(null);
	let isLight = $state(false);
	let searchTerm = $state('');
	let highlightedNetId = $state<string | null>(null);
	let groupCollapsed = $state({ router: false, lb: false, instance: false });
	let containerEl = $state<HTMLElement | null>(null);
	let sidebarEl = $state<HTMLElement | null>(null);
	let sidebarHeight = $state(0);
	let scrollEl = $state<HTMLElement | null>(null);
	let headEl = $state<HTMLElement | null>(null);
	let scrollLeft = $state(0);
	// 작업 영역 크기: 레인은 남는 폭을 나눠 갖고, 레일은 최소한 영역 바닥까지 내려간다.
	let areaW = $state(0);
	let areaH = $state(0);
	let headH = $state(0);
	// 좁은 화면에서는 고정 리소스 열을 줄여 레인이 보이게 한다.
	const sidebarW = $derived(areaW > 0 && areaW < 640 ? SIDEBAR_W_NARROW : SIDEBAR_W);
	let anchors = $state(new Map<string, { x: number; y: number }>());

	function onBodyScroll() { scrollLeft = scrollEl?.scrollLeft ?? 0; }

	const ctrl = createTopologyDerivedController({
		data: () => data,
		projectId: () => projectId,
		showAll: () => showAll,
		adminView: () => adminView,
		traffic: () => traffic,
		selectedId: () => selectedId,
		hoveredId: () => hoveredId,
		anchors: () => anchors,
		sidebarHeight: () => sidebarHeight,
		searchTerm: () => searchTerm,
		sidebarW: () => sidebarW,
		laneWidth: (count) => fitLaneWidth(areaW, sidebarW, count),
		minLaneHeight: () => (areaH > headH ? areaH - headH : 0),
	});

	// 진입 모션은 스코프(프로젝트·전체 보기)별 첫 도착에만 켠다. 자동 갱신·재측정·스크롤·검색·그룹 접기는 다시 켜지 않는다.
	const arrival = createFirstArrival({
		scope: () => arrivalScope,
		data: () => data,
		filter: () => `${projectId ?? ''}|${showAll}|${searchTerm}|${groupCollapsed.router}|${groupCollapsed.lb}|${groupCollapsed.instance}`,
		ready: () => ctrl.orderedNetworks.length > 0 || ctrl.filteredRows.length > 0 || ctrl.filteredLbItems.length > 0,
	});

	function offsetWithin(el: HTMLElement, ancestor: HTMLElement): { x: number; y: number } {
		let x = 0, y = 0;
		let cur: HTMLElement | null = el;
		while (cur && cur !== ancestor) {
			x += cur.offsetLeft;
			y += cur.offsetTop;
			cur = cur.offsetParent as HTMLElement | null;
		}
		return { x, y };
	}

	function measureAnchors() {
		if (!sidebarEl) return;
		const m = new Map<string, { x: number; y: number }>();
		for (const el of sidebarEl.querySelectorAll<HTMLElement>('[data-anchor-key]')) {
			const key = el.dataset.anchorKey;
			if (!key) continue;
			const off = offsetWithin(el, sidebarEl);
			m.set(key, { x: off.x + el.offsetWidth, y: off.y + el.offsetHeight / 2 });
		}
		untrack(() => { anchors = m; });
	}

	function measureArea() {
		untrack(() => {
			areaW = scrollEl?.clientWidth ?? 0;
			areaH = scrollEl?.clientHeight ?? 0;
			headH = headEl?.offsetHeight ?? 0;
		});
	}

	let raf = 0;
	function scheduleMeasure() {
		cancelAnimationFrame(raf);
		raf = requestAnimationFrame(() => measureAnchors());
	}

	onMount(() => {
		isLight = document.documentElement.classList.contains('light');
		const themeObs = new MutationObserver(() => {
			isLight = document.documentElement.classList.contains('light');
		});
		themeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

		const ro = new ResizeObserver((entries) => {
			for (const entry of entries) {
				if (entry.target === sidebarEl) {
					untrack(() => { sidebarHeight = entry.contentRect.height; });
				}
			}
			measureArea();
			scheduleMeasure();
		});
		if (containerEl) ro.observe(containerEl);
		if (sidebarEl) ro.observe(sidebarEl);
		if (scrollEl) ro.observe(scrollEl);

		tick().then(() => {
			if (sidebarEl) sidebarHeight = sidebarEl.offsetHeight;
			measureArea();
			measureAnchors();
		});

		return () => { themeObs.disconnect(); ro.disconnect(); cancelAnimationFrame(raf); };
	});

	$effect(() => {
		void ctrl.filteredRows; void ctrl.filteredLbItems;
		scheduleMeasure();
	});

	// 헤더 행은 네트워크가 도착한 뒤에 생기고, 폭이 바뀌면 카드 열 위치도 다시 잰다.
	$effect(() => {
		void headEl; void ctrl.laneW; void sidebarW; void ctrl.orderedNetworks.length;
		tick().then(() => { measureArea(); scheduleMeasure(); });
	});


	function intentRow(row: ItemRow) {
		if (row.type === 'instance') onIntentInstance?.(row.id);
		else if (row.type === 'router') onIntentRouter?.(row.id);
	}
	function selectRow(row: ItemRow) {
		onCancelIntent?.();
		if (selectedIdProp === undefined) {
			_selectedId = _selectedId === row.id ? null : row.id;
		}
		if (row.type === 'instance') {
			onSelectInstance?.(row.id);
			if (!onSelectInstance) goto(`/dashboard/instances/${row.id}`);
		} else if (row.type === 'router') onSelectRouter?.(row.id);
	}

	function selectLb(lb: TopologyLoadBalancer) {
		onCancelIntent?.();
		if (selectedIdProp === undefined) {
			_selectedId = _selectedId === lb.id ? null : lb.id;
		}
		onSelectLoadBalancer?.(lb);
	}
</script>


<!-- 검색 줄은 고정하고, 레인은 이 컴포넌트 안에서만 두 방향으로 스크롤한다. -->
<div class="lane-view" bind:this={containerEl}>
	<div class="lane-search">
		<TopologyHeader
			bind:searchTerm
			{isLight}
			{traffic}
			totalTraffic={ctrl.totalTraffic}
		/>
	</div>

	<div class="lane-scroll" data-lane-scroll bind:this={scrollEl} onscroll={onBodyScroll}>
		<div class="lane-content">
			{#if ctrl.orderedNetworks.length > 0}
				<!-- 네트워크 헤더 행: 세로 스크롤에도 위에 남고, 왼쪽 빈칸은 가로 스크롤에도 남는다. -->
				<div class="lane-head" bind:this={headEl}>
					<div class="lane-corner" style="width: {sidebarW}px"></div>
					<div class="flex-shrink-0" style="width: {ctrl.canvasContentW}px">
						{#if adminView}
							<div class="flex text-xs text-ink-1" style="gap: {LANE_GAP}px; padding: 0.5rem {LANE_PAD}px 0">
								{#each groupNetworksByDomain(ctrl.orderedNetworks) as group (group.id)}
									<div class="truncate rounded border border-line-2 px-2 py-1" data-lane-domain={group.id} style="width: {group.netIds.length * (ctrl.laneW + LANE_GAP) - LANE_GAP}px" title="{domainGroupLabel(group)} — {t('domain.ownershipOnly')}">{domainGroupLabel(group)}</div>
								{/each}
							</div>
						{/if}
						<div class="flex py-2" style="gap: {LANE_GAP}px; padding-left: {LANE_PAD}px; padding-right: {LANE_PAD}px">
							{#each ctrl.orderedNetworks as net, i (net.id)}
								<div style="width: {ctrl.laneW}px; flex-shrink: 0">
									<NetworkLane
										mode="card"
										{net}
										color={ctrl.netColors.get(net.id) ?? '#3b82f6'}
										{traffic}
										highlighted={highlightedNetId === net.id}
										dimmed={highlightedNetId !== null && highlightedNetId !== net.id}
										laneHeight={ctrl.laneHeight}
										onSelect={() => { highlightedNetId = highlightedNetId === net.id ? null : net.id; }}
										entering={arrival.active}
										enterIndex={i}
									/>
								</div>
							{/each}
						</div>
					</div>
				</div>
			{/if}

			<div class="flex items-start relative">
				<!-- 사이드바: sticky left, sidebarEl 에 바인딩하여 anchor 측정 기준점 확보 -->
				<div
					class="sticky left-0 z-20 flex-shrink-0 flex flex-col gap-3 pl-2 pr-4"
					style="width: {sidebarW}px; background: var(--color-surface-base)"
					bind:this={sidebarEl}
				>
					<TopologySidebar
						routerRows={ctrl.routerRows}
						filteredLbItems={ctrl.filteredLbItems}
						instanceRows={ctrl.instanceRows}
						{selectedId}
						bind:hoveredId
						netColors={ctrl.netColors}
						instNetBps={ctrl.instNetBps}
						{isLight}
						bind:groupCollapsed
						onSelectRow={selectRow}
						onSelectLb={selectLb}
						onScheduleMeasure={scheduleMeasure}
						onIntentRow={intentRow}
						{onCancelIntent}
						entering={arrival.active}
						sidebarOrder={ctrl.sidebarOrder}
					/>
				</div>

				<!-- 네트워크 레인 (rail 모드: 헤더 카드는 sticky 행에 별도) -->
				<div class="flex-shrink-0" style="width: {ctrl.canvasContentW}px">
					{#if ctrl.orderedNetworks.length === 0}
						<div class="flex items-center justify-center h-40 text-sm"
						     style="color: {isLight ? '#9ca3af' : '#4b5563'}">
							{t('empty.networks')}
						</div>
					{:else}
						<div class="flex" style="gap: {LANE_GAP}px; padding: 0 {LANE_PAD}px">
							{#each ctrl.orderedNetworks as net, i (net.id)}
								<div style="width: {ctrl.laneW}px; flex-shrink: 0">
									<NetworkLane
										mode="rail"
										{net}
										color={ctrl.netColors.get(net.id) ?? '#3b82f6'}
										{traffic}
										highlighted={highlightedNetId === net.id}
										dimmed={highlightedNetId !== null && highlightedNetId !== net.id}
										laneHeight={ctrl.laneHeight}
										entering={arrival.active}
										enterIndex={i}
									/>
								</div>
							{/each}
						</div>
					{/if}
				</div>

				<ConnectionOverlay
					width={sidebarW + ctrl.canvasContentW}
					height={sidebarHeight || 400}
					connections={ctrl.connections}
					laneXMap={ctrl.laneXMap}
					{anchors}
					lbCurves={ctrl.lbCurves}
					stickyOffsetX={scrollLeft}
					selectedKey={selectedId}
					hoveredKey={hoveredId}
					entering={arrival.active}
				/>
			</div>
		</div>
	</div>
</div>

<style>
	.lane-view { display: flex; flex: 1 1 0; flex-direction: column; min-width: 0; min-height: 0; }
	.lane-search { flex: none; padding: 0.5rem 0.75rem; border-bottom: 1px solid var(--color-line); }
	.lane-scroll { flex: 1 1 0; min-height: 0; overflow: auto; overscroll-behavior: contain; }
	.lane-content { width: max-content; min-width: 100%; }
	.lane-head { position: sticky; top: 0; z-index: 30; display: flex; align-items: stretch; margin-bottom: 0.25rem; background: var(--color-surface-base); }
	.lane-corner { position: sticky; left: 0; z-index: 1; flex: none; background: var(--color-surface-base); }
</style>
