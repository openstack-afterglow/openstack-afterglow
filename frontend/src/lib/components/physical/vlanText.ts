import { t } from '$lib/i18n/ns/physical-ports';
import type { PortVlan, PortVlanEvidence } from '$lib/types/physicalPath';
import { vlanLabel } from './ports';

type View = Pick<PortVlan, 'mode' | 'access_vlan' | 'native_vlan' | 'pvid' | 'untagged_vlans' | 'tagged_vlans' | 'member_vlans'>;

/** Cable-end label: "VLAN 20", "trunk", "hybrid" or "PVID 1"; null when not collected. Call at render time. */
export function vlanShort(vlan: View | null | undefined): string | null {
	const label = vlanLabel(vlan);
	if (!label) return null;
	if (label.kind === 'access') return label.id === null ? t('vlan.mode.access') : `VLAN ${label.id}`;
	if (label.kind === 'pvid') return `PVID ${label.id}`;
	return t(`vlan.mode.${label.kind}`);
}

/** Rack badge under a jack: "20" (access), "T"/"H" (trunk/hybrid), "P1" (PVID only). */
export function vlanBadge(vlan: View | null | undefined): string | null {
	const label = vlanLabel(vlan);
	if (!label) return null;
	if (label.kind === 'access') return label.id === null ? 'A' : String(label.id);
	if (label.kind === 'pvid') return `P${label.id}`;
	return label.kind === 'trunk' ? 'T' : 'H';
}

/** One line for tooltips and evidence rows, e.g. "트렁크 · 네이티브 VLAN 1 · 태그 100-110". */
export function vlanSummary(vlan: View | PortVlanEvidence | null | undefined): string {
	if (!vlan) return t('vlan.notCollected');
	const parts: string[] = [];
	if (vlan.mode === 'access') parts.push(vlan.access_vlan === null ? t('vlan.mode.access') : t('vlan.accessValue', { vlan: String(vlan.access_vlan) }));
	else if (vlan.mode) parts.push(t(`vlan.mode.${vlan.mode}`));
	if (vlan.mode !== 'access' && vlan.native_vlan !== null) parts.push(t('vlan.nativeValue', { vlan: String(vlan.native_vlan) }));
	if (vlan.pvid !== null && vlan.pvid !== vlan.access_vlan && vlan.pvid !== vlan.native_vlan) parts.push(`PVID ${vlan.pvid}`);
	if (vlan.tagged_vlans) parts.push(t('vlan.taggedValue', { vlans: vlan.tagged_vlans }));
	if (vlan.untagged_vlans && vlan.mode !== 'access') parts.push(t('vlan.untaggedValue', { vlans: vlan.untagged_vlans }));
	if (vlan.member_vlans) parts.push(t('vlan.memberValue', { vlans: vlan.member_vlans }));
	return parts.length ? parts.join(' · ') : t('vlan.notCollected');
}
