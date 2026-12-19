import { t } from '$lib/i18n/ns/admin-compute';

/** Localized labels for backend recovery scenario and check keys; unknown keys fall back to backend text. */
export function scenarioLabel(scenario: string): string {
	const labels: Record<string, string> = {
		migration_failed_volume_stuck: t('instances.recovery.scenario.migrationVolume'),
		volume_stuck: t('instances.recovery.scenario.volume'),
		generic_error: t('instances.recovery.scenario.error'),
		live_migration_rolled_back: t('instances.recovery.scenario.liveRollback'),
		manual_review: t('instances.recovery.scenario.manual'),
		scheduling_failed: t('instances.recovery.scenario.schedulingFailed'),
		host_down: t('instances.recovery.scenario.hostDown'),
		gpu_unavailable: t('instances.recovery.scenario.gpuUnavailable'),
		analysis_failed: t('instances.recovery.scenario.analysisFailed'),
	};
	return labels[scenario] ?? scenario;
}

export function checkLabel(key: string, fallback: string): string {
	const labels: Record<string, string> = {
		is_error_state: t('instances.recovery.check.errorState'),
		volume_backed: t('instances.recovery.check.volumeBacked'),
		ports_healthy: t('instances.recovery.check.portsHealthy'),
		migrations_known: t('instances.recovery.check.migrationsKnown'),
		volumes_known: t('instances.recovery.check.volumesKnown'),
		no_task_in_progress: t('instances.recovery.check.noTask'),
		compute_host_assigned: t('instances.recovery.check.hostAssigned'),
		compute_service_up: t('instances.recovery.check.serviceUp'),
		gpu_allocation_retained: t('instances.recovery.check.gpuRetained'),
		live_migration_source: t('instances.recovery.check.liveSource'),
		live_migration_rollback: t('instances.recovery.check.liveRollback'),
		live_migration_ports: t('instances.recovery.check.livePorts'),
		live_migration_volumes: t('instances.recovery.check.liveVolumes'),
		live_migration_placement: t('instances.recovery.check.livePlacement'),
		live_migration_power_state: t('instances.recovery.check.livePower'),
	};
	return labels[key] ?? fallback;
}
