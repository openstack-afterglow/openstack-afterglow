import { afterEach, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/svelte';
import PortGrid from './PortGrid.svelte';
import PortCable from './PortCable.svelte';
import { portKind, portState, type PanelPort } from './ports';

const up: PanelPort = { id: 'p1', label: 'NIC 1', kind: 'instance', state: 'up', status: 'ACTIVE', peer: 'web-01', href: '/dashboard/compute/instances/vm1', detail: '10.0.0.5' };
const down: PanelPort = { id: 'p2', label: 'GE0/2', kind: 'router', state: 'down', status: 'DOWN' };
afterEach(cleanup);

it('renders one slot per port and links known peers with state and address labels', () => {
	const { container } = render(PortGrid, { ports: [up, down], label: 'Fixture switch' });
	expect(screen.getByRole('list', { name: 'Fixture switch' }).querySelectorAll('li')).toHaveLength(2);
	expect(screen.getByRole('link', { name: /NIC 1.*ACTIVE.*web-01.*10\.0\.0\.5/ }).getAttribute('href')).toBe(up.href);
	expect(container.querySelector('li svg[data-kind="instance"][data-state="up"]')).not.toBeNull();
	expect(container.querySelector('li svg[data-kind="router"][data-state="down"]')).not.toBeNull();
	expect(screen.getAllByRole('link')).toHaveLength(1);
});

it('draws a cable with visible endpoint labels and a distinct logical association', () => {
	const { container } = render(PortCable, { port: up, peer: 'tenant-net', href: '/net/1', logical: true });
	expect(screen.getByText('NIC 1')).toBeTruthy();
	expect(screen.getByRole('link', { name: 'tenant-net' }).getAttribute('href')).toBe('/net/1');
	expect(container.querySelector('.cable.logical')).not.toBeNull();
});

it('does not infer link or VLAN speed from missing port evidence', () => {
	expect(portState('ACTIVE')).toBe('up');
	expect(portState('LOWERLAYERDOWN')).toBe('unknown');
	expect(portState(undefined)).toBe('unknown');
	expect(portKind('network:router_gateway')).toBe('external');
	expect(portKind('network:dhcp')).toBe('dhcp');
	expect(portKind('Octavia')).toBe('loadBalancer');
});
