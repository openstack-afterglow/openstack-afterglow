import { api } from './client';
import type { DeclaredLink, DeclaredLinkInput, DeclaredPortVlan, DeclaredPortVlanInput, PhysicalCableOverview, PhysicalPath, SwitchDetail, SwitchIndexRow, PathMeta } from '$lib/types/physicalPath';

const base = '/api/v1/admin/physical-paths';
export type PathSubject = 'instance' | 'network' | 'router';
const plural: Record<PathSubject, string> = { instance: 'instances', network: 'networks', router: 'routers' };

/** Admin-only: tenants are rejected server-side (403) and the UI never issues this read for them. */
export function getPhysicalPath(kind: PathSubject, id: string, token?: string, projectId?: string) {
	return api.get<PhysicalPath>(`${base}/${plural[kind]}/${encodeURIComponent(id)}`, token, projectId);
}
export function listPhysicalSwitches(token?: string, projectId?: string) {
	return api.get<PathMeta & { switches: SwitchIndexRow[] }>(`${base}/switches`, token, projectId);
}
/** LLDP-verified and operator-declared cables for the infrastructure map; no Neutron port reads. */
export function listPhysicalCables(token?: string, projectId?: string, signal?: AbortSignal) {
	return api.get<PhysicalCableOverview>(`${base}/cables`, token, projectId, { signal });
}
export function getPhysicalSwitch(id: string, token?: string, projectId?: string) {
	// Device ids contain ':' — keep them readable; the backend route accepts a path segment.
	return api.get<SwitchDetail>(`${base}/switches/${id.split('/').map(encodeURIComponent).join('/')}`, token, projectId);
}
export function listDeclaredLinks(token?: string, projectId?: string) {
	return api.get<{ items: DeclaredLink[]; error: string | null }>(`${base}/declared-links`, token, projectId);
}
export function createDeclaredLink(body: DeclaredLinkInput, token?: string, projectId?: string) {
	return api.post<DeclaredLink>(`${base}/declared-links`, body, token, projectId);
}
export function deleteDeclaredLink(id: string, token?: string, projectId?: string) {
	return api.delete<void>(`${base}/declared-links/${encodeURIComponent(id)}`, token, projectId);
}
/** Operator-declared VLANs of one switch port: stored and audited, always shown as "declared". */
export function createDeclaredPortVlan(body: DeclaredPortVlanInput, token?: string, projectId?: string) {
	return api.post<DeclaredPortVlan>(`${base}/declared-port-vlans`, body, token, projectId);
}
export function updateDeclaredPortVlan(id: string, body: DeclaredPortVlanInput, token?: string, projectId?: string) {
	return api.put<DeclaredPortVlan>(`${base}/declared-port-vlans/${encodeURIComponent(id)}`, body, token, projectId);
}
export function deleteDeclaredPortVlan(id: string, token?: string, projectId?: string) {
	return api.delete<void>(`${base}/declared-port-vlans/${encodeURIComponent(id)}`, token, projectId);
}
