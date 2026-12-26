import { publishMutation } from '$lib/operations/events';
import { fetchWithAuth } from './client';

type Scalar = string | number | boolean;
export type InputValue = Scalar | InputValue[] | { [key: string]: InputValue | null } | null;
export type ApplicationInputs = Record<string, InputValue>;
export interface ApplicationRequest { id: string; inputs: ApplicationInputs }
export interface ApplicationField {
  type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object';
  title?: string;
  description?: string;
  format?: string;
  writeOnly?: boolean;
  enum?: Scalar[];
  default?: InputValue;
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
}
export interface ApplicationTemplate {
  id: string;
  version: string;
  title_key?: string;
  charts?: { id: string }[];
  minimum: {
    servers: number; agents: number;
    server_cpu: number; server_memory_mib: number;
    agent_cpu: number; agent_memory_mib: number;
  };
  input_schema: { properties: Record<string, ApplicationField>; required?: string[] };
}
export type ApplicationState = 'PENDING' | 'INSTALLING' | 'VERIFYING' | 'READY' | 'FAILED' | 'REMOVING' | 'REMOVED';
export interface ApplicationStatus { state: ApplicationState; step: string; error_code: string | null }
export interface ApplicationScope { token?: string; projectId?: string; signal: AbortSignal }
export class ApplicationHttpError extends Error {
  constructor(readonly status: number, readonly code?: string) { super(`Application HTTP ${status}`); }
}

const root = '/api/v1/k3s';
export const working = (state?: ApplicationState) => state === 'PENDING' || state === 'INSTALLING' || state === 'VERIFYING' || state === 'REMOVING';
export const unavailable = (error: unknown) => error instanceof ApplicationHttpError && [401, 403, 404].includes(error.status);

async function request<T>(path: string, scope: ApplicationScope, method = 'GET', body?: string): Promise<T> {
  const sentAt = Date.now();
  const res = await fetchWithAuth(`${root}${path}`, {
    method, body, signal: scope.signal, cache: 'no-store',
    ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' } }),
  }, scope.token, scope.projectId, { suppressAuthRedirect: true, replayOnUnauthorized: method === 'GET' });
  if (!res.ok) {
    const payload = await res.json().catch(() => null);
    throw new ApplicationHttpError(res.status, typeof payload?.detail === 'string' ? payload.detail : undefined);
  }
  const response = await res.json() as T;
  // The body of an installation can hold secrets and is not needed for its card.
  if (method !== 'GET') publishMutation({ method, path: `${root}${path}`, body: undefined, response, token: scope.token, projectId: scope.projectId, sentAt, answeredAt: Date.now() });
  return response;
}
export const applicationTemplates = (scope: ApplicationScope) => request<ApplicationTemplate[]>('/application-templates', scope);
const installation = (cluster: string, template: string) => `/clusters/${encodeURIComponent(cluster)}/applications/${encodeURIComponent(template)}`;
export async function applicationStatus(cluster: string, template: string, scope: ApplicationScope) {
  try { return await request<ApplicationStatus>(installation(cluster, template), scope); }
  catch (error) {
    if (error instanceof ApplicationHttpError && error.status === 404 && error.code === 'application_installation_not_found') return null;
    throw error;
  }
}
// Only `removeWithData` may delete user data; a plain removal never sends the parameter.
export type ApplicationAction = 'install' | 'retry' | 'remove' | 'removeWithData';
export function changeApplication(cluster: string, template: string, scope: ApplicationScope, action: ApplicationAction, inputs?: ApplicationInputs) {
  const body = action === 'install' ? JSON.stringify({ inputs }) : undefined;
  const suffix = action === 'retry' ? '/retry' : action === 'removeWithData' ? '?delete_data=true' : '';
  const method = action === 'remove' || action === 'removeWithData' ? 'DELETE' : 'POST';
  return request<ApplicationStatus>(installation(cluster, template) + suffix, scope, method, body);
}

export function defaultInputs(template: ApplicationTemplate): ApplicationInputs {
  return Object.fromEntries(Object.entries(template.input_schema.properties).flatMap(([key, field]) => {
    if (field.writeOnly) return [];
    const value = field.default ?? (template.id === 'github-actions' && key === 'container_mode' ? 'none' : undefined);
    return value === undefined ? [] : [[key, value]];
  }));
}
export function validInputs(template: ApplicationTemplate, inputs: ApplicationInputs): boolean {
  const { properties, required = [] } = template.input_schema;
  if (template.id === 'github-actions' && Number(inputs.min_runners ?? 0) > Number(inputs.max_runners)) return false;
  return Object.entries(properties).every(([key, field]) => {
    const value = Object.hasOwn(inputs, key) ? inputs[key] : undefined;
    if (value === undefined || value === '') return !required.includes(key);
    if (field.enum && !field.enum.some(option => option === value)) return false;
    if (field.type === 'array') return Array.isArray(value);
    if (field.type === 'object') return value !== null && typeof value === 'object' && !Array.isArray(value);
    if (field.type === 'boolean') return typeof value === 'boolean';
    if (field.type === 'number' || field.type === 'integer') {
      return typeof value === 'number' && Number.isFinite(value) && (field.type !== 'integer' || Number.isInteger(value)) &&
        value >= (field.minimum ?? -Infinity) && value <= (field.maximum ?? Infinity);
    }
    if (typeof value !== 'string' || value.length < (field.minLength ?? 0) || value.length > (field.maxLength ?? Infinity)) return false;
    try { return !field.pattern || new RegExp(field.pattern).test(value); }
    catch { return true; } // Drover remains authoritative for dialect-specific patterns.
  });
}
export function tooSmall(template: ApplicationTemplate, servers: number | undefined, agents: number | undefined, agentFlavor?: { vcpus: number; ram: number }) {
  const min = template.minimum;
  return (servers !== undefined && servers < min.servers) || (agents !== undefined && agents < min.agents) ||
    (!!agents && !!agentFlavor && (agentFlavor.vcpus < min.agent_cpu || agentFlavor.ram < min.agent_memory_mib));
}
