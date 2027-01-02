import { describe, expect, it } from 'vitest';
import { detailTab, detailTabUrl } from '../detailTabs';

const base = 'https://example.test/dashboard/database/instances/sample';
describe('database detail links', () => {
	it.each([
		['', 'overview'], ['?tab=backups', 'backups'], ['?tab=unknown', 'overview'],
		['#database-detail-users-search', 'users'], ['?tab=connection#database-detail-users-search', 'connection'],
	])('resolves %s to %s', (link, tab) => expect(detailTab(new URL(base + link))).toBe(tab));
	it('keeps the instance and unrelated query parameters when switching', () => {
		expect(detailTabUrl(new URL(base + '?tutorial=on#database-detail-users-search'), 'backups').href)
			.toBe(base + '?tutorial=on&tab=backups');
	});
});
