/** Console screens named by the reference; labels are the console's own navigation labels. */
import type { DocsLocale } from '../locales';

const bundles = import.meta.glob<Record<string, string>>('../../i18n/messages/*/nav.json', { eager: true, import: 'default' });

export const SCREEN_LABEL_KEYS: Record<string, string> = {
	'/dashboard': 'sections.dashboard',
	'/dashboard/account': 'items.accountProfile',
	'/dashboard/account/api-access': 'items.accountApiAccess',
	'/dashboard/account/mcp': '',
	'/dashboard/compute/instances': 'items.instances',
	'/dashboard/compute/images': 'items.images',
	'/dashboard/compute/keypairs': 'items.accountSshKeys',
	'/dashboard/compute/gpu-reservations': 'items.gpuReservations',
	'/dashboard/volumes': 'items.volumeList',
	'/dashboard/volumes/snapshots': 'items.volumeSnapshots',
	'/dashboard/volumes/backups': 'items.volumeBackups',
	'/dashboard/network/networks': 'items.networks',
	'/dashboard/network/security-groups': 'items.securityGroups',
	'/dashboard/network/routers': 'items.routers',
	'/dashboard/network/floating-ips': 'items.floatingIps',
	'/dashboard/network/loadbalancers': 'items.loadBalancers',
	'/dashboard/network/waygate': 'items.waygate',
	'/dashboard/database/instances': 'items.dbInstances',
	'/dashboard/file-storage': 'items.fileStorage',
	'/dashboard/object-storage/buckets': 'items.buckets',
	'/dashboard/secrets': 'items.secrets',
	'/dashboard/drover': 'items.drover',
	'/dashboard/iam/projects': 'items.iamProjects',
	'/palimpsest/packages': 'items.projectPackages',
};

export function screenLabel(href: string, locale: DocsLocale): string {
	const key = SCREEN_LABEL_KEYS[href];
	if (!key) return 'MCP';
	return bundles[`../../i18n/messages/${locale}/nav.json`]?.[key] ?? href;
}
