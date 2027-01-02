import type { GuestToolsStatus } from './compute';
export type GpuReservationMode = 'on_demand' | 'resident';

export interface ReservationInstance {
	name: string | null;
	image_id: string;
	flavor_id: string;
	network_id: string | null;
	key_name: string | null;
	github_username: string | null;
	availability_zone?: string | null;
	security_groups?: string[];
	boot_volume_size_gb?: number | null;
}

export interface ReservationAccess {
	/** Null on a resident booking until access is granted; the server may already have an account of the wanted name. */
	user: string | null;
	host: string;
	internal_ip?: string | null;
	command: string | null;
}

export interface GpuSshKey {
	key_id: string;
	key_type: string;
	fingerprint: string;
	comment: string | null;
	created_at: string;
}

export interface GpuSshKeyRegistry {
	keys: GpuSshKey[];
	limit: number;
}

/** A GitHub account whose public keys were verified before. */
export interface GpuGithubAccount {
	id: number;
	login: string;
	verified_at: string;
}

/** The public keys of a GitHub account: what a person needs to recognise them, never more. */
export interface GpuGithubKeys {
	id: number;
	login: string;
	keys: Pick<GpuSshKey, 'key_type' | 'fingerprint' | 'comment'>[];
	/** Key types that Afterglow does not support. */
	skipped: string[];
	/** Whether the account is in the list of verified accounts now. */
	saved: boolean;
}

/** How the owner of a resident booking logs in. */
export interface ReservationSshAccess {
	method: 'key' | 'github';
	github_login?: string;
	keys: (Pick<GpuSshKey, 'key_type' | 'fingerprint'> & {
		/** Only on a key that was added after the booking was made. */
		added?: { source: 'pasted' | 'saved' | 'github'; github_login?: string; added_at: string };
	})[];
	/** Set once a key was added. `scheduled`: installed when access opens; `pending`: not confirmed by the server yet. */
	update?: { state: 'scheduled' | 'pending' | 'applied'; error_code: string | null };
	skipped?: string[];
	/** When the keys were read; `fallback`: GitHub could not be reached at the start. */
	source?: 'booking' | 'start' | 'fallback';
}

export interface ReservedCompute { vcpus: number; ram_mb: number }
export interface GpuDeviceLimit {
	state: 'enforced' | 'not_enforced' | 'unknown';
	reason: string | null;
	ways: string[];
	observed_at: string | null;
}

export interface BookingResourceLimit extends GpuDeviceLimit {
	/** 100 is one CPU. Null: not limited. */
	cpu_percent: number | null;
	memory_mib: number | null;
	tasks: number | null;
}

/** Shares of the whole server that its bookings divide by their GPUs; 0 does not limit that resource. */
export interface ResidentResourceLimits {
	enabled: boolean;
	cpu_percent: number;
	memory_percent: number;
	tasks_per_gpu: number;
}

export interface SessionEndProcess { pid: number; name: string }
export interface SessionEndReport {
	clean: boolean;
	found: SessionEndProcess[];
	cleared: SessionEndProcess[];
	remaining: SessionEndProcess[];
	remaining_count: number;
	issues: ('account_cleanup_incomplete' | 'booked_gpu_busy' | 'booking_uid_active' | 'container_scan_incomplete'
		| 'gpu_scan_incomplete' | 'process_scan_incomplete' | 'rootful_container_unattributed'
		| 'rootless_cleanup_incomplete' | 'system_unit_active' | 'system_unit_scan_incomplete')[];
	rootless?: 'stopped';
	observed_at: string;
}

export interface BookingLoginWindow {
	requested_start: string;
	starts_at: string | null;
	ends_at: string | null;
	/** `post`: the booking is over and its GPUs are gone, but SSH still works until `ends_at`. */
	phase: 'closed' | 'pre' | 'compute' | 'post';
	pre_limit: Pick<GpuDeviceLimit, 'state' | 'reason' | 'ways'> | null;
	post_available: boolean;
}

export interface GpuReservation {
	reservation_id: string;
	mode: GpuReservationMode;
	resident_id: string | null;
	gpu_profile: string;
	/** 0: a high-performance system without a GPU, and `gpu_profile` is its size. */
	gpu_count: number;
	/** What the booking holds of CPU and memory. Missing for bookings of earlier releases. */
	compute?: ReservedCompute | null;
	/** Null or omitted means every GPU on the resident. */
	gpu_indices?: number[] | null;
	starts_at: string;
	ends_at: string;
	note: string | null;
	/** Resident reservations only: the Linux account name of whoever booked it. Never a key, IP or command. */
	booked_by?: string | null;
	status: string;
	revision: string | null;
	instance_id: string | null;
	instance_request: Partial<ReservationInstance> | null;
	last_error_code: string | null;
	running_after_end: boolean;
	can_manage: boolean;
	access: ReservationAccess | null;
	login_window?: BookingLoginWindow | null;
	ssh_access?: ReservationSshAccess | null;
	gpu_device_limit?: GpuDeviceLimit | null;
	resource_limit?: BookingResourceLimit | null;
	session_end_status?: 'checking' | 'login_open' | 'ended' | null;
	session_end_report?: SessionEndReport | null;
	/** The caller's own active booking, once it was extended. */
	extension?: ReservationExtension | null;
}

export interface ReservationExtension {
	/** `pending`: the new end is stored, but new logins may still work only until `access_until`. */
	state: 'pending' | 'applied';
	access_until: string;
	error_code: string | null;
}

/** `GET /gpu-reservations/{id}/extension` */
export interface ReservationExtensionOptions {
	reservation_id: string;
	starts_at: string;
	ends_at: string;
	latest_ends_at: string;
	/** What sets the latest end. Never who has the next booking. */
	limit: 'max_length' | 'next_booking' | 'own_booking' | 'domain_capacity' | 'project_capacity' | null;
	max_hours: number;
	extendable: boolean;
	blocked_code: string | null;
	extension: ReservationExtension | null;
}

export type ResidentManagement = 'managed' | 'linked' | 'external';

/** What Afterglow can do with an instance; decided by the server. */
export type ResidentCapability = 'gpu_selection' | 'packages' | 'reboot' | 'resize' | 'disk_protection' | 'delete_disk' | 'delete_instance' | 'volumes' | 'shared_volumes' | 'vpn' | 'power';

/** A GPU that a server outside of OpenStack reported about itself. */
export interface ResidentGpu { model: string; count: number }

export interface ExternalServerKey { address: string; ssh_port: number; key_type: string; fingerprint: string }

export interface ResidentHardware {
	architecture?: 'amd64' | 'arm64' | null;
	cpu_model?: string | null;
	memory_kind?: 'unified' | 'dedicated' | null;
	system_memory_bytes?: number | null;
	dedicated_vram_bytes?: number | null;
}

export interface ExternalServerFacts extends ResidentHardware {
	os: string;
	gpus: ResidentGpu[];
	gpu_count: number;
	/** Why the server cannot be managed; empty when it can. */
	problems: string[];
	warnings: ('no_gpu' | 'no_driver' | 'packages')[];
}

export type ServerSetupStage = 'setup' | 'host_key' | 'check' | 'register' | 'packages';

/** One command for one server that joins, and how far that server is. */
export interface ServerSetup {
	id: string;
	kind: 'external' | 'linked';
	/** `failed`: the same command may run again. */
	state: 'waiting' | 'checking' | 'failed' | 'done' | 'cancelled' | 'expired';
	/** Seconds since 1970. */
	expires_at: number;
	account: string;
	/** Only that a server downloaded the script, not that it worked. */
	fetched: boolean;
	stages: { name: ServerSetupStage; status: 'pending' | 'running' | 'done' | 'failed' | 'skipped'; error_code: string | null }[];
	error_code: string | null;
	ports: number[];
	/** What the server said about itself. */
	host_keys: { key_type: string; fingerprint: string }[];
	/** The one of them that Afterglow then saw at the address. */
	host_key_fingerprint: string | null;
	facts: ExternalServerFacts | null;
	packages: { pending: number; security: number } | null;
	resident_id: string | null;
}

export type DisconnectStep = 'clean' | 'finish' | 'cloud';

export interface ResidentDisconnect { step: DisconnectStep; requested_at: string; delete_homes: boolean; abandoned: boolean }

export interface ResidentPower {
	mode: GpuReservationMode;
	state: 'off' | 'stopping' | 'starting' | 'on';
	failed: boolean;
	kept_on: string | null;
}

export interface ExternalMonitoring {
	state: 'not_installed' | 'queued' | 'installed' | 'blocked';
	reason: string | null;
}

export interface ResidentInstance extends ResidentHardware {
	cpu?: { model: string | null; cores: number | null } | null;
	guest_tools?: GuestToolsStatus | null;
	gpu_device_limit_enabled?: boolean;
	resident_id: string;
	name: string;
	gpu_profile: string;
	gpu_count: number;
	status: string;
	ready: boolean;
	power?: ResidentPower;
	capabilities?: Partial<Record<ResidentCapability, boolean>>;
	/** The size of an instance without a GPU in OpenStack. */
	compute?: ReservedCompute | null;
	gpus?: ResidentGpu[] | null;
	hardware?: { vcpus: number | null; ram_mb: number | null; gpu_vram_mib: (number | null)[] | null } | null;
	/** Managers only: a server outside of OpenStack. */
	external?: { address: string; ssh_port: number; os: string | null; host_key_fingerprint: string | null; reboot_allowed?: boolean; monitoring?: ExternalMonitoring };
	project_id?: string;
	instance_id?: string | null;
	management?: ResidentManagement;
	ssh_user?: string;
	instance_name?: string | null;
	/** The address people connect to: public, or private when ``private_only``. */
	floating_ip?: string | null;
	private_only?: boolean;
	flavor_id?: string | null;
	image_id?: string | null;
	network_id?: string | null;
	boot_volume_size_gb?: number | null;
	last_error_code?: string | null;
	/** Managers only: the removal that was requested. */
	removal?: { delete_boot_disk: boolean; deletes_instance?: boolean; boot_volume_id: string | null; requested_at: string } | null;
	/** Managers only: the management is ending and the server stays. */
	disconnect?: ResidentDisconnect | null;
}

export interface GpuReservationSettings {
	domain_id: string;
	mode: GpuReservationMode;
	can_manage: boolean;
	on_demand_lead_minutes?: number;
	management_account?: string | null;
	management_public_key?: string | null;
	external_servers_enabled?: boolean;
	external_setup_command?: string | null;
	/** False without a public HTTPS address: there is no short command then. */
	server_setup_available?: boolean;
	resident_instances: ResidentInstance[];
}

export interface MetricPoint {
	ts: number;
	value: number;
}

export type TimelineMetricKey = 'gpu_util' | 'gpu_mem' | 'cpu' | 'memory';

export interface TimelineMetric {
	series: MetricPoint[];
	unit: string;
	status: string;
}

export type TimelineMetrics = Partial<Record<TimelineMetricKey, TimelineMetric>>;

export interface ResidentLaneMetrics extends ResidentHardware {
	resident_id: string;
	name: string;
	gpu_profile: string;
	gpu_count: number;
	status: string;
	compute?: ReservedCompute | null;
	gpus?: ResidentGpu[] | null;
	metrics: TimelineMetrics;
	gpu_metrics?: Record<number, TimelineMetrics>;
}

export interface ResidentMetricsResponse {
	from: string;
	to: string;
	step_s: number;
	lanes: ResidentLaneMetrics[];
}

export type CollectedMetricKey =
	| 'gpu_util' | 'gpu_mem' | 'gpu_mem_used' | 'gpu_mem_total' | 'gpu_power' | 'gpu_power_limit' | 'gpu_temp' | 'gpu_mem_temp'
	| 'gpu_clock' | 'gpu_mem_clock' | 'gpu_fan' | 'gpu_throttle'
	| 'cpu' | 'memory' | 'disk_usage' | 'disk_read' | 'disk_write' | 'network_rx' | 'network_tx' | 'load' | 'cpu_temp' | 'cpu_power';
/** The parts of a shared memory pool, derived in the browser from `memory_split`. */
export type SharedMemoryPart = 'shared_gpu' | 'shared_system' | 'shared_free';
export type HistoryMetricKey = CollectedMetricKey | SharedMemoryPart;

/** `not_provided`: the machine or its exporter has no such value. `not_collected`: there was no measurement. */
export type HistoryStatus = 'available' | 'not_provided' | 'not_collected' | 'unavailable';

/** Averages on the time grid of the answer; null where nothing was measured, and empty when there is nothing at all. */
export interface HistorySeries { unit: string; status: HistoryStatus; values: (number | null)[] }

export interface HistoryLane {
	resident_id: string;
	gpu_count: number;
	/** Only a server outside of OpenStack says which model each GPU is. */
	gpu_models: Record<number, string>;
	metrics: Partial<Record<HistoryMetricKey, HistorySeries>>;
	gpu_metrics: Record<number, Partial<Record<HistoryMetricKey, HistorySeries>>>;
	/** Only for one memory pool of CPU and GPU: bytes of GPU processes, of everything else that is used, and of the pool. */
	memory_split?: Record<'gpu' | 'system' | 'total', HistorySeries>;
}

/** `GET /gpu-reservations/resident-metrics/history` */
export interface HistoryResponse {
	/** Epoch seconds of the first value. */
	start: number;
	step_s: number;
	count: number;
	lanes: HistoryLane[];
}

export type ResidentPhase = 'queued' | 'creating' | 'booting' | 'address' | 'ssh' | 'ready' | 'removing' | 'disconnecting' | 'resizing' | 'off' | 'stopping';

export interface ResidentBookingSummary {
	reservation_id: string;
	/** Linux account name, like `booked_by`. */
	user: string | null;
	status: string;
	gpu_indices: number[] | null;
	starts_at: string;
	ends_at: string;
}

/** What the server has observed about one resident instance. Managers only. */
export interface ResidentStatus extends ResidentInstance {
	phase: ResidentPhase;
	created_at: string;
	changed_at: string;
	/** `stopped`: the worker leaves instances in `error` alone, so its last check is history. */
	check: { checked_at: string | null; state: 'current' | 'stale' | 'unknown' | 'stopped' };
	ssh: 'ok' | 'failed' | 'waiting' | 'unknown';
	fixed_ip: string | null;
	access_mode: 'public' | 'private';
	bookings: { current: ResidentBookingSummary[]; next: ResidentBookingSummary | null; count: number };
	resize: { step: string; result: string | null; error_code: string | null } | null;
	volumes: { total: number; working: number; failed: number };
	vpn: { enabled: boolean; gateway: string | null; last_error_code: string | null };
}

export interface ResidentStatusResponse {
	observed_at: string;
	residents: ResidentStatus[];
}

export type SshReach = 'open' | 'limited' | 'closed' | 'unknown';

export interface ResidentPreflight {
	limit_reached: boolean;
	limit: number;
	/** Null when the groups could not be read: say so instead of claiming that SSH gets through. */
	security_groups: { id: string; name: string; ssh: SshReach }[] | null;
	default_always_attached: boolean;
	instance_ssh: SshReach | null;
}

/** `GET /gpu-reservations/{id}`: one booking of the caller. */
export interface OwnGpuReservation extends GpuReservation {
	vpn_required: boolean;
}

export interface BookingQuotaUsage {
	used: number;
	limit: number;
	next_release_at: string | null;
	next_available_at: string | null;
}

export type ResidentSettings = Pick<ResidentInstance,
	'resident_id' | 'name' | 'management' | 'status' | 'capabilities' | 'power' | 'gpu_device_limit_enabled' | 'guest_tools'
> & {
	reboot_allowed: boolean | null;
	resource_limits?: ResidentResourceLimits;
	resource_limit_status?: { active: number; enforced: number; unknown: number; reasons: string[] };
};

export interface BookingQuotaSettings {
	default_limit: number | null;
	system_default: number;
	users: { user_id: string; name: string; used: number; override: number | null; limit: number }[];
}
