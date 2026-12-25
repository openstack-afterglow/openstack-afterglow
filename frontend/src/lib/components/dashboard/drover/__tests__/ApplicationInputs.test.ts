import { afterEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/svelte';
import type { ApplicationField, ApplicationTemplate } from '$lib/api/k3sApplications';
import { LOCALES } from '$lib/i18n/locales';
import { setLocale } from '$lib/i18n/runtime.svelte';
import { applicationText, applicationTitle } from '$lib/i18n/ns/drover-pages';
import ApplicationInputs from '../ApplicationInputs.svelte';

const count: ApplicationField = { type: 'integer', minimum: 1, maximum: 2, default: 1 };
const memory: ApplicationField = { type: 'string', enum: ['1Gi', '2Gi'], default: '1Gi' };
const make = (id: string, properties: Record<string, ApplicationField>, agents = 0): ApplicationTemplate => ({
  id, version: '1.0.0', title_key: `applications.${id.replaceAll('-', '_')}.title`,
  minimum: { servers: 1, agents, server_cpu: 4, server_memory_mib: 7168, agent_cpu: agents * 4, agent_memory_mib: agents * 7168 },
  input_schema: { properties },
});
const templates = [
  make('argo-cd', { server_replicas: count }),
  make('ray', { worker_replicas: count, worker_memory: memory }),
  make('slurm', { worker_replicas: count, worker_cpu: count, worker_memory: memory }, 1),
  make('kubeflow-trainer', {}),
];
afterEach(() => setLocale('ko'));

describe('application template copy', () => {
  it('labels every known input, states the minimum and shows how to connect', () => {
    for (const template of templates) {
      const { container, unmount } = render(ApplicationInputs, { template });
      for (const key of Object.keys(template.input_schema.properties)) expect(screen.queryByText(key)).toBeNull();
      expect(container.textContent).toContain('7168 MiB');
      expect(container.textContent).toContain('ClusterIP');
      expect(container.textContent?.includes('에이전트 0개')).toBe(false);
      expect(container.textContent?.includes('데이터 삭제를 반드시 확인')).toBe(template.id === 'slurm');
      unmount();
    }
  });
  it('is available in every locale', () => {
    const seen = new Set<string>();
    for (const locale of LOCALES) {
      setLocale(locale);
      seen.add(applicationText(templates[0], 'description') ?? '');
      for (const template of templates) {
        expect(applicationTitle(template)).not.toBe(template.id);
        for (const part of ['description', 'requirements', 'access'] as const) expect(applicationText(template, part)).toMatch(/\s/);
      }
    }
    expect(seen.size).toBe(LOCALES.length);
  });
  it('falls back to the schema for unknown templates', () => {
    const template = make('future-app', { worker_memory: { ...memory, title: 'Heap', description: 'From the schema' }, constructor: { type: 'string' as const } });
    const { container } = render(ApplicationInputs, { template });
    expect(applicationTitle(template)).toBe('future-app');
    expect(screen.getByLabelText(/Heap/)).toBeTruthy();
    expect(screen.getByText('From the schema')).toBeTruthy();
    expect(screen.getByLabelText(/constructor/)).toBeTruthy();
    expect(container.textContent).not.toContain('kubectl');
  });
});
