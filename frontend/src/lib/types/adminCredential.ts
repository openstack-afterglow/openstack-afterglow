export interface CredentialRole { id: string; name: string; retired?: boolean; assignable?: boolean; implies?: string[] }
/** `deleted` is proven gone; `unknown` could not be checked and must not be called deleted. */
export type CredentialOwnerState = 'ok' | 'deleted' | 'unknown';
export interface CredentialOwner {
  user_id: string; user_name?: string; user_domain_id: string | null; user_domain_name?: string; user_state?: CredentialOwnerState | null;
  project_id: string | null; project_name?: string; project_domain_id: string | null; project_domain_name?: string; project_state?: CredentialOwnerState | null;
}
export interface ApplicationCredential extends CredentialOwner {
  id: string; domain_id: string | null; name: string; description: string;
  expires_at: string | null; unrestricted: boolean; roles: CredentialRole[];
}
export interface ApplicationCredentialIssued extends ApplicationCredential { secret: string }
/** `key_name` is set for an S3 access key that its owner issued on the web. */
export interface UserCredential extends CredentialOwner { id: string; domain_id: string | null; type: string; key_name?: string }
export interface UserCredentialDetail extends UserCredential { blob?: string }
export interface CredentialCreationContext {
  domain_id: string; domain_name?: string; user_id: string; user_name?: string;
  project_id: string; project_name?: string; project_domain_id: string; project_domain_name?: string;
  roles: CredentialRole[];
}
/** A part of the inventory that could not be read. The list is incomplete while any exists. */
export interface CredentialFailure { kind: string; id: string; name: string; reason: 'unavailable' | 'truncated' | 'inconsistent' }
export interface CredentialPage<Row> { items: Row[]; managed: Record<string, number>; failures: CredentialFailure[]; scanned?: number; total?: number; next: string | null }
export interface CredentialNamedOwner { id: string; name: string; domain_id: string; domain_name: string }
export interface CredentialOwners { users: CredentialNamedOwner[]; projects: CredentialNamedOwner[]; failures: CredentialFailure[] }
export interface CredentialAuthority { sessionId?: string; token?: string; userId?: string; projectId?: string; admin: boolean; ready: boolean }
export interface ApplicationCredentialInput { name: string; description: string; role_ids: string[]; expires_at?: string }
export interface UserCredentialInput { user_id: string; project_id: string | null; type: string; blob: string }
