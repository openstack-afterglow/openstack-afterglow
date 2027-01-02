import { ApiError } from '$lib/api/client';
import { projectQuotaFields, type QuotaField, type QuotaSection } from '$lib/api/workspaceIam';
import { t } from '$lib/i18n/ns/workspace-iam';
import { intlLocale } from '$lib/i18n/runtime.svelte';

const fields: ReadonlySet<string> = new Set(Object.values(projectQuotaFields).flat());
const problems = [
	'quota_budget_exceeded', 'quota_budget_unlimited', 'quota_budget_unverifiable', 'quota_unlimited_not_allowed',
	'quota_default_exceeds_ceiling', 'quota_native_operation_unresolved', 'quota_policy_revision_conflict',
	'quota_operation_retry_too_early', 'quota_operation_not_latest', 'quota_operation_not_retryable',
	'quota_native_preflight_unavailable', 'native_request_refused', 'native_outcome_unknown',
	'native_readback_mismatch', 'native_readback_unavailable', 'not_attempted', 'quota_changed_elsewhere'
] as const;

export function quotaFieldLabel(field: string): string {
	return fields.has(field) ? t(`field.${field as QuotaField}`) : field;
}
export function quotaSectionLabel(section: string): string {
	return Object.hasOwn(projectQuotaFields, section) ? t(`service.${section as QuotaSection}`) : section;
}
/** Translate a stable quota code such as `quota_budget_exceeded:backups`; other text returns undefined. */
export function quotaProblem(detail: string): string | undefined {
	const [code, field = ''] = detail.split(':');
	return problems.includes(code as typeof problems[number])
		? t(`problem.${code as typeof problems[number]}`, { field: quotaFieldLabel(field) })
		: undefined;
}
export function quotaFailure(cause: unknown): string {
	return cause instanceof ApiError ? quotaProblem(cause.message) ?? cause.message : t('loadFailed');
}
/** One line per unfinished service, so a partial result names what is left. */
export function serviceFailures(errors: Record<string, string>): string[] {
	return Object.entries(errors).map(([section, error]) => `${quotaSectionLabel(section)}: ${quotaProblem(error) ?? error}`);
}
export function quotaAmount(value: number | null | undefined): string {
	return value == null ? t('unknown') : value === -1 ? t('unlimited') : new Intl.NumberFormat(intlLocale()).format(value);
}
