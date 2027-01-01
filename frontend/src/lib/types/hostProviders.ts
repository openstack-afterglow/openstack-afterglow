export interface HostProviderRow {
	host_id: string;
	host_name: string;
	/** Null: owned by the platform, like a host that has no row at all. */
	provider_domain_id: string | null;
	updated_by_user_id: string | null;
	updated_at: string | null;
}

export interface HostProviderSnapshot {
	hosts: HostProviderRow[];
	/** External GPU servers, counted for the domain that registered them. */
	external_servers: { domain_id: string; servers: number; gpus: number }[];
	domains: { id: string; name: string; selectable: boolean }[];
	domains_complete: boolean;
}
