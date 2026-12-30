import { fireEvent, render, screen, within } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { auth } from '$lib/stores/auth';
import TopologyWorkbench from './TopologyWorkbench.svelte';
import { sampleTopology, sampleTraffic } from './fixtures';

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
		expect(container.querySelectorAll('.chip')).toHaveLength(data.load_balancers!.length + data.floating_ips.length);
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
	const chip = (container: HTMLElement, address: string) => [...container.querySelectorAll<HTMLElement>('.chip.fip')].find(el => el.textContent?.includes(address))!;
	it('shows floating addresses on their owner, unattached ones on the external network, and lights the whole path', async () => {
		const { container, data } = open(), ip = data.floating_ips[0], free = data.floating_ips.at(-1)!;
		expect(chip(container, ip.floating_ip_address).closest('[data-card]')?.getAttribute('data-card')).toBe(`instance:${ip.instance_id}`);
		expect(chip(container, free.floating_ip_address).closest('[data-card]')?.getAttribute('data-card')).toBe(`network:${data.networks[0].id}`);
		expect(container.querySelector('.marker')).not.toBeNull();
		await fireEvent.click(chip(container, ip.floating_ip_address));
		expect(container.querySelectorAll('[data-lit]')).toHaveLength(3);
		const inspector = screen.getByRole('complementary', { name: '인스펙터' });
		expect(within(inspector).getAllByRole('listitem').map(li => li.textContent?.split(' · ')[0])).toEqual(['외부 네트워크', '라우터', '네트워크 스위치', '인스턴스']);
		await fireEvent.click(screen.getByRole('button', { name: 'Floating IP' }));
		expect(container.querySelector('.chip.fip')).toBeNull();
		expect(container.querySelector('.marker')).toBeNull();
	});
	it('says so when there is no traffic data and draws plain links', () => {
		const { container } = open();
		expect(screen.getByText('트래픽 데이터가 없어 연결 구조만 표시합니다.')).toBeTruthy();
		expect(container.querySelector('.load')).toBeNull();
	});
	it('draws measured links, leaves router links unmeasured, and turns off', async () => {
		const { container } = render(TopologyWorkbench, { data: user, traffic: sampleTraffic(user) });
		expect(container.querySelectorAll('.rest .dash').length).toBeGreaterThan(5);
		expect(container.querySelectorAll('.rest .load.none').length).toBeGreaterThan(0);
		await fireEvent.click(container.querySelector(`[data-node="router:${user.routers[0].id}"]`)!);
		const inspector = screen.getByRole('complementary', { name: '인스펙터' });
		expect(within(inspector).getByText('라우터 트래픽은 수집하지 않습니다.')).toBeTruthy();
		await fireEvent.click(screen.getByRole('button', { name: '트래픽' }));
		expect(container.querySelector('.load')).toBeNull();
	});
	it('reads the history once per selected network and never for other devices', async () => {
		const get = vi.mocked(api.get), histories = () => get.mock.calls.filter(([url]) => String(url).includes('/traffic/history')).length;
		get.mockClear();
		const { container, rerender } = render(TopologyWorkbench, { data: user, traffic: sampleTraffic(user) });
		await fireEvent.click(container.querySelector(`[data-node="instance:${user.instances[0].id}"]`)!);
		expect(histories()).toBe(0);
		await fireEvent.click(container.querySelector(`[data-node="network:${user.networks[2].id}"]`)!);
		await rerender({ data: structuredClone(user), traffic: sampleTraffic(user, 1_798_600_015, 1) });
		expect(histories()).toBe(1);
	});
	it('stops showing rates when no new answer arrives for two minutes', async () => {
		vi.useFakeTimers();
		try {
			const { container, rerender } = render(TopologyWorkbench, { data: user, traffic: sampleTraffic(user) });
			await vi.advanceTimersByTimeAsync(119_000);
			expect(container.querySelector('.load')).not.toBeNull();
			await vi.advanceTimersByTimeAsync(2_000);
			expect(container.querySelector('.load')).toBeNull();
			expect(screen.getByText(/2분 넘게 새 값이 없어/)).toBeTruthy();
			await rerender({ data: user, traffic: sampleTraffic(user, 1_798_600_200) });
			expect(container.querySelector('.load')).not.toBeNull();
		} finally { vi.useRealTimers(); }
	});
});
