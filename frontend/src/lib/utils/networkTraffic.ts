import { intlLocale } from '$lib/i18n/runtime.svelte';
import type { TrafficFilters, TrafficNumbers, TrafficPoint, TrafficRange, TrafficService } from '$lib/types/networkTraffic';

export const EMPTY_FILTERS: TrafficFilters = {
	instance_id: '', network_id: '', direction: '', family: '', protocol: '', scope: '', port: '', peer: '', country: '',
};

/** The query of a report. Empty filters are left out, so the same question always has the same text. */
export function trafficQuery(range: TrafficRange, filters: TrafficFilters): string {
	const params = new URLSearchParams({ range });
	for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
	return params.toString();
}

export function formatBytes(value: number): string {
	const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
	const unit = value < 1000 ? 0 : Math.min(units.length - 1, Math.floor(Math.log10(value) / 3));
	const scaled = value / 1000 ** unit;
	return `${new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: unit === 0 || scaled >= 100 ? 0 : 1 }).format(scaled)} ${units[unit]}`;
}

export function formatCount(value: number): string {
	return new Intl.NumberFormat(intlLocale(), value < 10_000 ? { maximumFractionDigits: 0 } : { notation: 'compact', maximumFractionDigits: 1 }).format(value);
}

export const sumBytes = (row: TrafficNumbers): number => row.in_bytes + row.out_bytes;

export function formatShare(part: number, whole: number): string {
	return new Intl.NumberFormat(intlLocale(), { style: 'percent', maximumFractionDigits: 1 }).format(whole > 0 ? part / whole : 0);
}

export function serviceLabel(row: TrafficService): string {
	const protocol = row.protocol === 'other' ? `IP ${row.protocol_number}` : row.protocol.toUpperCase();
	if (row.port === null) return protocol;
	return row.name ? `${row.name.replace(/ \(\d+\)$/, '')} · ${row.port}/${protocol}` : `${row.port}/${protocol}`;
}

export type TrafficSplit = 'direction' | 'family' | 'protocol' | 'scope';
export const SPLIT_KEYS = {
	direction: ['in_bytes', 'out_bytes'],
	family: ['ipv4', 'ipv6'],
	protocol: ['tcp', 'udp', 'icmp', 'other'],
	scope: ['external', 'internal'],
} as const satisfies Record<TrafficSplit, readonly (keyof TrafficPoint)[]>;
export type SplitKey = (typeof SPLIT_KEYS)[TrafficSplit][number];

export function axisTime(at: number, range: TrafficRange): string {
	const options: Intl.DateTimeFormatOptions = range === '7d' ? { month: 'numeric', day: 'numeric' } : { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };
	return new Intl.DateTimeFormat(intlLocale(), options).format(new Date(at * 1000));
}

export function fullTime(at: number): string {
	return new Intl.DateTimeFormat(intlLocale(), { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(at * 1000));
}
