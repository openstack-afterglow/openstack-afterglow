// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { DEFAULT_BETA_FEATURES } from '$lib/stores/betaFeatures';
import { adminNavSections, allNavItems, isNavSectionActive } from './nav';
import { initLocale } from '$lib/i18n/runtime.svelte';
import { derivePageTitle, isProjectAgnosticPath } from './routes';

beforeEach(() => initLocale('ko'));
afterEach(() => initLocale('ko'));

describe('allNavItems service inheritance', () => {
	it('preserves section service gates for flattened user routes', () => {
		const items = allNavItems(false, DEFAULT_BETA_FEATURES);
		const byHref = new Map(items.map(item => [item.href, item]));

		expect(byHref.get('/dashboard/file-storage')?.service).toBe('manila');
		expect(byHref.get('/dashboard/database/instances')?.service).toBe('trove');
		expect(byHref.get('/dashboard/object-storage/buckets')?.service).toBe('swift');
		expect(byHref.get('/dashboard/compute/instances')?.service).toBeNull();
	});

	it('exposes Decision Studio with the same chat service gate and localized label', () => {
		expect(allNavItems(false, DEFAULT_BETA_FEATURES).find(item => item.href === '/dashboard/chat/decisions'))
			.toMatchObject({ service: 'chat', label: '의사결정 Studio' });
		initLocale('en');
		expect(allNavItems(false, DEFAULT_BETA_FEATURES).find(item => item.href === '/dashboard/chat/decisions'))
			.toMatchObject({ service: 'chat', label: 'Decision Studio' });
	});

	it('includes volume and database backups while keeping snapshots gated by default', () => {
		const hrefs = allNavItems(false, DEFAULT_BETA_FEATURES).map(item => item.href);

		expect(hrefs).toContain('/dashboard/volumes/backups');
		expect(hrefs).toContain('/dashboard/database/backups');
		expect(hrefs).not.toContain('/dashboard/volumes/snapshots');
	});

	it('keeps explicit item service gates for admin routes', () => {
		const items = allNavItems(true, DEFAULT_BETA_FEATURES);
		const fileStorage = items.find(item => item.href === '/admin/file-storage');

		expect(fileStorage?.service).toBe('manila');
	});



	it('keeps service gates on both primary and secondary service links', () => {
		const byHref = new Map(allNavItems(true, DEFAULT_BETA_FEATURES).map((item) => [item.href, item]));
		for (const href of ['/admin/drover', '/admin/drover/templates']) {
			expect(byHref.get(href)?.service).toBe('k3s');
		}
		for (const href of ['/admin/chat', '/admin/chat/models', '/admin/chat/tools', '/admin/chat/stats', '/admin/chat/users', '/admin/chat/domains']) {
			expect(byHref.get(href)?.service).toBe('chat');
		}
		expect(byHref.get('/admin/libraries')?.service).toBeNull();
		expect(byHref.get('/admin/waygate')?.service).toBe('waygate');
	});

  it.each([
    ['/admin/drover', '/admin/drover'],
    ['/admin/usage-requests', '/admin/instances'],
    ['/admin/drover/templates', '/admin/drover'],
    ['/admin/system-info', '/admin/services'],
    ['/admin/drover/cluster-1', '/admin/drover'],
    ['/admin/chat/stats/daily', '/admin/chat'],
    ['/admin/libraries/123', '/admin/libraries'],
    ['/admin/waygate', '/admin/topology'],
    ['/admin/application-credentials', '/admin/users'],
    ['/admin/user-credentials', '/admin/users'],
  ])('activates only the owning section for %s', (path, owner) => {
    expect(adminNavSections.filter(section => isNavSectionActive(section, path)).map(section => section.prefix)).toEqual([owner]);
  });

  it.each(['/admin/droverish', '/admin/chatty', '/admin/libraries-old', '/admin/waygate-extra'])('does not activate a section for a lookalike route %s', path => {
    expect(adminNavSections.some(section => isNavSectionActive(section, path))).toBe(false);
  });

  it('exposes both credential destinations only in administrator Identity navigation', () => {
    const adminItems = allNavItems(true, DEFAULT_BETA_FEATURES);
    const userItems = allNavItems(false, DEFAULT_BETA_FEATURES);
    for (const href of ['/admin/application-credentials', '/admin/user-credentials']) {
      expect(adminItems.find(item => item.href === href)).toMatchObject({ sectionKey: 'sections.identity', service: null });
      expect(userItems.some(item => item.href === href)).toBe(false);
    }
  });

  it('exposes usage period approvals next to instances only in administrator navigation', () => {
    const items = allNavItems(true, DEFAULT_BETA_FEATURES);
    const index = items.findIndex(item => item.href === '/admin/instances');
    expect(items[index + 1]).toMatchObject({ href: '/admin/usage-requests', sectionKey: 'sections.compute', label: '사용 기간 승인' });
    expect(derivePageTitle('/admin/usage-requests')).toBe('사용 기간 승인');
    expect(allNavItems(false, DEFAULT_BETA_FEATURES).some(item => item.href === '/admin/usage-requests')).toBe(false);
  });

  it('exposes system information only in the administrator System category', () => {
    expect(allNavItems(true, DEFAULT_BETA_FEATURES).find(item => item.href === '/admin/system-info')).toMatchObject({
      labelKey: 'items.systemInfo', sectionKey: 'sections.system', service: null,
    });
    expect(allNavItems(false, DEFAULT_BETA_FEATURES).some(item => item.href === '/admin/system-info')).toBe(false);
  });

  it('separates manager-only user navigation from fresh project-management navigation', () => {
    expect(allNavItems(false, DEFAULT_BETA_FEATURES).some(item => item.href.startsWith('/dashboard/iam'))).toBe(false);
    const manager = allNavItems(false, DEFAULT_BETA_FEATURES, { domainManager: true, projectManagement: true });
    expect(manager.find(item => item.href === '/dashboard/iam/users')).toMatchObject({ labelKey: 'items.iamUsers', capability: 'domainManager' });
    expect(manager.find(item => item.href === '/dashboard/iam/projects')).toMatchObject({ labelKey: 'items.iamProjects', capability: 'projectManagement' });
    expect(manager.find(item => item.href === '/dashboard/iam/groups')).toMatchObject({ labelKey: 'items.iamGroups', capability: 'domainManager', sectionKey: 'sections.domainIam' });
    expect(manager.findIndex(item => item.href === '/dashboard/iam/groups')).toBe(manager.findIndex(item => item.href === '/dashboard/iam/projects') + 1);
    const inventory = '/dashboard/iam/api-keys';
    expect(manager[manager.findIndex(item => item.href === '/dashboard/iam/groups') + 1]).toMatchObject({
      href: inventory, labelKey: 'items.iamApiKeys', capability: 'domainManager', sectionKey: 'sections.domainIam',
    });
    expect(manager.find(item => item.href === '/dashboard/iam/quotas')).toMatchObject({ labelKey: 'items.iamQuotas', capability: 'domainManager', sectionKey: 'sections.domainIam' });
    const creator = allNavItems(false, DEFAULT_BETA_FEATURES, { domainManager: false, projectManagement: true });
    expect(creator.some(item => item.href === '/dashboard/iam/quotas')).toBe(false);
    expect(creator.some(item => item.href === '/dashboard/iam/users')).toBe(false);
    expect(creator.some(item => item.href === '/dashboard/iam/groups')).toBe(false);
    expect(creator.some(item => item.href === inventory)).toBe(false);
    expect(creator.some(item => item.href === '/dashboard/iam/projects')).toBe(true);
    expect(creator.some(item => item.href.startsWith('/admin'))).toBe(false);
    expect(allNavItems(true, DEFAULT_BETA_FEATURES).find(item => item.href === '/admin/domains')).toMatchObject({ sectionKey: 'sections.identity' });
    expect(allNavItems(true, DEFAULT_BETA_FEATURES, { domainManager: true, projectManagement: true }).some(item => item.href === inventory)).toBe(false);
  });


	it('keeps domain selection in the resource dialog rather than the navigation catalog', () => {
		const items = allNavItems(false, DEFAULT_BETA_FEATURES);
		expect(items.some(item => item.href === '/select-domain')).toBe(false);
		expect(items.some(item => item.href === '/dashboard/iam')).toBe(false);
		expect(items.some(item => item.href.startsWith('/admin'))).toBe(false);
	});
});

describe('project-independent authenticated routes', () => {
	it.each(['/select-domain', '/select-project', '/dashboard/iam', '/dashboard/iam/users', '/dashboard/iam/projects', '/dashboard/iam/groups', '/dashboard/account', '/dashboard/account/mcp', '/dashboard/account/keypairs', '/dashboard/account/api-access', '/dashboard/account/sessions', '/dashboard/account/beta', '/dashboard/account/activity'])('does not require a selected project for %s', (path) => {
		expect(isProjectAgnosticPath(path, false, false)).toBe(true);
	});
	it.each(['/admin', '/admin/domains'])('keeps the project exemption on %s system-admin-only', (path) => {
		expect(isProjectAgnosticPath(path, false, false)).toBe(false);
		expect(isProjectAgnosticPath(path, true, false)).toBe(true);
	});
	it.each(['/select-domain-other', '/dashboard/iam-other', '/dashboard/account-other', '/dashboard/compute/instances'])('does not exempt lookalike or project-bound route %s', (path) => {
		expect(isProjectAgnosticPath(path, false, false)).toBe(false);
	});
	it('permits projectless usage review only with verified current-domain manager authority', () => {
		expect(isProjectAgnosticPath('/dashboard/usage', false, true)).toBe(true);
		expect(isProjectAgnosticPath('/dashboard/usage', false, false)).toBe(false);
		expect(isProjectAgnosticPath('/dashboard/usage', true, false)).toBe(false);
	});
	it.each(['/dashboard/usage-report', '/dashboard/usage/other', '/dashboard/usage-other', '/dashboard/compute/instances', '/admin'])(
		'does not extend a domain-manager exemption to %s', path => {
			expect(isProjectAgnosticPath(path, false, true)).toBe(false);
		},
	);
});
