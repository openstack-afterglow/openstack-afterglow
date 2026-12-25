import { t } from '$lib/i18n/ns/admin-compute';
import { intlLocale } from '$lib/i18n/runtime.svelte';

/** Local time of an observation; a missing or invalid timestamp is never replaced by the current time. */
export function observationTime(value: string | null | undefined): string {
	if (!value || !Number.isFinite(Date.parse(value))) return t('hostHealth.unmeasured');
	return new Date(value).toLocaleString(intlLocale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}
