import { render, screen, within } from '@testing-library/svelte';
import { createRawSnippet } from 'svelte';
import { describe, expect, it, vi } from 'vitest';
import { t } from '$lib/i18n/ns/admin-compute';
import { t as volumeT } from '$lib/i18n/ns/volume';
import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
import type { AdminInstance } from '$lib/types/adminInstance';
import type { VolumeBackup, VolumeSnapshot } from '$lib/types/volume';
import AdminInstanceTable from '../../admin/instances/AdminInstanceTable.svelte';
import VolumeBackupListTable from '../../volume/backups/VolumeBackupListTable.svelte';
import VolumeSnapshotsTable from '../../volume/snapshots/VolumeSnapshotsTable.svelte';

vi.mock('$lib/utils/tableBreakpoint', () => ({ tableDesktop: { current: true } }));

/** [column key or null for a column without one, header label, text its cell must show] */
type Expected = [string | null, string, string];

const placeholder = createRawSnippet(() => ({ render: () => '<p>nothing</p>' }));

function viewOf<T>(expected: Expected[], order: string[]) {
	const columns: TableColumn<T>[] = order.map((key) => ({
		key, label: expected.find(([candidate]) => candidate === key)![1], value: () => null,
	}));
	return createTableView<T>({ rows: () => [], columns: () => columns });
}

/** Every header has exactly one cell below it; the first column is the selection checkbox. */
function expectAligned(expected: Expected[]) {
	const [head, row] = within(screen.getByRole('table')).getAllByRole('row');
	const headers = [...head.children];
	const cells = [...row.children];
	expect(headers).toHaveLength(expected.length + 1);
	expect(cells).toHaveLength(headers.length);
	expected.forEach(([key, label, text], index) => {
		expect(headers[index + 1].textContent, `header of ${key ?? label}`).toContain(label);
		expect(cells[index + 1].textContent, `cell of ${key ?? label}`).toContain(text);
		expect(headers.filter((header) => header.textContent?.trim().startsWith(label)), `one header for ${label}`).toHaveLength(1);
	});
}

function expectPlaceholderSpansTable() {
	const [head, row] = within(screen.getByRole('table')).getAllByRole('row');
	expect(row.children).toHaveLength(1);
	expect((row.children[0] as HTMLTableCellElement).colSpan).toBe(head.children.length);
}

describe('table headers line up with their cells', () => {
	const instanceColumns: Expected[] = [
		['name', t('instances.table.name'), 'vm-name'],
		['status', t('instances.table.status'), '실행 중'],
		['flavor', t('instances.table.flavor'), 'flavor-x'],
		['host', t('instances.table.host'), 'host-x'],
		['project', t('instances.table.project'), 'project-x'],
		['created', t('instances.table.createdAt'), '2026-01-02'],
		['fixedIp', t('instances.table.fixedIp'), '10.0.0.7'],
		['floatingIp', t('instances.table.floatingIp'), '203.0.113.7'],
	];
	const instance = {
		id: 'i-1', name: 'vm-name', status: 'ACTIVE', flavor: 'flavor-x', host: 'host-x', user_id: null,
		project_id: 'p-1', project_name: 'project-x', created_at: '2026-01-02T00:00:00Z',
		fixed_ips: ['10.0.0.7'], floating_ips: ['203.0.113.7'],
	};
	const instanceProps = (instances: AdminInstance[], order: string[]) => ({
		instances, view: viewOf<AdminInstance>(instanceColumns, order), placeholder,
		selectedIds: new Set<string>(), onOpen: vi.fn(), onToggleSelect: vi.fn(), onToggleAll: vi.fn(),
	});

	it.each([
		['the cell order', instanceColumns.map(([key]) => key!)],
		['another caller order', ['name', 'status', 'flavor', 'host', 'project', 'fixedIp', 'floatingIp', 'created']],
	])('admin instances with columns in %s', (_, order) => {
		render(AdminInstanceTable, instanceProps([instance], order));
		expectAligned(instanceColumns);
	});

	it('admin instances placeholder', () => {
		render(AdminInstanceTable, instanceProps([], instanceColumns.map(([key]) => key!)));
		expectPlaceholderSpansTable();
	});

	const created = '2026-01-02T03:04:05Z';
	const volumeItem = {
		id: 'item-1', name: 'item-name', status: 'available', size: 12, created_at: created,
		volume_id: 'v-1', description: '', is_incremental: true,
	};
	const volumeProps = {
		placeholder, selectedIds: new Set<string>(), selectableIds: new Set(['item-1']), selectionDisabled: false,
		onToggleSelect: vi.fn(), onToggleAll: vi.fn(), onDelete: vi.fn(),
	};
	const action = (key: 'backupListTable' | 'snapshotsTable') => volumeT(`${key}.actions`);

	const backupColumns: Expected[] = [
		['name', volumeT('backupListTable.name'), 'item-name'],
		['status', volumeT('backupListTable.status'), '사용 가능'],
		['size', volumeT('backupListTable.size'), '12'],
		[null, volumeT('backupGroups.origin'), ''],
		[null, volumeT('backupGroups.method'), volumeT('backupListTable.incremental')],
		[null, volumeT('backupGroups.creator'), ''],
		['created', volumeT('backupListTable.createdAt'), '2026'],
		[null, action('backupListTable'), volumeT('backupListTable.restore')],
	];
	const backupProps = (backups: VolumeBackup[]) => ({
		...volumeProps, backups, deletingId: null, onRestore: vi.fn(),
		view: viewOf<VolumeBackup>(backupColumns, ['name', 'status', 'size', 'created']),
	});

	it('volume backups', () => {
		render(VolumeBackupListTable, backupProps([volumeItem as unknown as VolumeBackup]));
		expectAligned(backupColumns);
	});

	it('volume backups placeholder', () => {
		render(VolumeBackupListTable, backupProps([]));
		expectPlaceholderSpansTable();
	});

	const snapshotColumns: Expected[] = [
		['name', volumeT('snapshotsTable.name'), 'item-name'],
		['status', volumeT('snapshotsTable.status'), '사용 가능'],
		['size', volumeT('snapshotsTable.size'), '12'],
		[null, volumeT('backupGroups.origin'), ''],
		[null, volumeT('snapshotGroups.methodLabel'), volumeT('snapshotGroups.method')],
		[null, volumeT('backupGroups.creator'), ''],
		['created', volumeT('snapshotsTable.createdAt'), '2026'],
		[null, action('snapshotsTable'), volumeT('snapshotsTable.delete')],
	];
	const snapshotProps = (snapshots: VolumeSnapshot[]) => ({
		...volumeProps, snapshots, deleting: null,
		view: viewOf<VolumeSnapshot>(snapshotColumns, ['name', 'status', 'size', 'created']),
	});

	it('volume snapshots', () => {
		render(VolumeSnapshotsTable, snapshotProps([volumeItem as unknown as VolumeSnapshot]));
		expectAligned(snapshotColumns);
	});

	it('volume snapshots placeholder', () => {
		render(VolumeSnapshotsTable, snapshotProps([]));
		expectPlaceholderSpansTable();
	});
});
