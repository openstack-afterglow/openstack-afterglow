vi.mock('$lib/api/client', () => ({
  api: {
    withExperience() { return this; },
    get: vi.fn(async (path: string) => {
      if (path === '/api/v1/admin/all-loadbalancers') {
        return [
          { id: 'lb-1', name: 'user-lb', status: 'ACTIVE', operating_status: 'ONLINE', vip_address: '192.0.2.10', project_id: 'admin-proj', tags: [] },
          { id: 'lb-2', name: 'drover-lb', status: 'ACTIVE', operating_status: 'ONLINE', vip_address: '192.0.2.11', project_id: 'admin-proj', tags: ['drover.managed=true', 'drover.resource_type=load_balancer'] },
          { id: 'lb-foreign', name: 'foreign-lb', status: 'ACTIVE', operating_status: 'ONLINE', vip_address: '192.0.2.12', project_id: 'other-project', tags: [] },
        ];
      }
      if (path === '/api/v1/loadbalancers/lb-2') {
        return { id: 'lb-2', name: 'drover-lb', description: '', status: 'ACTIVE', operating_status: 'ONLINE', vip_address: '192.0.2.11', tags: ['drover.managed=true', 'drover.resource_type=load_balancer'] };
      }
      if (path.endsWith('/listeners') || path.endsWith('/pools')) return [];
      return {};
    }),
    delete: vi.fn(async () => undefined),
  },
  ApiError: class ApiError extends Error { status = 500; },
}));

vi.mock('$lib/stores/confirm.svelte', () => ({
  confirmDialog: vi.fn(async () => true),
}));

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { auth } from '$lib/stores/auth';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import LoadBalancerDetailPanel from '$lib/components/LoadBalancerDetailPanel.svelte';
import LbDetailHeader from '$lib/components/dashboard/loadbalancers/LbDetailHeader.svelte';
import AdminLoadBalancerPage from '../+page.svelte';

const ordinaryLb = {
  id: 'lb-1',
  name: 'user-lb',
  status: 'ACTIVE',
  operating_status: 'ONLINE',
  vip_address: '10.0.0.1',
  vip_subnet_id: null,
  tags: [],
};
const protectedLb = {
  id: 'lb-2',
  name: 'drover-lb',
  status: 'ACTIVE',
  operating_status: 'ONLINE',
  vip_address: '10.0.0.2',
  vip_subnet_id: null,
  tags: ['drover.managed=true', 'drover.resource_type=load_balancer'],
};

function setAdminAuth() {
  auth.set({
    token: 'admin-token',
    refreshToken: null,
    accessExpiresAt: null,
    userId: 'admin',
    username: 'admin',
    projectId: 'admin-proj',
    projectName: 'admin',
    availableProjects: [],
    roles: ['admin'],
    isSystemAdmin: true,
    federated: false, domainId: 'domain-1', domainName: 'Domain', isDomainManager: false,
  });
}

describe('Admin LoadBalancer Page and Protection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setAdminAuth();
  });

  it('selects ordinary load balancers in bulk and keeps Drover resources unavailable', async () => {
    render(AdminLoadBalancerPage);

    const userLbCheckbox = await screen.findByRole('checkbox', { name: 'user-lb 선택' });
    expect((userLbCheckbox as HTMLInputElement).disabled).toBe(false);

    const droverLbCheckbox = screen.getByRole('checkbox', { name: 'drover-lb 선택' });
    expect((droverLbCheckbox as HTMLInputElement).disabled).toBe(true);
    const foreignLbCheckbox = screen.getByRole('checkbox', { name: 'foreign-lb 선택' });
    expect((foreignLbCheckbox as HTMLInputElement).disabled).toBe(true);

    await fireEvent.click(screen.getByRole('checkbox', { name: '전체 로드밸런서 선택' }).closest('label')!);
    expect((userLbCheckbox as HTMLInputElement).checked).toBe(true);
    expect((droverLbCheckbox as HTMLInputElement).checked).toBe(false);
    expect((foreignLbCheckbox as HTMLInputElement).checked).toBe(false);
    expect(await screen.findByRole('region', { name: '선택한 로드밸런서 일괄 작업' })).toBeTruthy();
  });

  it('labels only Drover-managed detail deletion as forced', async () => {
    const { rerender } = render(LbDetailHeader, {
      props: { lb: ordinaryLb, saving: false, onDelete: vi.fn() },
    });
    expect(screen.getByRole('button', { name: '삭제' })).toBeTruthy();

    await rerender({ lb: protectedLb, saving: false, onDelete: vi.fn() });
    expect(screen.getByRole('button', { name: '강제 삭제' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '삭제' })).toBeNull();
  });

  it('force-deletes a Drover resource through the existing endpoint after the stronger warning', async () => {
    const onDeleted = vi.fn();
    render(LoadBalancerDetailPanel, {
      props: { lbId: 'lb-2', onDeleted },
    });

    await fireEvent.click(await screen.findByRole('button', { name: '강제 삭제' }));

    await waitFor(() => {
      expect(confirmDialog).toHaveBeenCalledTimes(1);
      expect(api.delete).toHaveBeenCalledWith('/api/v1/loadbalancers/lb-2', 'admin-token', 'admin-proj');
      expect(onDeleted).toHaveBeenCalledTimes(1);
    });
  });

  it('refreshes only pending rows through the admin item route and preserves inventory ownership', async () => {
    vi.useFakeTimers();
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
    try {
      const foreign = { ...ordinaryLb, id: 'foreign', name: 'foreign-lb', project_id: 'other-project', status: 'PENDING_UPDATE' };
      vi.mocked(api.get)
        .mockResolvedValueOnce([
          { ...ordinaryLb, project_id: 'admin-proj' },
          { ...protectedLb, project_id: 'admin-proj', status: 'ERROR' },
          foreign,
        ])
        .mockResolvedValueOnce({ ...foreign, name: 'unscoped name', status: 'ACTIVE', operating_status: 'OFFLINE' });
      render(AdminLoadBalancerPage);
      await vi.advanceTimersByTimeAsync(3_999);
      expect(api.get).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(1);
      expect(api.get).toHaveBeenCalledTimes(2);
      expect(api.get).toHaveBeenLastCalledWith('/api/v1/admin/loadbalancers/foreign', 'admin-token', 'admin-proj', { cache: 'no-store', signal: expect.any(AbortSignal) });
      expect((screen.getByRole('checkbox', { name: 'foreign-lb 선택' }) as HTMLInputElement).disabled).toBe(true);
      expect(screen.queryByText('unscoped name')).toBeNull();
      expect(screen.queryByText('PENDING_UPDATE')).toBeNull();
      await vi.advanceTimersByTimeAsync(8_000);
      expect(api.get).toHaveBeenCalledTimes(2);
    } finally {
      cleanup();
      hidden.mockRestore();
      online.mockRestore();
      vi.useRealTimers();
    }
  });
});
