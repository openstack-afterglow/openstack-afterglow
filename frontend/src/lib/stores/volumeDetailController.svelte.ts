import { t } from '$lib/i18n/ns/volume';
import { getContext, setContext } from 'svelte';
import { api, ApiError } from '$lib/api/client';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import { toast } from '$lib/stores/toast';
import type { Instance } from '$lib/types/compute';
import type { Volume, VolumeSnapshot } from '$lib/types/volume';
import { createTargetedRefresh } from '$lib/utils/targetedRefresh.svelte';
import { isVolumeTransition, readVolumeForRefresh } from '$lib/utils/volumeRefresh';

export type { Volume, VolumeSnapshot };

export const statusColor: Record<string, string> = {
  available:      'text-green-400 bg-green-900/30',
  creating:       'text-amber-400 bg-amber-900/30',
  deleting:       'text-orange-400 bg-orange-900/30',
  error:          'text-red-400 bg-red-900/30',
  in_use:         'text-blue-400 bg-blue-900/30',
  reserved:       'text-purple-400 bg-purple-900/30',
  attaching:      'text-cyan-400 bg-cyan-900/30',
  detaching:      'text-amber-400 bg-amber-900/30',
  error_deleting: 'text-rose-400 bg-rose-900/30',
};

export type AttachmentInstanceName =
  | { state: 'loading' }
  | { state: 'resolved'; name: string }
  | { state: 'unavailable' };

export interface VolumeDetailOpts {
  volumeId: () => string;
  token: () => string | undefined;
  projectId: () => string | undefined;
  owner: () => string;
  fastOwner: () => string;
  fastRefreshEnabled: () => boolean;
  refreshKey: () => number;
  onDeleted?: () => void;
  onClose?: () => void;
  onRenamed?: (volume: Volume) => void;
  onChanged?: () => void;
  isSystemAdmin?: () => boolean;
  volumeSnapshotsEnabled?: () => boolean;
}

export function attachmentServerId(attachment: Record<string, unknown>): string {
  const value = attachment.server_id;
  return typeof value === 'string' ? value : '';
}

export function createVolumeDetailController(opts: VolumeDetailOpts) {
  let volume = $state<Volume | null>(null);
  let snapshots = $state<VolumeSnapshot[]>([]);
  let snapshotsKnown = $state(false);
  let snapshotsLoading = $state(false);
  let snapshotsReadError = $state('');
  let snapshotGeneration = 0;
  let instances = $state<Instance[]>([]);
  let loading = $state(true);
  let error = $state('');
  let deleting = $state(false);
  let deletingSnapshot = $state<string | null>(null);

  let showSnapshotForm = $state(false);
  let snapshotName = $state('');
  let snapshotDesc = $state('');
  let creatingSnapshot = $state(false);
  let snapshotError = $state('');

  let showAttachModal = $state(false);
  let attachInstanceId = $state('');
  let attaching = $state(false);
  let attachError = $state('');
  let showRenameModal = $state(false);
  let attachmentNames = $state<Record<string, AttachmentInstanceName>>({});
  const volumeSnapshotsOn = () => opts.volumeSnapshotsEnabled?.() ?? true;
  // Every load/reset bumps the generation so responses for a previous volume or
  // project never overwrite the currently displayed detail.
  let generation = $state(0);
  let volumeReadPending = $state(false);
  let observedOwner = $state('');
  const owner = () => JSON.stringify([opts.volumeId(), opts.owner()]);

  createTargetedRefresh({
    enabled: () => opts.fastRefreshEnabled() && !volumeReadPending && observedOwner === owner(),
    scope: () => JSON.stringify([owner(), opts.fastOwner(), generation, opts.refreshKey()]),
    targets: () => volume && volume.id === opts.volumeId() && isVolumeTransition(volume.status) ? [volume.id] : [],
    read: (id, signal) => readVolumeForRefresh(id, opts.token(), opts.projectId(), signal),
    apply: (id, result) => {
      if (result === null) {
        volume = null;
        error = t('detailController.loadFailed');
      } else if (result.id === id) {
        volume = { ...volume!, ...result };
        error = '';
      }
    },
  });
  // Instance names are cached per project so auto refresh does not refetch every
  // attached server. reset() and project changes replace the cache object, so a
  // late response can never write another tenant's (or a stale) name.
  let nameCache = { projectId: undefined as string | undefined, requested: new Set<string>() };

  const canDelete = $derived(
    !!volume && (volume.attachments?.length ?? 0) === 0 && !deleting
  );

  function resolveAttachmentNames(vol: Volume, proj: string | undefined) {
    if (nameCache.projectId !== proj) {
      nameCache = { projectId: proj, requested: new Set() };
      attachmentNames = {};
    }
    const cache = nameCache;
    const tok = opts.token();
    for (const serverId of new Set(vol.attachments.map(attachmentServerId))) {
      if (!serverId || cache.requested.has(serverId)) continue;
      cache.requested.add(serverId);
      attachmentNames = { ...attachmentNames, [serverId]: { state: 'loading' } };
      api.get<Instance>(`/api/v1/instances/${encodeURIComponent(serverId)}`, tok, proj)
        .then(
          (inst): AttachmentInstanceName => (inst?.name ? { state: 'resolved', name: inst.name } : { state: 'unavailable' }),
          (): AttachmentInstanceName => ({ state: 'unavailable' }),
        )
        .then((result) => {
          if (nameCache !== cache || opts.projectId() !== proj) return;
          attachmentNames = { ...attachmentNames, [serverId]: result };
        });
    }
  }

  function attachmentName(serverId: string): AttachmentInstanceName {
    return attachmentNames[serverId] ?? { state: 'unavailable' };
  }

  async function loadVolume(force = false) {
    const id = opts.volumeId();
    const tok = opts.token();
    const proj = opts.projectId();
    const requestOwner = owner();
    const gen = ++generation;
    volumeReadPending = true;
    const owns = () => gen === generation && requestOwner === owner();
    try {
      const vol = await api.get<Volume>(`/api/v1/volumes/${id}`, tok, proj, { refresh: force });
      if (!owns()) return;
      observedOwner = requestOwner;
      volume = vol;
      error = '';
      resolveAttachmentNames(vol, proj);
    } catch (e) {
      if (!owns()) return;
      if (invalidated(e)) {
        volume = null;
        clearSnapshots();
      }
      error = e instanceof ApiError ? e.message : t('detailController.loadFailed');
    } finally {
      if (gen === generation) {
        volumeReadPending = false;
        loading = false;
      }
    }
  }

  function invalidated(cause: unknown) {
    return cause instanceof ApiError && [401, 403, 404].includes(cause.status);
  }

  function clearSnapshots() {
    snapshotGeneration += 1;
    snapshots = [];
    snapshotsKnown = false;
    snapshotsLoading = false;
    snapshotsReadError = '';
  }

  async function loadSnapshots(force = false) {
    if (!volumeSnapshotsOn() || (snapshotsLoading && !force)) return;
    const requestOwner = owner();
    const gen = ++snapshotGeneration;
    const owns = () => gen === snapshotGeneration && requestOwner === owner() && volumeSnapshotsOn();
    snapshotsLoading = true;
    snapshotsReadError = '';
    try {
      const result = await api.get<VolumeSnapshot[]>(`/api/v1/volume-snapshots?volume_id=${opts.volumeId()}`, opts.token(), opts.projectId(), { refresh: force });
      if (!owns()) return;
      snapshots = result;
      snapshotsKnown = true;
    } catch (cause) {
      if (!owns()) return;
      if (invalidated(cause)) {
        snapshots = [];
        snapshotsKnown = false;
      }
      snapshotsReadError = cause instanceof ApiError ? cause.message : t('detailController.loadFailed');
    } finally {
      if (owns()) snapshotsLoading = false;
    }
  }

  function loadAll(force = false) {
    void loadSnapshots(force);
    return loadVolume(force);
  }

  function reset() {
    generation += 1;
    volumeReadPending = false;
    observedOwner = '';
    volume = null;
    clearSnapshots();
    instances = [];
    loading = true;
    error = '';
    showSnapshotForm = false;
    snapshotName = '';
    snapshotDesc = '';
    snapshotError = '';
    showAttachModal = false;
    attachInstanceId = '';
    attachError = '';
    showRenameModal = false;
    nameCache = { projectId: undefined, requested: new Set() };
    attachmentNames = {};
  }

  function openRenameModal() {
    if (!volume) return;
    showRenameModal = true;
  }

  function closeRenameModal() {
    showRenameModal = false;
  }

  function applyRenamedVolume(updated: Volume) {
    showRenameModal = false;
    if (!volume || updated.id !== volume.id) return;
    volume = { ...volume, ...updated };
    opts.onRenamed?.(updated);
    void loadAll();
  }

  async function openAttachModal() {
    showAttachModal = true;
    attachError = '';
    try {
      instances = await api.get<Instance[]>('/api/v1/instances', opts.token(), opts.projectId());
    } catch {
      instances = [];
    }
  }

  function closeAttachModal() {
    showAttachModal = false;
    attachError = '';
  }

  async function attachVolume() {
    if (!attachInstanceId) return;
    attaching = true;
    attachError = '';
    try {
      await api.post(
        `/api/v1/instances/${attachInstanceId}/volumes`,
        { volume_id: opts.volumeId() },
        opts.token(),
        opts.projectId(),
      );
      showAttachModal = false;
      attachInstanceId = '';
      await loadAll();
      opts.onChanged?.();
    } catch (e) {
      attachError = e instanceof ApiError ? e.message : t('detailController.attachFailed');
    } finally {
      attaching = false;
    }
  }

  async function deleteVolume() {
    const v = volume;
    const id = opts.volumeId();
    const proj = opts.projectId();
    if (!v || v.attachments.length > 0) return;
    if (!(await confirmDialog(t('detailController.deleteConfirm', { name: v.name || id.slice(0, 8) })))) return;
    if (opts.volumeId() !== id || opts.projectId() !== proj) return;
    deleting = true;
    try {
      await api.delete(`/api/v1/volumes/${id}`, opts.token(), proj);
      if (opts.volumeId() !== id || opts.projectId() !== proj) return;
      if (opts.onDeleted) opts.onDeleted();
      else opts.onClose?.();
    } catch (e) {
      toast.error(t('detailController.deleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
    } finally {
      deleting = false;
    }
  }

  async function forceDeleteVolume() {
    const v = volume;
    const id = opts.volumeId();
    const proj = opts.projectId();
    if (!v || !opts.isSystemAdmin?.() || !['error', 'error_deleting', 'deleting'].includes(v.status)) return;
    if (!(await confirmDialog(t('detailController.forceDeleteConfirm', { name: v.name || id.slice(0, 8) })))) return;
    if (opts.volumeId() !== id || opts.projectId() !== proj) return;
    deleting = true;
    try {
      await api.post(`/api/v1/volumes/${id}/force-delete`, {}, opts.token(), proj);
      if (opts.volumeId() !== id || opts.projectId() !== proj) return;
      if (opts.onDeleted) opts.onDeleted();
      else opts.onClose?.();
    } catch (e) {
      toast.error(t('detailController.forceDeleteFailed', { error: e instanceof ApiError ? e.message : String(e) }));
    } finally {
      deleting = false;
    }
  }

  function startSnapshot() {
    if (!volumeSnapshotsOn()) return;
    showSnapshotForm = true;
    snapshotError = '';
  }

  function cancelSnapshot() {
    showSnapshotForm = false;
    snapshotName = '';
    snapshotDesc = '';
    snapshotError = '';
  }

  async function createSnapshot() {
    if (!volumeSnapshotsOn()) return;
    if (!snapshotName.trim()) return;
    creatingSnapshot = true;
    snapshotError = '';
    try {
      await api.post(
        '/api/v1/volume-snapshots',
        { volume_id: opts.volumeId(), name: snapshotName.trim(), description: snapshotDesc.trim() || undefined },
        opts.token(),
        opts.projectId(),
      );
      snapshotName = '';
      snapshotDesc = '';
      showSnapshotForm = false;
      void loadSnapshots(true);
    } catch (e) {
      snapshotError = e instanceof ApiError ? e.message : t('detailController.snapshotFailed');
    } finally {
      creatingSnapshot = false;
    }
  }

  async function deleteSnapshot(id: string, name: string) {
    if (!volumeSnapshotsOn()) return;
    if (!(await confirmDialog(t('detailController.deleteSnapshotConfirm', { name: name || id.slice(0, 8) })))) return;
    deletingSnapshot = id;
    try {
      await api.delete(`/api/v1/volume-snapshots/${id}`, opts.token(), opts.projectId());
      snapshots = snapshots.filter(s => s.id !== id);
    } catch (e) {
      toast.error(t('detailController.deleteSnapshotFailed', { error: e instanceof ApiError ? e.message : String(e) }));
    } finally {
      deletingSnapshot = null;
    }
  }

  return {
    get volume() { return volume; },
    get snapshots() { return snapshots; },
    get snapshotsKnown() { return snapshotsKnown; },
    get snapshotsLoading() { return snapshotsLoading; },
    get snapshotsReadError() { return snapshotsReadError; },
    loadSnapshots,
    get instances() { return instances; },
    get loading() { return loading; },
    get error() { return error; },
    get deleting() { return deleting; },
    get deletingSnapshot() { return deletingSnapshot; },
    get showSnapshotForm() { return showSnapshotForm; },
    set showSnapshotForm(v: boolean) { showSnapshotForm = v; },
    get snapshotName() { return snapshotName; },
    set snapshotName(v: string) { snapshotName = v; },
    get snapshotDesc() { return snapshotDesc; },
    set snapshotDesc(v: string) { snapshotDesc = v; },
    get creatingSnapshot() { return creatingSnapshot; },
    get snapshotError() { return snapshotError; },
    get showAttachModal() { return showAttachModal; },
    get attachInstanceId() { return attachInstanceId; },
    set attachInstanceId(v: string) { attachInstanceId = v; },
    get attaching() { return attaching; },
    get attachError() { return attachError; },
    get canDelete() { return canDelete; },
    get showRenameModal() { return showRenameModal; },
    loadAll,
    reset,
    attachmentName,
    openRenameModal,
    closeRenameModal,
    applyRenamedVolume,
    openAttachModal,
    closeAttachModal,
    attachVolume,
    forceDeleteVolume,
    deleteVolume,
    startSnapshot,
    cancelSnapshot,
    createSnapshot,
    deleteSnapshot,
  };
}

export type VolumeDetailController = ReturnType<typeof createVolumeDetailController>;

const VOLUME_DETAIL_KEY = Symbol('volume-detail');

export function provideVolumeDetailController(store: VolumeDetailController) {
  setContext(VOLUME_DETAIL_KEY, store);
}

export function useVolumeDetailController(): VolumeDetailController {
  const store = getContext<VolumeDetailController | undefined>(VOLUME_DETAIL_KEY);
  if (!store) throw new Error('useVolumeDetailController must be called within VolumeDetailPanel');
  return store;
}
