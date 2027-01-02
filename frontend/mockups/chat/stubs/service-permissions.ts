/** 목업 전용: 모든 Lumen 권한을 허용한다(실제 권한 조회 API 없이 화면만 그린다). */
import { readable } from 'svelte/store';

export interface ProjectPermissions {
	is_owner: boolean;
	is_manager: boolean;
	can_write: boolean;
	service_permissions: Record<string, string[]>;
	service_permission_errors?: Record<string, string>;
}
export interface PermissionState {
	permissions: ProjectPermissions | null;
	loading: boolean;
	error: string;
}
const ready: PermissionState = {
	permissions: { is_owner: true, is_manager: true, can_write: true, service_permissions: {} },
	loading: false,
	error: ''
};
export const observedProjectPermissions = readable(ready);
export const projectPermissions = readable(ready);
export async function refreshProjectPermissions(): Promise<void> {}
export const serviceCapabilities = readable((_leaf: string) => true);
export const serviceDenials = readable((_leaf: string) => false);
export const isProjectOwner = readable(true);
export const canManageProject = readable(true);
