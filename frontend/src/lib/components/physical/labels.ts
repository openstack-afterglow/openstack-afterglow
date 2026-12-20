import { t } from '$lib/i18n/ns/physical-ports';

const ERRORS = ['neutron_ports_unavailable', 'agents_unavailable', 'declared_store_unavailable', 'declared_vlan_store_unavailable', 'topology_disabled', 'topology_store_unavailable', 'topology_store_invalid'] as const;
type ErrorCode = (typeof ERRORS)[number];

/** Partial-evidence codes from the physical-path API; unknown codes stay visible verbatim. */
export function evidenceErrors(codes: string[]): string {
	return codes.map((code) => ((ERRORS as readonly string[]).includes(code) ? t(`error.${code as ErrorCode}`) : code)).join(', ');
}
