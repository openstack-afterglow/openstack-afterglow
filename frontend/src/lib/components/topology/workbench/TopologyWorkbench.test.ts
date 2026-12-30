import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { auth } from '$lib/stores/auth';
import TopologyWorkbench from './TopologyWorkbench.svelte';
import { sampleTopology } from './fixtures';

vi.mock('$lib/api/client', async (original) => ({
	...await original<typeof import('$lib/api/client')>(),
	api: { get: vi.fn().mockResolvedValue({ ports: [], security_groups: [] }), post: vi.fn() },
}));

const user = sampleTopology({ projects: 1, networks: 7, instances: 20, admin: false });
const project = user.instances[0].project_id!;
function open(admin = false) {
	const data = admin ? sampleTopology({ projects: 3, networks: 7, instances: 20, admin: true }) : user;
	return { data, ...render(TopologyWorkbench, { data, admin }) };
}

describe('tarsus-topology-workbench view', () => {
	beforeEach(() => {
		localStorage.clear();
		auth.update(state => ({ ...state, token: 'tarsus', userId: 'u', projectId: project, projectName: 'Vision Lab', domainId: 'd-1', domainName: 'Research' }));
	});
	it('shows every device and named owner frame at once, without drilling down', () => {
		const { container, data } = open(true);
		expect(container.querySelectorAll('.device')).toHaveLength(data.networks.length + data.routers.length + data.instances.length);
		expect(container.querySelectorAll('.chip')).toHaveLength(data.load_balancers!.length);
		const titles = [...container.querySelectorAll('.title')].map(el => el.textContent);
		expect(titles.join()).toMatch(/AI Lab/);
		expect(titles.join()).toMatch(/Research/);
		expect(titles.join()).not.toMatch(/[0-9a-f]{8}-/);
	});
	it('names the current project for a user and hides frames on request', async () => {
		const { container } = open();
		expect(container.querySelector('.title')?.textContent).toContain('Vision Lab');
		await fireEvent.click(screen.getByRole('button', { name: '소유 그룹' }));
		expect(container.querySelector('.title')).toBeNull();
	});
	it('keeps addresses out of the picture until a device is chosen, then marks only its links', async () => {
		const { container, data } = open();
		const vm = data.instances[3], address = vm.ip_addresses[0].addr;
		expect(container.querySelector('.world')?.textContent).not.toContain(address);
		await fireEvent.click(container.querySelector(`[data-node="instance:${vm.id}"]`)!);
		expect(container.querySelectorAll('[data-lit]')).toHaveLength(vm.ip_addresses.length);
		expect(container.querySelector(`[data-node="network:${vm.ip_addresses[0].network_id}"] .note`)?.textContent).toBe(address);
		const inspector = screen.getByRole('complementary', { name: '인스펙터' });
		expect(within(inspector).getByRole('heading', { level: 3 }).textContent).toBe(vm.name);
		await fireEvent.click(within(inspector).getByRole('button', { name: '닫기' }));
		expect(container.querySelector('[data-lit]')).toBeNull();
	});
	it('highlights search matches and dims the rest', async () => {
		const { container, data } = open();
		await fireEvent.input(screen.getByRole('searchbox'), { target: { value: data.instances[2].ip_addresses[0].addr } });
		expect(container.querySelectorAll('.device.hit')).toHaveLength(1);
		expect(container.querySelectorAll('.device.dim')).toHaveLength(container.querySelectorAll('.device').length - 1);
	});
	it('restores a dragged position from the last visit', async () => {
		const { container, data, unmount } = open(), key = `instance:${data.instances[0].id}`;
		const card = container.querySelector<HTMLElement>(`[data-card="${key}"]`)!, before = parseInt(card.style.left);
		await fireEvent.keyDown(card.querySelector('button')!, { key: 'ArrowRight', shiftKey: true });
		expect(parseInt(card.style.left)).toBe(before + 10);
		unmount();
		const again = open();
		await vi.waitFor(() => expect(parseInt(again.container.querySelector<HTMLElement>(`[data-card="${key}"]`)!.style.left)).toBe(before + 10));
	});
});
