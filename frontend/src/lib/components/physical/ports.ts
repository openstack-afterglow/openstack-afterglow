/** Pure presentation helpers for physical ports and cables (no fetching, no stores). */
export type JackState = 'up' | 'down' | 'unknown';
export type SpeedTier = '100g' | '40g' | '25g' | '10g' | '1g' | '100m' | 'unknown';
export type CableTone = 'verified' | 'declared' | 'down' | 'unknown' | 'conflict';

export function jackState(value: string | null | undefined): JackState {
	const v = (value ?? '').toLowerCase();
	if (v === 'up' || v === 'active' || v === 'lower_layer_up') return 'up';
	if (v === 'down' || v === 'lowerlayerdown' || v === 'notpresent') return 'down';
	return 'unknown';
}

export function speedTier(mbps: number | null | undefined): SpeedTier {
	if (!mbps || mbps <= 0) return 'unknown';
	if (mbps >= 100_000) return '100g';
	if (mbps >= 40_000) return '40g';
	if (mbps >= 25_000) return '25g';
	if (mbps >= 10_000) return '10g';
	if (mbps >= 1_000) return '1g';
	return '100m';
}

/** "10G", "2.5G", "100M"; null when the link speed was not reported. */
export function speedLabel(mbps: number | null | undefined): string | null {
	if (!mbps || mbps <= 0) return null;
	if (mbps >= 1000) { const g = mbps / 1000; return `${Number.isInteger(g) ? g : g.toFixed(1)}G`; }
	return `${mbps}M`;
}

/** SFP cage for ≥10G optics/DAC, RJ45 otherwise (a visual convention, not a measured connector type). */
export function connector(mbps: number | null | undefined): 'sfp' | 'rj45' {
	return (mbps ?? 0) >= 10_000 ? 'sfp' : 'rj45';
}

/** Bytes/s → compact bit rate, e.g. "3.6 Mbps". */
export function bitRate(bytesPerSecond: number | null | undefined): string | null {
	if (bytesPerSecond === null || bytesPerSecond === undefined || !Number.isFinite(bytesPerSecond)) return null;
	const bits = bytesPerSecond * 8;
	const units = ['bps', 'Kbps', 'Mbps', 'Gbps', 'Tbps'];
	let value = bits, unit = 0;
	while (value >= 1000 && unit < units.length - 1) { value /= 1000; unit++; }
	return `${value >= 100 || unit === 0 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

export function cableTone(evidence: string | null | undefined, state: string | null | undefined, conflict = false): CableTone {
	if (conflict) return 'conflict';
	if (!evidence) return 'unknown';
	const s = (state ?? '').toLowerCase();
	if (s === 'down' || s === 'error') return 'down';
	if (evidence === 'operator_declared') return 'declared';
	return s === 'stale' || s === 'unmeasured' ? 'unknown' : 'verified';
}

/** Orthogonal cable route between two points: horizontal-first with one rounded vertical jog. */
export function orthogonalPath(x1: number, y1: number, x2: number, y2: number, radius = 6): string {
	if (Math.abs(y1 - y2) < 0.5) return `M ${x1} ${y1} H ${x2}`;
	const mid = (x1 + x2) / 2;
	const dirX = x2 >= x1 ? 1 : -1, dirY = y2 >= y1 ? 1 : -1;
	const r = Math.max(0, Math.min(radius, Math.abs(x2 - x1) / 2, Math.abs(y2 - y1) / 2));
	return [
		`M ${x1} ${y1}`,
		`H ${mid - dirX * r}`,
		`Q ${mid} ${y1} ${mid} ${y1 + dirY * r}`,
		`V ${y2 - dirY * r}`,
		`Q ${mid} ${y2} ${mid + dirX * r} ${y2}`,
		`H ${x2}`,
	].join(' ');
}

/** "100,200-210" → [{from:100,to:100},{from:200,to:210}] (display only). */
export function vlanRanges(value: string | null | undefined): { from: number; to: number }[] {
	if (!value) return [];
	return value.split(',').flatMap((part) => {
		const [a, b] = part.split('-').map((item) => Number.parseInt(item, 10));
		if (!Number.isFinite(a)) return [];
		return [{ from: a, to: Number.isFinite(b) ? b : a }];
	});
}

/** True when the canonical range text ("1,100-110") includes the VLAN id. */
export function vlanContains(value: string | null | undefined, id: number): boolean {
	return vlanRanges(value).some((range) => range.from <= id && id <= range.to);
}

export interface VlanLabel { kind: 'access' | 'trunk' | 'hybrid' | 'pvid'; id: number | null }
interface VlanView {
	mode: 'access' | 'trunk' | 'hybrid' | null; access_vlan: number | null; native_vlan: number | null; pvid: number | null;
	untagged_vlans: string | null; tagged_vlans: string | null; member_vlans: string | null;
}

/**
 * Short port label from the merged VLAN view. A PVID without a known mode stays a "pvid" (it is the
 * ingress VLAN, not proof of an access port); null means nothing short can be said honestly.
 */
export function vlanLabel(vlan: VlanView | null | undefined): VlanLabel | null {
	if (!vlan) return null;
	if (vlan.mode === 'access') return { kind: 'access', id: vlan.access_vlan ?? vlan.pvid };
	if (vlan.mode === 'trunk' || vlan.mode === 'hybrid') return { kind: vlan.mode, id: vlan.native_vlan };
	return vlan.pvid === null ? null : { kind: 'pvid', id: vlan.pvid };
}

/** How a port carries one VLAN according to its merged view; null when it does not. */
export function vlanCarriage(vlan: VlanView | null | undefined, id: number): 'untagged' | 'tagged' | 'member' | 'pvid' | null {
	if (!vlan) return null;
	if (vlanContains(vlan.untagged_vlans, id)) return 'untagged';
	if (vlanContains(vlan.tagged_vlans, id)) return 'tagged';
	if (vlanContains(vlan.member_vlans, id)) return 'member';
	return vlan.pvid === id ? 'pvid' : null;
}

/** "20", " 20 " → 20; anything that is not a VLAN id 1-4094 → null (the filter is then off). */
export function parseVlanId(value: string): number | null {
	const text = value.trim();
	if (!/^\d{1,4}$/.test(text)) return null;
	const id = Number.parseInt(text, 10);
	return id >= 1 && id <= 4094 ? id : null;
}

/** Speed tiers reuse chart tokens (no new palette): 10G purple and 1G green as in common NMS maps. */
export const SPEED_TONE: Record<SpeedTier, string> = {
	'100g': 'var(--color-chart-6)',
	'40g': 'var(--color-chart-6)',
	'25g': 'var(--color-chart-1)',
	'10g': 'var(--color-chart-5)',
	'1g': 'var(--color-chart-2)',
	'100m': 'var(--color-chart-4)',
	unknown: 'var(--color-ink-3)',
};

export const CABLE_TONE: Record<CableTone, string> = {
	verified: 'var(--color-chart-2)',
	declared: 'var(--color-chart-1)',
	down: 'var(--color-state-danger)',
	unknown: 'var(--color-line-2)',
	conflict: 'var(--color-state-warning)',
};

/** Rack label: "Te1/0/4" → "4", "eth0" → "eth0" (the full name stays in the accessible label). */
export function shortPortLabel(name: string): string {
	const match = /(\d+)$/.exec(name);
	return match && /[/.:]/.test(name) ? match[1] : name;
}

/** Vertical-first variant for stacked (mobile) layouts. */
export function verticalPath(x1: number, y1: number, x2: number, y2: number, radius = 6): string {
	if (Math.abs(x1 - x2) < 0.5) return `M ${x1} ${y1} V ${y2}`;
	const mid = (y1 + y2) / 2;
	const dirX = x2 >= x1 ? 1 : -1, dirY = y2 >= y1 ? 1 : -1;
	const r = Math.max(0, Math.min(radius, Math.abs(x2 - x1) / 2, Math.abs(y2 - y1) / 2));
	return [
		`M ${x1} ${y1}`,
		`V ${mid - dirY * r}`,
		`Q ${x1} ${mid} ${x1 + dirX * r} ${mid}`,
		`H ${x2 - dirX * r}`,
		`Q ${x2} ${mid} ${x2} ${mid + dirY * r}`,
		`V ${y2}`,
	].join(' ');
}

/** Port is carrying traffic when the observed byte rate is positive (null is not activity). */
export function isActive(rx: number | null | undefined, tx: number | null | undefined): boolean {
	return (rx ?? 0) > 0 || (tx ?? 0) > 0;
}
