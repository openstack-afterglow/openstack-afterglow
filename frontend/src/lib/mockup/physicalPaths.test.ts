import { describe, expect, it } from 'vitest';
import { mockPhysicalPaths } from './physicalPaths';
import { isMockupPathAllowed } from './contracts';
import type { PhysicalPath, SwitchDetail } from '$lib/types/physicalPath';

describe('tutorial physical-path fixture', () => {
	it('serves admin-only physical paths and switch pages', () => {
		expect(mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/instances/vm-1', 'on')).toBeUndefined();
		const instance = mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/instances/vm-1', 'admin') as { subject: { id: string }; cables: unknown[] };
		expect(instance.subject.id).toBe('vm-1');
		expect(instance.cables).toHaveLength(2);
		const network = mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/networks/net-1', 'admin') as { carriage: unknown[] };
		expect(network.carriage).toHaveLength(2);
		expect((mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/switches/switch%3Adms-core-sw1', 'admin') as { ports: unknown[] }).ports).toHaveLength(24);
		const overview = mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/cables', 'admin') as { cables: { evidence: string }[]; switches: unknown[] };
		expect(overview.cables.map((row) => row.evidence).sort()).toEqual(['lldp', 'lldp', 'lldp', 'operator_declared']);
		expect(overview.switches).toHaveLength(2);
		expect(mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/cables', 'on')).toBeUndefined();
		expect(mockPhysicalPaths('POST', '/api/v1/admin/physical-paths/declared-links', 'admin')).toBeUndefined();
		expect(mockPhysicalPaths('POST', '/api/v1/admin/physical-paths/declared-port-vlans', 'admin')).toBeUndefined();
		expect(isMockupPathAllowed('admin', '/admin/infrastructure-topology/switches/switch%3Adms-core-sw1')).toBe(true);
		expect(isMockupPathAllowed('on', '/admin/infrastructure-topology/switches')).toBe(false);
	});

	it('shows evidenced port VLANs and leaves unpolled ports not collected', () => {
		const detail = mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/switches/switch%3Adms-core-sw1', 'admin') as SwitchDetail;
		const byName = new Map(detail.ports.map((row) => [row.name, row]));
		expect(byName.get('Te1/0/1')?.vlan).toMatchObject({ mode: 'trunk', native_vlan: 1, tagged_vlans: '101-110', source: 'snmp' });
		expect(byName.get('Te1/0/5')?.vlan).toMatchObject({ mode: 'access', access_vlan: 10 });
		expect(byName.get('Te1/0/4')?.vlan).toMatchObject({ mode: null, member_vlans: '101-110', source: 'declared', basis: 'declared_cable' });
		expect(byName.get('Te1/0/12')?.vlan).toBeNull();
		expect(byName.get('Te1/0/12')?.vlan_evidence).toEqual([]);
		const table = new Map((detail.vlans ?? []).map((row) => [row.vlan_id, row]));
		expect(table.get(10)?.members).toEqual([{ tagging: 'tagged', source: 'snmp', ports: ['Te1/0/23', 'Te1/0/24'] }, { tagging: 'untagged', source: 'snmp', ports: ['Te1/0/5', 'Te1/0/6'] }]);
		expect(table.get(101)?.members.map((row) => `${row.tagging}:${row.source}`)).toEqual(['member:declared', 'tagged:snmp']);
		expect(detail.vlan_collection).toMatchObject({ ports_total: 24, ports_with_evidence: 8, ports_by_source: { snmp: 7, lldp: 0, declared: 1 } });
		// The instance path view carries the same label on the switch end of each cable.
		const instance = mockPhysicalPaths('GET', '/api/v1/admin/physical-paths/instances/vm-1', 'admin') as PhysicalPath;
		expect(instance.switches[0].ports.every((row) => row.vlan?.mode === 'trunk')).toBe(true);
	});
});
