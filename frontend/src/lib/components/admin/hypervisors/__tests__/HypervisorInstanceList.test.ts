import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import HypervisorInstanceList from '../HypervisorInstanceList.svelte';

const servers = [
	{ id: 'aaaaaaaa-1111', name: 'web-1', status: 'ACTIVE', project_id: 'project-alpha-id', project_name: 'Alpha', domain_id: 'domain-one-id', domain_name: 'Research', flavor: 'x', flavor_name: 'm1.small' },
	{ id: 'bbbbbbbb-2222', name: 'db-1', status: 'SHUTOFF', project_id: 'project-beta-id', project_name: 'Beta', domain_id: 'domain-two-id', domain_name: 'Operations', flavor: 'y', flavor_name: 'g1.large' },
];
function setup() {
	const onMigrate = vi.fn();
	// Without a `view` prop the component keeps reactive list state itself; a plain object would not update.
	render(HypervisorInstanceList, { servers, onMigrate, onOpenDetail: vi.fn() });
	return { onMigrate };
}
const names = () => screen.queryAllByRole('row').map((row) => row.getAttribute('aria-label')).filter(Boolean).map((label) => label!.split(' ')[0]);

afterEach(cleanup);

describe('hypervisor instance list', () => {
	it.each([
		['web', 'web-1'], ['bbbbbbbb-22', 'db-1'], ['Research', 'web-1'], ['Beta', 'db-1'], ['SHUTOFF', 'db-1'], ['g1\\.large', 'db-1'],
	])('one search box matches %s', async (query, expected) => {
		setup();
		await fireEvent.input(screen.getByRole('searchbox', { name: '인스턴스 검색' }), { target: { value: query } });
		expect(names()).toEqual([expected]);
	});

	it('has one settings trigger that sorts and filters with select all and clear', async () => {
		setup();
		expect(screen.queryByRole('combobox')).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: '필터' }));
		const panel = within(screen.getByRole('dialog'));
		await fireEvent.change(panel.getByRole('combobox'), { target: { value: 'name' } });
		expect(names()).toEqual(['db-1', 'web-1']);
		await fireEvent.click(panel.getByRole('button', { name: /프로젝트/ }));
		await fireEvent.click(panel.getByRole('checkbox', { name: 'Alpha' }));
		expect(names()).toEqual(['web-1']);
		await fireEvent.click(panel.getByRole('button', { name: '전체 선택' }));
		expect(names()).toEqual(['db-1', 'web-1']);
		expect((panel.getByRole('checkbox', { name: 'Beta' }) as HTMLInputElement).checked).toBe(true);
		await fireEvent.click(panel.getByRole('button', { name: '필터 초기화' }));
		expect((panel.getByRole('checkbox', { name: 'Alpha' }) as HTMLInputElement).checked).toBe(false);
	});

	it('copies a project ID from its name and moves with the mode matching the status', async () => {
		const writeText = vi.fn().mockResolvedValue(undefined);
		Object.assign(navigator, { clipboard: { writeText } });
		const { onMigrate } = setup();
		await fireEvent.click(screen.getByRole('button', { name: /프로젝트 Alpha/ }));
		expect(writeText).toHaveBeenCalledWith('project-alpha-id');
		const [web, db] = screen.getAllByRole('button', { name: '이동' });
		await fireEvent.click(web);
		await fireEvent.click(db);
		expect(onMigrate.mock.calls).toEqual([['aaaaaaaa-1111', 'web-1', 'live'], ['bbbbbbbb-2222', 'db-1', 'cold']]);
	});
});
