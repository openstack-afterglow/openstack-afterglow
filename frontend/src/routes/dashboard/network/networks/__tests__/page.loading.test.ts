import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';

const mocks = vi.hoisted(() => ({ get: vi.fn(), tick: () => {} }));
vi.mock('$lib/api/client', () => ({
  api: { get: mocks.get, withExperience: () => ({ get: mocks.get }) },
  ApiError: class extends Error {},
}));
vi.mock('$lib/stores/auth', () => ({
  auth: writable({ token: 'fixture', projectId: 'project', userId: 'user' }),
  canWrite: writable(true),
}));
vi.mock('$lib/utils/autoRefresh.svelte', () => ({
  createAutoRefresh: (tick: () => void) => {
    mocks.tick = tick;
    return { active: false, intervalSeconds: 30, intervalOptions: [30] };
  },
}));

import Page from '../+page.svelte';

const networkPath = '/api/v1/networks';
const floatingPath = '/api/v1/networks/floating-ips';
const floatingIp = (ip: string) => [{ id: 'ip', floating_ip_address: ip, fixed_ip_address: null, status: 'ACTIVE' }];

beforeEach(() => { mocks.get.mockReset(); });
afterEach(cleanup);

it('shows and polls floating IPs while the network request is pending, and retains IPs on failure', async () => {
  const pendingNetworks = Promise.withResolvers<unknown[]>();
  const nextFloating = Promise.withResolvers<unknown[]>();
  let floatingReads = 0;
  mocks.get.mockImplementation((path: string) => {
    if (path === networkPath) return pendingNetworks.promise;
    if (path === `${networkPath}/default`) return Promise.resolve({ network_id: null });
    if (path === floatingPath) {
      floatingReads++;
      if (floatingReads === 1) return Promise.resolve(floatingIp('192.0.2.20'));
      if (floatingReads === 2) return nextFloating.promise;
      return Promise.reject(new Error('offline'));
    }
    throw new Error(`Unexpected GET ${path}`);
  });
  render(Page);
  await screen.findByText('192.0.2.20');
  mocks.tick();
  expect(screen.getByText('192.0.2.20')).toBeTruthy();
  nextFloating.resolve(floatingIp('192.0.2.21'));
  await screen.findByText('192.0.2.21');
  mocks.tick();
  await waitFor(() => expect(floatingReads).toBe(3));
  await screen.findByRole('alert');
  expect(screen.getByText('192.0.2.21')).toBeTruthy();
  expect(mocks.get.mock.calls.filter(([path]) => path === networkPath)).toHaveLength(1);
  pendingNetworks.resolve([]);
});
