/** Nova resizes running (with a guest restart) and stopped instances. */
export const RESIZABLE_STATUSES: ReadonlySet<string> = new Set(['ACTIVE', 'SHUTOFF']);

/** 인스턴스 전이 중 상태 집합 (Nova 상태값 기준, 대소문자 무관 비교) */
const TRANSITIONAL_STATUSES = new Set([
	'BUILD',
	'REBOOT',
	'HARD_REBOOT',
	'RESIZE',
	'REVERT_RESIZE',
	'MIGRATING',
	'SHELVING',
	'UNSHELVING',
	'REBUILD',
	'PASSWORD',
	'DELETING',
	'STOPPING',
	'POWERING-ON',
	'POWERING-OFF',
]);

/** Nova can report an active task before the public VM status changes. */
export function isTransitional(status: string | null | undefined, taskState?: string | null): boolean {
	const normalizedStatus = status?.toUpperCase();
	if (normalizedStatus === 'ERROR' || normalizedStatus === 'DELETED') return false;
	return !!taskState?.trim() || (normalizedStatus !== undefined && TRANSITIONAL_STATUSES.has(normalizedStatus));
}
