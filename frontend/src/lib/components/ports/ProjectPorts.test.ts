import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import { writable } from 'svelte/store';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: { get } }));
vi.mock('$lib/stores/auth', () => ({ auth: writable({ token: 'tok', projectId: 'p1' }) }));

import NetworkPorts from './NetworkPorts.svelte';
import RouterPorts from './RouterPorts.svelte';

const network = { id: 'net-1', name: 'tarsus-net', routers: [{ id: 'r1', name: 'edge' }] } as never;
const vm = { id: 'port-1', name: 'eth0', status: 'ACTIVE', network_id: 'net-1', device_owner: 'compute:nova', device_id: 'vm-1', fixed_ips: [{ ip_address: '10.0.0.5' }], project_id: 'p1' };
const router = { id: 'r1', name: 'edge', status: 'ACTIVE', project_id: 'p1', external_gateway_network_id: 'ext', external_gateway_network_name: 'public', interfaces: [{ id: 'if-1', subnet_id: 's1', subnet_name: 'subnet-a', network_id: 'net-1', ip_address: '10.0.0.1' }] };

beforeEach(() => get.mockReset());
afterEach(cleanup);

it('tarsus: reads only the project-scoped port endpoint and links the instance', async () => {
	get.mockResolvedValue([vm, { ...vm, id: 'other', name: 'other', network_id: 'net-2' }]);
	render(NetworkPorts, { network });
	expect((await screen.findByRole('link', { name: /eth0.*ACTIVE.*10\.0\.0\.5/ })).getAttribute('href')).toBe('/dashboard/compute/instances/vm-1');
	expect(get.mock.calls[0].slice(0, 3)).toEqual(['/api/v1/networks/ports?network_id=net-1', 'tok', 'p1']);
	expect(screen.queryByText('other')).toBeNull();
});

it('tarsus: keeps drawn ports while a detail refresh is pending or fails', async () => {
	get.mockResolvedValueOnce([vm]);
	const view = render(NetworkPorts, { network });
	await screen.findByText('eth0');
	get.mockRejectedValueOnce(new Error('down'));
	await view.rerender({ network: { ...(network as object) } as never });
	await screen.findByRole('alert');
	expect(screen.getByText('eth0')).toBeTruthy();
	expect(get).toHaveBeenCalledTimes(2);
});

it('tarsus: shows observed router port state and leaves the gateway unknown', async () => {
	get.mockResolvedValue([{ ...vm, id: 'if-1', name: '', status: 'DOWN', device_owner: 'network:router_interface', device_id: 'r1' }]);
	const { container } = render(RouterPorts, { router });
	await screen.findByText('DOWN');
	expect([...container.querySelectorAll('.assembly')].map(row => row.getAttribute('data-state'))).toEqual(['unknown', 'down']);
	expect(screen.getByRole('link', { name: 'subnet-a' }).getAttribute('href')).toBe('/dashboard/network/networks/net-1');
});

it('tarsus: does not link a router of another project into the dashboard', async () => {
	get.mockResolvedValue([]);
	render(RouterPorts, { router: { ...router, project_id: 'p2' } });
	expect(screen.getByText('subnet-a')).toBeTruthy();
	expect(screen.queryByRole('link')).toBeNull();
});
