export interface GuestToolsStatus {
  state: 'pending' | 'ready' | 'preserved' | 'unsupported' | 'interrupted' | 'packages'
    | 'download' | 'checksum' | 'install' | 'unreachable' | 'unreported' | 'unknown';
  retry_at: number | null;
  docker?: {
    state: 'pending' | 'unreachable' | 'docker_ready' | 'docker_preserved' | 'docker_unsupported'
      | 'docker_interrupted' | 'docker_repo' | 'docker_packages' | 'docker_config' | 'docker_gpu'
      | 'docker_gpu_driver' | 'docker_toolkit_repo' | 'docker_toolkit_packages' | 'docker_gpu_configured';
    retry_at: number | null;
    stages?: Record<'engine' | 'toolkit' | 'gpu',
      NonNullable<GuestToolsStatus['docker']>['state'] | 'docker_installed' | 'skipped'>;
  };
}

export interface IpAddress {
  addr: string;
  type: string;
  network_name: string;
}

export interface Instance {
  id: string;
  name: string;
  status: string;
  task_state?: string | null;
  image_name: string | null;
  os_type?: string | null;
  flavor_name: string | null;
  flavor_display_name?: string | null;
  ip_addresses: IpAddress[];
  created_at: string | null;
  last_boot_at?: string | null;
  guest_tools?: GuestToolsStatus | null;
  usage_expires_at?: string | null;
  usage_never_expires?: boolean;
  union_libraries: string[];
  union_strategy: string | null;
  union_upper_volume_id?: string | null;
  union_share_ids?: string[];
  metadata?: Record<string, string>;
  fault?: { code?: number; message?: string; details?: string; created?: string } | null;
  image_id?: string | null;
  flavor_id?: string | null;
  key_name?: string | null;
  ssh_access_mode?: 'github' | null;
  github_login?: string | null;
  user_id?: string | null;
  project_id?: string | null;
  host?: string | null;  // 현재 하이퍼바이저 호스트 (관리자 스코프에서만 채워짐)
  /** Full Waygate gateway marker; such VMs are controllable only through Waygate. Missing → false. */
  waygate_managed?: boolean;
}

export interface InstanceStatus {
  id: string;
  project_id: string | null;
  status: string;
  task_state: string | null;
}

export interface DashboardSummary {
  instances: { total: number; active: number; shutoff: number; error: number };
  gpu_used: number;
}

export type DashboardRecentInstance = Pick<
  Instance,
  'id' | 'name' | 'status' | 'flavor_name' | 'flavor_display_name' | 'ip_addresses' | 'created_at'
>;

export interface DashboardOverviewSummary {
  instances: DashboardSummary['instances'];
  recent_instances: DashboardRecentInstance[];
}

export interface GithubSshProfile {
  id: number;
  login: string;
  name: string | null;
  public_email: string | null;
  html_url: string;
  has_public_keys: boolean;
  verified_at: string;
}

export interface GithubSshHistoryEntry {
  id: number;
  login: string;
  verified_at: string;
}

export interface ImageInfo {
  id: string;
  name: string;
  status: string;
  visibility?: string;
  verification_status?: 'verified' | 'unverified' | 'unavailable' | null;
  verified_at?: string | null;
  repository?: string;
  tag?: string;
  size?: number;
  min_disk?: number;
  min_ram?: number;
  disk_format?: string;
  container_format?: string;
  created_at?: string | null;
  updated_at?: string | null;
  owner?: string;
  os_hash_algo?: string | null;
  os_hash_value?: string | null;
  protected?: boolean;
  tags?: string[];
  os_distro?: string | null;
  os_version?: string | null;
  os_type?: string | null;
  /** Explicit Glance metadata; absent/unknown values do not establish driver suitability. */
  gpu_vendor?: string | null;
  gpu_driver?: string | null;
  windows_initial_password_method?: string | null;
  os_admin_user?: string | null;
  properties?: Record<string, unknown> | null;
}
