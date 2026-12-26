import { t as tr } from '$lib/i18n/ns/network-resources';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import { api, ApiError } from '$lib/api/client';
import { goto } from '$app/navigation';
import type { LoadBalancerDetail, Listener, Pool, Member, LbStatusNode } from '$lib/types/loadbalancer';
import { isDroverLoadBalancer, loadBalancerDeleteConfirmation } from '$lib/utils/droverLoadBalancer';
import { toast } from '$lib/stores/toast';
import { beginExperienceAction, beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, type ExperienceContext } from '$lib/utils/experience';
import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
import { isPendingLoadBalancer, mergeLoadBalancerStatus } from '$lib/utils/loadBalancerStatus';

export interface NetworkLbDetailOpts {
  lbId: () => string;
  token: () => string | undefined;
  projectId: () => string | undefined;
  owner?: () => string;
  autoRefresh?: () => boolean;
}

export function createNetworkLoadbalancerDetailController(opts: NetworkLbDetailOpts) {
  let lb = $state<LoadBalancerDetail | null>(null);
  let listeners = $state<Listener[]>([]);
  let pools = $state<Pool[]>([]);
  let selectedPoolMembers = $state<Member[]>([]);
  let selectedPoolId = $state<string | null>(null);
  let loading = $state(true);
  let error = $state('');
  let saving = $state(false);
  let statusTree = $state<LbStatusNode | null>(null);
  const isProtected = $derived(isDroverLoadBalancer(lb));
  const id = opts.lbId;
  const tok = opts.token;
  const pid = opts.projectId;
  const readOwner = () => JSON.stringify([opts.owner?.(), id(), pid(), !!tok()]);
  let readVersion = $state(0);
  let loadedOwner = $state('');
  if (opts.autoRefresh) {
    createTargetedRefresh<LoadBalancerDetail>({
      enabled: () => !!opts.autoRefresh?.() && !!tok() && !!pid() && !loading && loadedOwner === readOwner(),
      scope: () => `${readOwner()}:${readVersion}`,
      targets: () => lb && lb.id === id() && isPendingLoadBalancer(lb.status) ? [lb.id] : [],
      read: (lbId, signal) => api.get(`/api/v1/loadbalancers/${encodeURIComponent(lbId)}`, tok(), pid(), { cache: 'no-store', signal }),
      apply: (_, observed) => { if (lb) lb = mergeLoadBalancerStatus(lb, observed); },
    });
  }

  async function fetchAll(force = false, experience: ExperienceContext | undefined = beginExperienceLoad('network', 'resource.detail')) {
    const base = `/api/v1/loadbalancers/${id()}`;
    const token = tok();
    const projectId = pid();
    const owner = readOwner();
    const version = ++readVersion;
    const current = () => readVersion === version && readOwner() === owner;
    loading = true;
    error = '';
    experienceState(experience, 'loading');
    await Promise.allSettled([
      api.withExperience(experience).get<LoadBalancerDetail>(base, token, projectId, { refresh: force })
        .then(async v => {
          if (!current()) return;
          lb = v;
          loadedOwner = owner;
          statusTree = null;
          if (v.status === 'ERROR') {
            await api.withExperience(experience).get<LbStatusNode>(`${base}/status`, token, projectId, { refresh: force })
              .then(tree => { if (current()) statusTree = tree; })
              .catch(() => {});
          }
        })
        .catch(e => { if (current()) error = e instanceof ApiError ? e.message : tr('lb.errors.loadFailed'); }),
      api.withExperience(experience).get<Listener[]>(`${base}/listeners`, token, projectId, { refresh: force })
        .then(v => { if (current()) listeners = v; }).catch(() => {}),
      api.withExperience(experience).get<Pool[]>(`${base}/pools`, token, projectId, { refresh: force })
        .then(v => { if (current()) pools = v; }).catch(() => {}),
    ]);
    if (!current()) { experienceDiscarded(experience, 'stale'); return; }
    loading = false;
    if (error || experience?.action !== 'create') experienceState(experience, error ? 'error' : lb ? 'ready' : 'empty');
    if (experience) void experienceApplied(experience);
  }

  async function loadPoolMembers() {
    if (!selectedPoolId) { selectedPoolMembers = []; return; }
    const experience = beginExperienceLoad('network', 'resource.detail');
    api.withExperience(experience).get<Member[]>(`/api/v1/loadbalancers/${id()}/pools/${selectedPoolId}/members`, tok(), pid())
      .then(m => {
        selectedPoolMembers = m;
        experienceState(experience, m.length ? 'ready' : 'empty');
        if (experience) void experienceApplied(experience);
      })
      .catch(() => {});
  }

  async function createListener(form: { protocol: string; protocol_port: number; name: string }): Promise<boolean> {
    saving = true;
    const experience = beginExperienceAction('network', 'create', 'resource.detail');
    try {
      await api.withExperience(experience).post(`/api/v1/loadbalancers/${id()}/listeners`, form, tok(), pid());
      await fetchAll(false, experience);
      return true;
    } catch (e) {
      toast.error(tr('lb.errors.createListenerFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
      return false;
    } finally { saving = false; }
  }

  async function deleteListener(listenerId: string): Promise<void> {
    if (!await confirmDialog(tr('lb.confirm.deleteListener'))) return;
    saving = true;
    const experience = beginExperienceAction('network', 'delete', 'resource.detail');
    try {
      await api.withExperience(experience).delete(`/api/v1/loadbalancers/${id()}/listeners/${listenerId}`, tok(), pid());
      await fetchAll(false, experience);
    } catch (e) {
      toast.error(tr('lb.errors.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
    } finally { saving = false; }
  }

  async function createPool(form: { protocol: string; lb_algorithm: string; name: string }): Promise<boolean> {
    saving = true;
    const experience = beginExperienceAction('network', 'create', 'resource.detail');
    try {
      await api.withExperience(experience).post(`/api/v1/loadbalancers/${id()}/pools`, form, tok(), pid());
      await fetchAll(false, experience);
      return true;
    } catch (e) {
      toast.error(tr('lb.errors.createPoolFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
      return false;
    } finally { saving = false; }
  }

  async function deletePool(poolId: string): Promise<void> {
    if (!await confirmDialog(tr('lb.confirm.deletePool'))) return;
    saving = true;
    const experience = beginExperienceAction('network', 'delete', 'resource.detail');
    try {
      await api.withExperience(experience).delete(`/api/v1/loadbalancers/${id()}/pools/${poolId}`, tok(), pid());
      if (selectedPoolId === poolId) selectedPoolId = null;
      await fetchAll(false, experience);
    } catch (e) {
      toast.error(tr('lb.errors.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
    } finally { saving = false; }
  }

  async function addMember(form: { address: string; protocol_port: number; weight: number; name: string }): Promise<boolean> {
    if (!selectedPoolId) return false;
    saving = true;
    const experience = beginExperienceAction('network', 'attach', 'resource.detail');
    try {
      await api.withExperience(experience).post(`/api/v1/loadbalancers/${id()}/pools/${selectedPoolId}/members`, form, tok(), pid());
      selectedPoolMembers = await api.withExperience(experience).get<Member[]>(`/api/v1/loadbalancers/${id()}/pools/${selectedPoolId}/members`, tok(), pid());
      experienceState(experience, selectedPoolMembers.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience);
      return true;
    } catch (e) {
      toast.error(tr('lb.errors.addMemberFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
      return false;
    } finally { saving = false; }
  }

  async function removeMember(memberId: string): Promise<void> {
    if (!selectedPoolId || !await confirmDialog(tr('lb.confirm.removeMember'))) return;
    saving = true;
    const experience = beginExperienceAction('network', 'detach', 'resource.detail');
    try {
      await api.withExperience(experience).delete(`/api/v1/loadbalancers/${id()}/pools/${selectedPoolId}/members/${memberId}`, tok(), pid());
      selectedPoolMembers = selectedPoolMembers.filter(m => m.id !== memberId);
      experienceState(experience, selectedPoolMembers.length ? 'ready' : 'empty');
      if (experience) void experienceApplied(experience);
    } catch (e) {
      toast.error(tr('lb.errors.removeFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
    } finally { saving = false; }
  }

  async function deleteLb() {
    const lbId = id();
    const message = loadBalancerDeleteConfirmation(lb, lbId);
    if (!await confirmDialog(message)) return;
    saving = true;
    const experience = beginExperienceAction('network', 'delete', 'resource.detail');
    try {
      await api.withExperience(experience).delete(`/api/v1/loadbalancers/${lbId}`, tok(), pid());
      goto('/dashboard/network/loadbalancers');
    } catch (e) {
      toast.error(tr('lb.errors.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
      experienceState(experience, 'error');
      if (experience) void experienceApplied(experience);
      saving = false;
    }
  }

  return {
    get lb() { return lb; },
    get listeners() { return listeners; },
    get pools() { return pools; },
    get selectedPoolMembers() { return selectedPoolMembers; },
    get selectedPoolId() { return selectedPoolId; },
    set selectedPoolId(v: string | null) { selectedPoolId = v; },
    get loading() { return loading; },
    get error() { return error; },
    get saving() { return saving; },
    get statusTree() { return statusTree; },
    get isProtected() { return isProtected; },
    fetchAll,
    loadPoolMembers,
    createListener,
    deleteListener,
    createPool,
    deletePool,
    addMember,
    removeMember,
    deleteLb,
  };
}
