import { describe, expect, it } from 'vitest';
import { mockPhysicalPaths } from './physicalPaths';
import { isMockupPathAllowed } from './contracts';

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
		expect(isMockupPathAllowed('admin', '/admin/infrastructure-topology/switches/switch%3Adms-core-sw1')).toBe(true);
		expect(isMockupPathAllowed('on', '/admin/infrastructure-topology/switches')).toBe(false);
	});
});
