import { intlLocale } from '$lib/i18n/runtime.svelte';

export type SensorUnit = '°C' | '%';
export const sensorValue = (value: number, unit: SensorUnit) => `${value.toLocaleString(intlLocale(), { maximumFractionDigits: 0 })}${unit}`;
