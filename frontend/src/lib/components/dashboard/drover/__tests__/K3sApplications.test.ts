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
  it('retries a failed catalogue and keeps the empty state visible', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json({}, { status: 503 })).mockResolvedValueOnce(Response.json([]));
    render(K3sApplications, { cluster, editable: false });
    expect(screen.getByText('애플리케이션 템플릿을 불러오는 중…')).toBeTruthy();
    await screen.findByRole('alert');
    await fireEvent.click(screen.getByRole('button', { name: '다시 시도' }));
    expect(await screen.findByText('사용 가능한 애플리케이션 템플릿이 없습니다.')).toBeTruthy();
  });
  it('puts a running app first and reveals its access command only when ready', async () => {
    vi.useFakeTimers();
    fetchWithAuth.mockResolvedValueOnce(Response.json([template, { ...template, id: 'ray' }]))
      .mockResolvedValueOnce(row('REMOVED', 'complete'))
      .mockResolvedValueOnce(row('VERIFYING', 'health_checks'))
      .mockResolvedValueOnce(row('READY', 'complete'));
    render(K3sApplications, { cluster, editable: false });
    await vi.advanceTimersByTimeAsync(0);
    expect(screen.getAllByRole('heading', { level: 3 })[0].textContent).toBe('Ray');
    expect(screen.queryByText(/port-forward svc\/ray-cluster-head-svc/)).toBeNull();
    await vi.advanceTimersByTimeAsync(3000);
    expect(screen.getByRole('heading', { name: '애플리케이션 접속 방법' })).toBeTruthy();
    expect(screen.getByText(/port-forward svc\/ray-cluster-head-svc/)).toBeTruthy();
    expect(fetchWithAuth).toHaveBeenCalledTimes(4);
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

describe('Drover application data removal', () => {
  const app = (id: string) => ({ ...template, id, title_key: `applications.${id.replaceAll('-', '_')}.title`,
    minimum: { ...template.minimum, agent_cpu: 0, agent_memory_mib: 0 } });
  it('keeps data by default and offers a typed confirmation only after Drover refuses', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([app('argo-cd')])).mockResolvedValueOnce(row('READY', 'complete'))
      .mockResolvedValueOnce(row('FAILED', 'check_user_data', 'application_data_present'))
      .mockResolvedValueOnce(row('REMOVING', 'queued'));
    confirmDialog.mockResolvedValueOnce(true).mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    render(K3sApplications, { cluster, editable: true });
    expect(await screen.findByText(/port-forward svc\/argocd-server/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '데이터까지 제거' })).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: '제거' }));
    expect(confirmDialog.mock.calls[0][0]).toContain('아무것도 삭제하지 않고 중단합니다');
    expect(fetchWithAuth.mock.calls[2].slice(0, 2)).toEqual(['/api/v1/k3s/clusters/cluster/applications/argo-cd', expect.objectContaining({ method: 'DELETE' })]);
    expect((await screen.findByRole('alert')).textContent).toContain('이번 시도에서는 아무것도 삭제하지 않았습니다');
    expect(screen.queryByRole('button', { name: '제거' })).toBeNull();
    await fireEvent.click(screen.getByRole('button', { name: '데이터까지 제거' }));
    expect(confirmDialog.mock.calls[1]).toEqual([
      expect.stringContaining('resources-finalizer.argocd.argoproj.io'),
      { confirmLabel: '데이터까지 제거', requiredText: 'Argo CD', requiredTextLabel: '계속하려면 Argo CD 입력' },
    ]);
    expect(fetchWithAuth).toHaveBeenCalledTimes(3);
    await fireEvent.click(screen.getByRole('button', { name: '데이터까지 제거' }));
    await vi.waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(4));
    expect(fetchWithAuth.mock.calls[3].slice(0, 2)).toEqual([
      '/api/v1/k3s/clusters/cluster/applications/argo-cd?delete_data=true', expect.objectContaining({ method: 'DELETE', body: undefined }),
    ]);
  });
  it('explains the Slurm volume up front and always asks for its name', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([app('slurm')])).mockResolvedValueOnce(row('READY', 'complete'))
      .mockResolvedValueOnce(row('REMOVING', 'queued'));
    confirmDialog.mockResolvedValueOnce(true);
    render(K3sApplications, { cluster, editable: true });
    await fireEvent.click(await screen.findByRole('button', { name: '데이터까지 제거' }));
    expect(confirmDialog).toHaveBeenCalledWith(expect.stringContaining('10GiB 상태 볼륨'), expect.objectContaining({ requiredText: 'Slurm' }));
    await vi.waitFor(() => expect(fetchWithAuth.mock.calls[2]?.[0]).toMatch(/\/slurm\?delete_data=true$/));
  });
  it.each([
    ['application_external_custom_resources', /다른 네임스페이스나 클러스터 전체 범위/],
    ['chart_download_failed', /차트를 내려받지 못했습니다/],
    ['chart_checksum_mismatch', /체크섬이 일치하지 않아/],
  ])('explains %s without offering data deletion', async (code, message) => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([app('ray')])).mockResolvedValueOnce(row('FAILED', 'check_user_data', code));
    render(K3sApplications, { cluster, editable: true });
    expect(await screen.findByText(message)).toBeTruthy();
    expect(screen.queryByRole('button', { name: '데이터까지 제거' })).toBeNull();
  });
  it('leaves the GitHub Actions confirmation and details unchanged', async () => {
    fetchWithAuth.mockResolvedValueOnce(Response.json([app('github-actions')])).mockResolvedValueOnce(row('READY', 'complete'));
    confirmDialog.mockResolvedValueOnce(false);
    render(K3sApplications, { cluster, editable: true });
    await fireEvent.click(await screen.findByRole('button', { name: '제거' }));
    expect(confirmDialog).toHaveBeenCalledExactlyOnceWith('GitHub Actions 러너 애플리케이션과 클러스터의 관련 리소스를 제거할까요?');
    expect(screen.queryByText(/kubectl/)).toBeNull();
  });
});
