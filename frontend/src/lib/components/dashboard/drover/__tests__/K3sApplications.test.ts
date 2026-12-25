import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/svelte';
import type { K3sCluster } from '$lib/types/k3s';
import K3sApplications from '../K3sApplications.svelte';

const { fetchWithAuth, confirmDialog } = vi.hoisted(() => ({ fetchWithAuth: vi.fn(), confirmDialog: vi.fn() }));
vi.mock('$lib/api/client', () => ({ fetchWithAuth }));
vi.mock('$lib/stores/confirm.svelte', () => ({ confirmDialog }));

const template = { id: 'example', version: '1', minimum: { servers: 1, agents: 0, server_cpu: 2, server_memory_mib: 2048, agent_cpu: 2, agent_memory_mib: 2048 }, input_schema: { properties: {} } };
const cluster = { id: 'cluster', master_count: 1, agent_count: 1, status: 'ACTIVE' } as K3sCluster;
const row = (state: string, step: string, error_code: string | null = null) => Response.json({ state, step, error_code });
afterEach(() => { vi.resetAllMocks(); vi.useRealTimers(); });

describe('Drover application management', () => {
  it('polls only running work, retries safely and confirms removal', async () => {
    vi.useFakeTimers();
    fetchWithAuth.mockResolvedValueOnce(Response.json([template]))
      .mockResolvedValueOnce(row('INSTALLING', 'preflight'))
      .mockResolvedValueOnce(row('FAILED', 'upstream-detail-do-not-show', 'application_health_timeout'))
      .mockResolvedValueOnce(row('PENDING', 'queued'))
      .mockResolvedValueOnce(row('READY', 'complete'))
      .mockResolvedValueOnce(row('REMOVING', 'remove_namespaces'));
    const { unmount } = render(K3sApplications, { cluster, projectId: 'project', editable: true });
    await vi.advanceTimersByTimeAsync(0);
    expect(screen.getByText('설치 중')).toBeTruthy();
    await vi.advanceTimersByTimeAsync(3000);
    expect(screen.getByText('제한 시간 내에 애플리케이션이 준비되지 않았습니다.')).toBeTruthy();
    expect(screen.queryByText(/upstream-detail/)).toBeNull();
    await vi.advanceTimersByTimeAsync(9000);
    expect(fetchWithAuth).toHaveBeenCalledTimes(3);
    await fireEvent.click(screen.getByRole('button', { name: '다시 시도' }));
    expect(fetchWithAuth.mock.calls[3][0]).toMatch(/\/example\/retry$/);
    await vi.advanceTimersByTimeAsync(3000);
    confirmDialog.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    await fireEvent.click(screen.getByRole('button', { name: '제거' }));
    expect(fetchWithAuth).toHaveBeenCalledTimes(5);
    await fireEvent.click(screen.getByRole('button', { name: '제거' }));
    expect(fetchWithAuth.mock.calls[5][1].method).toBe('DELETE');
    const signal = fetchWithAuth.mock.calls[5][1].signal as AbortSignal;
    unmount();
    expect(signal.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(9000);
    expect(fetchWithAuth).toHaveBeenCalledTimes(6);
  });
  it('distinguishes an absent installation from an absent route and installs on the existing API', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([template]))
      .mockResolvedValueOnce(Response.json({ detail: 'application_installation_not_found' }, { status: 404 }))
      .mockResolvedValueOnce(row('READY', 'complete'));
    render(K3sApplications, { cluster, editable: true });
    await fireEvent.click(await screen.findByRole('button', { name: '설치' }));
    await fireEvent.click(screen.getByRole('button', { name: '설치' }));
    expect(fetchWithAuth.mock.calls[2].slice(0, 2)).toEqual([
      '/api/v1/k3s/clusters/cluster/applications/example', expect.objectContaining({ method: 'POST', body: '{"inputs":{}}' }),
    ]);
    expect(await screen.findByText('준비 완료')).toBeTruthy();
  });
  it('keeps the section without actions while the first status read fails temporarily', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([template])).mockResolvedValueOnce(Response.json({}, { status: 503 }))
      .mockResolvedValueOnce(row('READY', 'complete'));
    render(K3sApplications, { cluster, editable: true });
    expect(await screen.findByText('애플리케이션 상태를 확인하지 못했습니다.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '설치' })).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: '상태 새로고침' }));
    expect(await screen.findByText('준비 완료')).toBeTruthy();
  });
  it.each([403, 404])('hides the section on a denied or unsupported status route (HTTP %s)', async status => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([template])).mockResolvedValueOnce(Response.json({}, { status }));
    render(K3sApplications, { cluster, editable: true });
    await vi.waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole('heading', { name: '애플리케이션' })).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
