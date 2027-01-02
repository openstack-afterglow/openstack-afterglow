import type { CredentialRole } from './adminCredential';

export interface AccessRule { service: string; method: string; path: string }
/** Addresses that people can reach. Null means that none is known, so no file can be made. */
export interface ApiEndpoints { auth_url: string | null; region: string; s3_url: string | null }
export interface ApiAccessOptions {
	/** Why this sign-in cannot issue anything, or null. */
	blocked: string | null;
	context: { user_id: string; user_name?: string; project_id: string; project_name?: string; roles: CredentialRole[] } | null;
	services: string[];
	endpoints: ApiEndpoints;
	enabled: { applications: boolean; access_keys: boolean };
	confirmation: { recent: boolean; recent_until: number | null; method: 'password' | 'sign_in'; code_required: boolean | null };
	limits: { applications: number; access_keys: number; access_rules: number; default_days: number };
}
export interface OwnApplication {
	id: string; project_id: string; name: string; description: string;
	expires_at: string | null; unrestricted: boolean; roles: CredentialRole[]; access_rules: AccessRule[];
}
export interface OwnAccessKey {
	id: string; project_id: string; access: string; name: string; created_at: string | null;
	/** False for keys that Afterglow or another tool made; they are shown only. */
	deletable: boolean;
}
export interface IssuedApplication extends OwnApplication { secret: string }
export interface IssuedAccessKey extends OwnAccessKey { secret: string }
