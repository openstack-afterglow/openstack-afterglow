import type { TopologyData, TopologyIpAddress, TopologyNetwork } from '$lib/types/topology';
import { packNodes } from '../iso/layout';
import type { IsoEdge, IsoNode, IsoPlatform, IsoScene, IsoStatus, IsoTone } from '../iso/types';

export const topologyPlatformId = (id: string) => `network:${id}`;
/** Each network slab carries one switch; NICs, the router and the internet uplink attach to it. */
export const topologySwitchId = (id: string) => `switch:${id}`;
export const TOPOLOGY_INTERNET_ID = 'internet';
type DraftNode = Omit<IsoNode, 'x' | 'y'>;
type SceneText = { unresolvedAddress: (address: string) => string; internet?: string; switch?: string };
type ParsedAddress = { bits: 32 | 128; value: bigint };

/** Overlap strip shared by two adjacent slabs; it holds the workloads attached to both networks. */
const STRIP = 1.4;
/** Row reserved at the north edge of every slab for its switch. */
const SWITCH_ROW = 1.15;
const ROUTER_GAP = 1.8;
const pairKey = (a: string, b: string) => (a < b ? `${a}|${b}` : `${b}|${a}`);

function statusOf(status?: string | null): IsoStatus {
	switch (status) {
		case 'ACTIVE': case 'ONLINE': return 'ok';
		case 'BUILD': case 'PENDING_CREATE': case 'PENDING_UPDATE': case 'PENDING_DELETE':
		case 'REBUILD': case 'REBOOT': case 'HARD_REBOOT': case 'RESIZE': case 'REVERT_RESIZE':
		case 'MIGRATING': case 'PASSWORD': return 'pending';
		case 'DEGRADED': case 'DRAINING': case 'VERIFY_RESIZE': case 'RESCUE': return 'warning';
		case 'ERROR': return 'error';
		case 'DOWN': case 'OFFLINE': case 'SHUTOFF': case 'PAUSED': case 'SUSPENDED': case 'INACTIVE':
		case 'SHELVED': case 'SHELVED_OFFLOADED': case 'SOFT_DELETED': return 'off';
		default: return 'unknown';
	}
}

function addressValue(address: string): ParsedAddress | null {
	if (!address.includes(':')) {
		if (!/^(?:\d{1,3}\.){3}\d{1,3}$/.test(address)) return null;
		const octets = address.split('.').map(Number);
		if (octets.some((octet) => octet > 255)) return null;
		return { bits: 32, value: octets.reduce((n, octet) => (n << 8n) | BigInt(octet), 0n) };
	}
	if (!/^[a-f\d:.]+$/i.test(address)) return null;
	try {
		// WHATWG URL validates and canonicalizes IPv6, including embedded IPv4 tails.
		const host = new URL(`http://[${address}]/`).hostname.slice(1, -1);
		const halves = host.split('::');
		const left = halves[0] ? halves[0].split(':') : [];
		const right = halves[1] ? halves[1].split(':') : [];
		const value = [...left, ...Array<string>(8 - left.length - right.length).fill('0'), ...right]
			.reduce((n, part) => (n << 16n) | BigInt(`0x${part}`), 0n);
		return { bits: 128, value };
	} catch {
		return null;
	}
}

function contains(address: ParsedAddress, cidr: string) {
	const [ip, prefixText, extra] = cidr.split('/');
	if (extra !== undefined || !/^\d{1,3}$/.test(prefixText ?? '')) return false;
	const network = addressValue(ip);
	const prefix = Number(prefixText);
	if (!network || network.bits !== address.bits || prefix > network.bits) return false;
	const shift = BigInt(network.bits - prefix);
	return (network.value >> shift) === (address.value >> shift);
}

/**
 * Read-only diagram: an attachment is drawn only when the API resolves a unique endpoint.
 * North is the upper right (−y): internet cloud → external switches → routers → tenant switches.
 */
export function topologyIsoScene(data: TopologyData, projectId: string | null, text?: SceneText): IsoScene {
	const networks = data.networks.filter((network) => network.is_external || network.is_shared || network.project_id === projectId);
	const netById = new Map(networks.map((network) => [network.id, network]));
	const byName = new Map<string, TopologyNetwork[]>();
	const subnetToNet = new Map<string, string>();
	const scopes = new Map<string, DraftNode[]>();
	const tones = new Map<string, IsoTone>();
	const nodes: IsoNode[] = [];
	const platforms: IsoPlatform[] = [];
	const edges: IsoEdge[] = [];
	const routerBlocks: DraftNode[] = [];
	const routerLinks = new Map<string, string[]>();
	const detached: DraftNode[] = [];
	for (const net of data.networks) {
		const group = byName.get(net.name) ?? [];
		group.push(net);
		byName.set(net.name, group);
	}
	for (const net of networks) {
		for (const subnet of net.subnet_details) subnetToNet.set(subnet.id, net.id);
		scopes.set(net.id, []);
		tones.set(net.id, net.is_external ? 'gateway' : net.is_shared ? 'shared' : 'internal');
	}
	function resolveAddressNetwork(addr: TopologyIpAddress) {
		if (addr.network_id) return netById.get(addr.network_id);
		const named = byName.get(addr.network_name);
		if (named?.length === 1) return netById.get(named[0].id);
		const ip = addressValue(addr.addr);
		if (!ip) return undefined;
		const matches = (named ?? data.networks).filter((network) => network.subnet_details.some((subnet) => contains(ip, subnet.cidr)));
		return matches.length === 1 ? netById.get(matches[0].id) : undefined;
	}
	function place(block: DraftNode, netId?: string | null) {
		const scope = netId ? scopes.get(netId) : undefined;
		if (!scope || !netId) detached.push(block);
		else {
			block.platformId = topologyPlatformId(netId);
			scope.push(block);
		}
	}

	for (const router of data.routers) {
		if (router.project_id !== projectId) continue;
		const gateway = router.external_gateway_network_id;
		const status = statusOf(router.status);
		const inactive = status === 'off' || status === 'error';
		const linked: string[] = [];
		routerBlocks.push({
			id: router.id, kind: 'router', tone: 'router', status, label: router.name || router.id,
			badges: [router.is_ha && 'HA', router.is_distributed && 'DVR', router.enable_snat && 'SNAT']
				.filter((value): value is string => typeof value === 'string').map((text) => ({ text, tone: 'neutral' })),
		});
		if (gateway && netById.get(gateway)?.is_external) {
			linked.push(gateway);
			edges.push({ id: `gateway:${router.id}:${gateway}`, from: topologySwitchId(gateway), to: router.id,
				kind: 'link', tone: 'gateway', bidirectional: true, label: router.external_gateway_ips.join(' · ') || undefined, inactive });
		}
		const ipsByNet = new Map<string, string[]>();
		for (const id of [...router.connected_subnet_ids, ...router.dvr_subnet_ids]) {
			const netId = subnetToNet.get(id);
			if (netId && netId !== gateway && !ipsByNet.has(netId)) ipsByNet.set(netId, []);
		}
		for (const ip of router.interface_ips) {
			const netId = subnetToNet.get(ip.subnet_id);
			if (!netId || netId === gateway) continue;
			const ips = ipsByNet.get(netId) ?? [];
			ips.push(ip.ip_address);
			ipsByNet.set(netId, ips);
		}
		for (const [netId, ips] of ipsByNet) {
			linked.push(netId);
			edges.push({ id: `router:${router.id}:${netId}`, from: router.id, to: topologySwitchId(netId),
				kind: 'link', tone: 'router', bidirectional: true, inactive, label: [...new Set(ips)].join(' · ') || undefined });
		}
		routerLinks.set(router.id, linked);
	}

	const instanceBlocks = new Map<string, DraftNode>();
	const lbBlocks = new Map<string, DraftNode>();
	const ownersByPort = new Map<string, DraftNode>();
	const ownersByFloatingAddress = new Map<string, Set<DraftNode>>();
	const homed: { block: DraftNode; attachments: string[] }[] = [];
	for (const instance of data.instances) {
		if (instance.project_id && instance.project_id !== projectId) continue;
		const block: DraftNode = { id: instance.id, kind: instance.is_database ? 'database' : 'instance',
			label: instance.name || instance.id, status: statusOf(instance.status), tone: instance.is_database ? 'internal-2' : 'internal', badges: [] };
		instanceBlocks.set(instance.id, block);
		const addressesByNet = new Map<string, string[]>();
		for (const ip of instance.ip_addresses) {
			if (ip.type === 'floating') {
				const owners = ownersByFloatingAddress.get(ip.addr) ?? new Set<DraftNode>();
				owners.add(block);
				ownersByFloatingAddress.set(ip.addr, owners);
				block.badges!.push({ text: ip.addr, tone: 'external' });
				continue;
			}
			if (ip.port_id) ownersByPort.set(ip.port_id, block);
			const net = resolveAddressNetwork(ip);
			if (!net) {
				block.badges!.push({ text: text?.unresolvedAddress(ip.addr) ?? ip.addr, tone: 'neutral' });
				continue;
			}
			const ips = addressesByNet.get(net.id) ?? [];
			ips.push(ip.addr);
			addressesByNet.set(net.id, ips);
		}
		const attachments = [...addressesByNet.keys()].sort((a, b) => Number(netById.get(a)?.is_external) - Number(netById.get(b)?.is_external) || a.localeCompare(b));
		const primary = attachments[0];
		if (primary) {
			const [first, ...remaining] = addressesByNet.get(primary)!;
			block.sublabel = first;
			for (const ip of remaining) block.badges!.push({ text: ip, tone: 'neutral' });
		}
		const inactive = block.status === 'off' || block.status === 'error';
		for (const netId of attachments) {
			edges.push({ id: `nic:${instance.id}:${netId}`, from: instance.id, to: topologySwitchId(netId),
				kind: 'link', tone: tones.get(netId) ?? 'internal', inactive,
				label: netId === primary ? undefined : addressesByNet.get(netId)?.join(' · ') });
		}
		homed.push({ block, attachments });
	}

	// Two networks sharing a workload become neighbours whose slabs overlap; the workload sits in the overlap.
	const external = networks.filter((net) => net.is_external);
	const tenant = networks.filter((net) => !net.is_external);
	const pairWeight = new Map<string, number>();
	for (const { attachments } of homed) {
		if (attachments.length !== 2) continue;
		const [a, b] = attachments;
		if (!!netById.get(a)?.is_external !== !!netById.get(b)?.is_external) continue;
		pairWeight.set(pairKey(a, b), (pairWeight.get(pairKey(a, b)) ?? 0) + 1);
	}
	const externalChains = chainNetworks(external, pairWeight);
	const tenantChains = chainNetworks(tenant, pairWeight);
	const adjacent = new Set<string>();
	for (const chain of [...externalChains, ...tenantChains]) {
		for (let i = 1; i < chain.length; i++) adjacent.add(pairKey(chain[i - 1].id, chain[i].id));
	}
	const strips = new Map<string, DraftNode[]>();
	for (const { block, attachments } of homed) {
		const key = attachments.length === 2 ? pairKey(attachments[0], attachments[1]) : '';
		if (key && adjacent.has(key)) {
			block.platformId = topologyPlatformId(attachments[0]);
			strips.set(key, [...(strips.get(key) ?? []), block]);
		} else place(block, attachments[0]);
	}

	for (const lb of data.load_balancers ?? []) {
		if (lb.project_id && lb.project_id !== projectId) continue;
		const status = statusOf(lb.provisioning_status);
		const block: DraftNode = { id: lb.id, kind: 'loadbalancer', tone: 'accent', label: lb.name || lb.id,
			sublabel: lb.vip_address ?? undefined, status: status === 'ok' ? statusOf(lb.operating_status) : status, badges: [] };
		lbBlocks.set(lb.id, block);
		if (lb.vip_port_id) ownersByPort.set(lb.vip_port_id, block);
		const netId = lb.vip_network_id && netById.has(lb.vip_network_id) ? lb.vip_network_id : lb.vip_subnet_id ? subnetToNet.get(lb.vip_subnet_id) : undefined;
		place(block, netId);
		if (netId && netById.has(netId)) {
			edges.push({ id: `nic:${lb.id}:${netId}`, from: lb.id, to: topologySwitchId(netId), kind: 'link', tone: tones.get(netId) ?? 'internal',
				inactive: block.status === 'off' || block.status === 'error' });
		}
		for (const member of lb.members) {
			const instance = member.server_id ? instanceBlocks.get(member.server_id) : undefined;
			const to = instance?.id ?? `member:${lb.id}:${member.id}`;
			const status = statusOf(member.status);
			if (!instance) {
				place({ id: to, kind: 'port', tone: 'neutral', size: 'sm', label: member.address, status, interactive: false },
					member.subnet_id ? subnetToNet.get(member.subnet_id) : undefined);
			}
			edges.push({ id: `member-link:${lb.id}:${member.id}`, from: lb.id, to, kind: 'flow', tone: 'accent',
				directed: true, inactive: status === 'off' || status === 'error', label: String(member.protocol_port) });
		}
	}

	const reportedFloatingAddresses = new Set<string>();
	for (const fip of data.floating_ips) {
		if (fip.project_id && fip.project_id !== projectId) continue;
		reportedFloatingAddresses.add(fip.floating_ip_address);
		const externalNet = fip.floating_network_id && netById.get(fip.floating_network_id)?.is_external ? fip.floating_network_id : undefined;
		const directOwner = fip.instance_id ? (instanceBlocks.get(fip.instance_id) ?? lbBlocks.get(fip.instance_id)) : undefined;
		const floatingOwners = ownersByFloatingAddress.get(fip.floating_ip_address);
		const owner = directOwner ?? (fip.port_id ? ownersByPort.get(fip.port_id) : undefined)
			?? (floatingOwners?.size === 1 ? floatingOwners.values().next().value : undefined);
		const status = statusOf(fip.status);
		if (!owner) {
			place({ id: `fip:${fip.id}`, kind: 'floating-ip', tone: 'external', size: 'sm', label: fip.floating_ip_address,
				status, interactive: false }, externalNet);
			continue;
		}
		if (!owner.badges?.some(({ text }) => text === fip.floating_ip_address)) owner.badges?.push({ text: fip.floating_ip_address, tone: 'external' });
		if (externalNet) edges.push({ id: `fip:${fip.id}`, from: topologySwitchId(externalNet), to: owner.id, kind: 'flow',
			tone: 'external', directed: true, inactive: status === 'off' || status === 'error', label: fip.floating_ip_address });
	}
	const legacyEdgeIds = new Set<string>();
	for (const instance of data.instances) {
		if (!instanceBlocks.has(instance.id)) continue;
		for (const ip of instance.ip_addresses) {
			if (ip.type !== 'floating' || reportedFloatingAddresses.has(ip.addr) || !ip.network_id || !netById.get(ip.network_id)?.is_external) continue;
			const id = `fip-legacy:${instance.id}:${ip.addr}`;
			if (legacyEdgeIds.has(id)) continue;
			legacyEdgeIds.add(id);
			edges.push({ id, from: topologySwitchId(ip.network_id), to: instance.id,
				kind: 'flow', tone: 'external', directed: true, label: ip.addr });
		}
	}

	// Lay each tier out relative to its own origin first; routers then align under the switches they join.
	const externalTier = layoutTier(externalChains, scopes, strips);
	const tenantTier = layoutTier(tenantChains, scopes, strips);
	const switchX = new Map([...externalTier.switches, ...tenantTier.switches]);
	let depth = 0;
	const cloudY = external.length ? 0.72 : null;
	if (external.length) depth = 1.6;
	const externalY = depth;
	if (external.length) depth += externalTier.height + 1;
	const routerY = depth;
	if (routerBlocks.length) depth += 1.6;
	const tenantY = depth;
	if (tenant.length) depth += tenantTier.height + 1;

	function putTier(tier: TierLayout, y0: number) {
		for (const slab of tier.slabs) {
			const { net } = slab;
			platforms.push({ id: topologyPlatformId(net.id), label: net.name || net.id,
				sublabel: net.subnet_details.map(({ cidr }) => cidr).join(' · ') || undefined,
				kind: net.is_external ? 'external-network' : net.is_shared ? 'shared-network' : 'internal-network',
				tone: tones.get(net.id)!, style: 'slab', x: slab.x, y: y0 + slab.y, w: slab.w, h: slab.h });
			const sw = tier.switches.get(net.id)!;
			const switchLabel = text?.switch ?? 'Switch';
			nodes.push({ id: topologySwitchId(net.id), kind: 'switch', tone: tones.get(net.id)!, size: 'sm', label: switchLabel,
				ariaLabel: `${switchLabel}, ${net.name || net.id}`, platformId: topologyPlatformId(net.id), x: sw.x, y: y0 + sw.y });
		}
		for (const placed of tier.nodes) nodes.push({ ...placed.node, x: placed.x, y: y0 + placed.y });
	}
	putTier(externalTier, externalY);
	if (cloudY !== null) {
		const xs = external.map((net) => switchX.get(net.id)!.x);
		nodes.push({ id: TOPOLOGY_INTERNET_ID, kind: 'internet', tone: 'external', label: text?.internet ?? 'Internet', interactive: false,
			x: xs.reduce((sum, x) => sum + x, 0) / xs.length, y: cloudY });
		for (const net of external) {
			edges.push({ id: `uplink:${net.id}`, from: TOPOLOGY_INTERNET_ID, to: topologySwitchId(net.id), kind: 'link', tone: 'gateway' });
		}
	}
	const desired = routerBlocks.map((block, index) => {
		const xs = (routerLinks.get(block.id) ?? []).map((id) => switchX.get(id)?.x).filter((x): x is number => x !== undefined);
		return { block, x: xs.length ? xs.reduce((sum, x) => sum + x, 0) / xs.length : index * ROUTER_GAP + 0.8 };
	}).sort((a, b) => a.x - b.x);
	let previous = -Infinity;
	for (const { block, x } of desired) {
		previous = Math.max(x, previous + ROUTER_GAP);
		nodes.push({ ...block, x: previous, y: routerY + 0.72 });
	}
	putTier(tenantTier, tenantY);
	if (detached.length) {
		const pack = packNodes(detached.length);
		detached.forEach((node, index) => nodes.push({ ...node, x: pack.positions[index].x, y: depth + pack.positions[index].y }));
	}
	return { nodes, platforms, edges };
}

/** Greedy path cover: heavier shared-workload pairs become neighbours, never forming a cycle or a branch. */
function chainNetworks(tier: TopologyNetwork[], weights: Map<string, number>): TopologyNetwork[][] {
	const index = new Map(tier.map((net, i) => [net.id, i]));
	const next = new Map<string, string>();
	const prev = new Map<string, string>();
	const root = new Map(tier.map((net) => [net.id, net.id]));
	const find = (id: string): string => (root.get(id) === id ? id : find(root.get(id)!));
	const pairs = [...weights.entries()].map(([key, weight]) => ({ ids: key.split('|'), weight }))
		.filter(({ ids }) => ids.every((id) => index.has(id)))
		.sort((a, b) => b.weight - a.weight || Math.min(...a.ids.map((id) => index.get(id)!)) - Math.min(...b.ids.map((id) => index.get(id)!)));
	const degree = new Map<string, number>();
	for (const { ids: [a, b] } of pairs) {
		if ((degree.get(a) ?? 0) >= 2 || (degree.get(b) ?? 0) >= 2 || find(a) === find(b)) continue;
		// Orient so each chain stays a simple list: append to a tail, prepend to a head.
		let [left, right] = [a, b];
		if (next.has(left) || prev.has(right)) [left, right] = [b, a];
		if (next.has(left) || prev.has(right)) continue;
		next.set(left, right);
		prev.set(right, left);
		degree.set(a, (degree.get(a) ?? 0) + 1);
		degree.set(b, (degree.get(b) ?? 0) + 1);
		root.set(find(a), find(b));
	}
	const byId = new Map(tier.map((net) => [net.id, net]));
	const chains: TopologyNetwork[][] = [];
	for (const net of tier) {
		if (prev.has(net.id)) continue;
		const chain: TopologyNetwork[] = [];
		for (let id: string | undefined = net.id; id; id = next.get(id)) chain.push(byId.get(id)!);
		chains.push(chain);
	}
	return chains.sort((a, b) => Math.min(...a.map(({ id }) => index.get(id)!)) - Math.min(...b.map(({ id }) => index.get(id)!)));
}

type TierSlab = { net: TopologyNetwork; x: number; y: number; w: number; h: number };
type TierNode = { node: DraftNode; x: number; y: number };
type TierLayout = { slabs: TierSlab[]; nodes: TierNode[]; switches: Map<string, { x: number; y: number }>; height: number };

/** Place chains in wrapping rows; slabs of one chain overlap by one strip each. Coordinates are tier-relative. */
function layoutTier(chains: TopologyNetwork[][], scopes: Map<string, DraftNode[]>, strips: Map<string, DraftNode[]>): TierLayout {
	const slabs: TierSlab[] = [];
	const placed: TierNode[] = [];
	const switches = new Map<string, { x: number; y: number }>();
	const stripHeight = (key: string) => {
		const count = strips.get(key)?.length ?? 0;
		return count ? SWITCH_ROW + 0.5 + 1.2 * count : 0;
	};
	const planned = chains.map((chain) => {
		let width = 0;
		let height = 0;
		const parts = chain.map((net, j) => {
			const pack = packNodes(scopes.get(net.id)!.length);
			const left = j > 0 ? STRIP : 0;
			const right = j < chain.length - 1 ? STRIP : 0;
			const leftKey = j > 0 ? pairKey(chain[j - 1].id, net.id) : '';
			const rightKey = j < chain.length - 1 ? pairKey(net.id, chain[j + 1].id) : '';
			const h = Math.max(SWITCH_ROW + pack.h, leftKey ? stripHeight(leftKey) : 0, rightKey ? stripHeight(rightKey) : 0);
			const offset = width - left;
			width = offset + left + pack.w + right;
			height = Math.max(height, h);
			return { net, pack, left, right, rightKey, h, offset };
		});
		return { parts, width, height };
	});
	const rowWidth = Math.max(10, Math.sqrt(planned.reduce((area, { width, height }) => area + (width + 1) * (height + 1), 0)));
	let x = 0;
	let y = 0;
	let rowHeight = 0;
	for (const { parts, width, height } of planned) {
		if (x && x + width > rowWidth) {
			y += rowHeight + 1;
			x = rowHeight = 0;
		}
		for (const { net, pack, left, right, rightKey, h, offset } of parts) {
			const sx = x + offset;
			slabs.push({ net, x: sx, y, w: left + pack.w + right, h });
			switches.set(net.id, { x: sx + left + pack.w / 2, y: y + 0.75 });
			scopes.get(net.id)!.forEach((node, i) => placed.push({ node, x: sx + left + pack.positions[i].x, y: y + SWITCH_ROW + pack.positions[i].y }));
			(rightKey ? strips.get(rightKey) ?? [] : []).forEach((node, i) => placed.push({ node, x: sx + left + pack.w + STRIP / 2, y: y + SWITCH_ROW + 0.85 + 1.2 * i }));
		}
		x += width + 1;
		rowHeight = Math.max(rowHeight, height);
	}
	return { slabs, nodes: placed, switches, height: rowHeight ? y + rowHeight : 0 };
}
