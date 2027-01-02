export interface PublicSiteConfig {
	site_name: string;
	site_description: string;
	logo_path: string;
	logo_dark_path: string;
	logo_light_path: string;
	favicon_path: string;
	refresh_interval_ms: number;
	mcp_url?: string;
	experience_enabled?: boolean;
	lumen_installer_configured?: boolean;
	lumen_external_url?: string;
	services: {
		magnum: boolean;
		manila: boolean;
		k3s: boolean;
		trove: boolean;
		swift: boolean;
		barbican: boolean;
		waygate: boolean;
		chat: boolean;
		mcp: boolean;
		/** `[network_traffic].enabled`. Absent or false hides every entry point of the instance traffic pages. */
		network_traffic?: boolean;
	};
	runtime: {
		api_base: string;
		s3_base: string;
		grafana_base: string;
		/** Where Grafana sends a browser without a session. Its redirects pass through the frame too. */
		grafana_sign_in_base?: string;
		librechat_base: string;
	};
}
