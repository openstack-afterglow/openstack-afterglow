/** A fixed time grid: a missing sample is `null`, never skipped. */
export interface SensorPoint { ts: number; value: number | null }

export interface SensorReading {
	chip: string;
	chip_id: string;
	sensor: string;
	label: string | null;
	/** Null: the input reports a constant that is not a temperature. */
	value: number | null;
	cpu_package: boolean;
}

export interface SensorHost {
	address: string;
	name: string | null;
	/** Null: the exporter answers but the host has no CPU package sensor. */
	cpu: { value: number | null; packages: number; series: SensorPoint[] } | null;
	sensors: SensorReading[];
}

export interface GpuReading {
	index: string;
	model: string | null;
	temperature: number | null;
	utilization: number | null;
	temperature_series: SensorPoint[];
	utilization_series: SensorPoint[];
}

export type NoDataReason = 'stopped' | 'no_collector' | 'collector_down' | 'no_samples' | 'unknown';

/** A server that owns passthrough GPUs. Only an exporter inside it can read them. */
export interface GpuGuest {
	id: string;
	name: string;
	/** Nova hypervisor name. */
	host: string;
	status: string;
	gpu_count: number;
	gpus: GpuReading[];
	reason: NoDataReason | null;
}

export interface HostSensorsResponse {
	collected_at: string;
	range_seconds: number;
	step_seconds: number;
	sources: { temperature: boolean; gpu: boolean; instances: boolean };
	hosts: SensorHost[];
	guests: GpuGuest[];
}
