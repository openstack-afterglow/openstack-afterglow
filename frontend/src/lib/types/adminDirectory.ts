import type { AdminDomain } from '$lib/api/domains';
import type { Group } from './adminGroup';
import type { Project } from './project';
import type { SystemAccountIdentity } from './common';

export type RoleScope = 'system' | 'domain' | 'project';
export interface DirectoryRole {
	name: string;
	/** Domains or projects that carry the role. Projects reached by inheritance are not counted. */
	targets: number;
	direct: boolean;
	group: boolean;
	inherited: boolean;
}
export type CreationPath = 'email_signup' | 'invitation' | 'administrator' | 'oidc' | 'federation'
	| 'service_account' | 'keystone' | 'unknown' | 'unchecked';
/** Only `record` is the creation itself. `observed` is a bounded window, `first_activity` an estimate. */
export type CreationSource = 'record' | 'observed' | 'first_activity';
export interface DirectoryUser extends SystemAccountIdentity {
	id: string;
	name: string;
	email: string;
	enabled: boolean;
	domain_id: string;
	default_project_id: string | null;
	roles: Record<RoleScope, DirectoryRole[]>;
	creation_path: CreationPath;
	creation_provider: string | null;
	created_at: string | null;
	created_at_source: CreationSource | null;
	created_after: string | null;
}
export type DirectoryDomain = Pick<AdminDomain, 'id' | 'name' | 'enabled' | 'kind'>;
interface Directory<Item> {
	items: Item[];
	total: number;
	/** False when Keystone cut the listing short, so absence from it proves nothing. */
	complete: boolean;
	domains: DirectoryDomain[];
	domains_complete: boolean;
}
export interface UserDirectory extends Directory<DirectoryUser> {
	roles_unchecked: RoleScope[];
	creation_unchecked: boolean;
}
export type DirectoryProject = Project & { domain_id: string };
export type ProjectDirectory = Directory<DirectoryProject>;
export type GroupDirectory = Directory<Group>;
