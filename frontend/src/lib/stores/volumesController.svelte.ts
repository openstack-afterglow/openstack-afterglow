import { t } from '$lib/i18n/ns/volume';
import { api, ApiError } from '$lib/api/client';
import { createSwr } from '$lib/utils/swr.svelte';
import { apiMut } from '$lib/api/mutations';
import { wizard, openWizard } from '$lib/stores/wizard';
import type { QuotaItem } from '$lib/types/quotas';
import type { Volume, Snapshot, VolumeBackup } from '$lib/types/volume';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import {
  beginExperienceLoad, experienceApplied, experienceDiscarded, experienceState, recordExperience, type ExperienceContext,
} from '$lib/utils/experience';

interface VolumeQuotas { storage: { volumes: QuotaItem; gigabytes: QuotaItem; }; }

export interface VolumesControllerOpts {
  token: () => string | undefined;
  projectId: () => string | undefined;
  owner?: () => string;
  volumeSnapshotsEnabled?: () => boolean;
}

/** Preselect this volume in the existing VM wizard without launching a VM. */
export function bootFromVolume(vol: Volume) {
  wizard.update(s => ({
    ...s,
    bootSource: 'volume',
    bootVolumeId: vol.id,
    bootVolumeName: vol.name,
    imageId: null,
    imageName: null,
  }));
  openWizard();
}

export function createVolumesController(opts: VolumesControllerOpts) {
  const readOwner = opts.owner ?? opts.projectId;
  const { swrGet, swrSet } = createSwr(readOwner);
  let volumes = $state<Volume[]>([]);
  let snapshots = $state<Snapshot[]>([]);
  let loading = $state(true);
  let refreshing = $state(false);
  let volumesKnown = $state(false);
  let snapshotsKnown = $state(false);
  let backupsKnown = $state(false);
  let snapshotsPending = false;
  let backupsPending = false;
  let quotasPending = false;
  let error = $state('');
  let deleting = $state<string | null>(null);
  let snapshotsLoading = $state(true);
  let snapshotsError = $state('');
  let backups = $state<VolumeBackup[]>([]);
  let backupsLoading = $state(true);
  let backupsError = $state('');
  let quotasError = $state('');
  let showModal = $state(false);
  let showTransferModal = $state(false);
  let transferVolumeId = $state('');
  let transferVolumeName = $state('');
  let transferMode = $state<'create' | 'receive' | 'list'>('create');
  let tab = $state<'volumes' | 'snapshots'>('volumes');
  let selectedVolumeId = $state<string | null>(null);
  let openActionMenu = $state<string | null>(null);
  let openSnapshotActionMenu = $state<string | null>(null);
  let extendTargetVol = $state<Volume | null>(null);
  let backupTargetVol = $state<Volume | null>(null);
  let snapshotTargetVol = $state<Volume | null>(null);
  let renameTargetVol = $state<Volume | null>(null);
  let detailRefreshKey = $state(0);
  let quotas = $state<VolumeQuotas | null>(null);

  const volumeSnapshotsOn = () => opts.volumeSnapshotsEnabled?.() ?? true;
  // Only the newest list request may write state, so a slow pre-rename or
  // previous-project response cannot overwrite fresher data.
  let volumesRequestSeq = $state(0);
  let volumeReadPending = $state(false);
  let volumeListNeedsRefresh = false;
  let snapshotsRequestSeq = 0;
  let backupsRequestSeq = 0;
  let quotasRequestSeq = 0;
  let scopeRevision = 0;
  let destroyed = false;
  // Diagnostic correlation is bounded independently of the unchanged product polling.
  const creationObservationTtlMs = 5 * 60_000;
  let pendingCreation: {
    context: ExperienceContext; id: string; project: string | undefined; revision: number;
    expiresAt: number; seen: boolean; lastCreatingState?: 'creating' | 'downloading';
  } | undefined;

  async function fetchVolumes(manual = false, context?: ExperienceContext, createdVolumeId?: string) {
    const path = '/api/v1/volumes';
    const seq = ++volumesRequestSeq;
    volumeReadPending = true;
    const project = opts.projectId();
    const token = opts.token();
    const owner = readOwner();
    const revision = scopeRevision;
    const owns = () => !destroyed && seq === volumesRequestSeq && revision === scopeRevision
      && project === opts.projectId() && token === opts.token() && owner === readOwner();
    const loadContext = destroyed ? undefined : beginExperienceLoad('block_storage', 'resource.list');
    const explicitContext = context?.segmentId === loadContext?.segmentId ? context : undefined;
    if (pendingCreation && (pendingCreation.context.segmentId !== loadContext?.segmentId
      || pendingCreation.project !== project || pendingCreation.revision !== revision
      || performance.now() >= pendingCreation.expiresAt)) {
      experienceDiscarded(pendingCreation.context,
        pendingCreation.context.segmentId !== loadContext?.segmentId || pendingCreation.project !== project
          || pendingCreation.revision !== revision ? 'scope_changed' : 'unknown');
      pendingCreation = undefined;
    }
    if (!destroyed && explicitContext && createdVolumeId) {
      if (pendingCreation && pendingCreation.context !== explicitContext) experienceDiscarded(pendingCreation.context, 'unknown');
      // Resource IDs are used only for exact authoritative readback matching, never event payloads.
      pendingCreation = { context: explicitContext, id: createdVolumeId, project, revision, expiresAt: performance.now() + creationObservationTtlMs, seen: false };
    }
    const pending = pendingCreation;
    const readContext = explicitContext ?? pending?.context ?? loadContext;
    const cached = swrGet<Volume[]>(path);
    if (cached && !volumesKnown) { volumes = cached; volumesKnown = true; loading = false; }
    if (manual) refreshing = true;
    // Revalidate at the regular cadence rather than resurrecting an older cached list.
    const refresh = manual || volumeListNeedsRefresh;
    try {
      const fresh = await api.get<Volume[]>(path, token, project,
        readContext ? { ...(refresh ? { refresh: true } : {}), experience: readContext } : refresh ? { refresh: true } : undefined);
      if (!owns()) {
        experienceDiscarded(readContext, destroyed ? 'unmounted'
          : project !== opts.projectId() || revision !== scopeRevision ? 'scope_changed' : 'stale');
        return;
      }
      volumes = fresh;
      volumesKnown = true;
      volumeListNeedsRefresh = false;
      swrSet(path, volumes);
      error = '';
      loading = false;
      refreshing = false;
      // List receipt, guarded state replacement and the following DOM commit remain distinct.
      await experienceApplied(readContext, undefined, owns);
      if (!owns()) return;
      recordExperience(readContext, 'view.exposure_changed', {
        visibility: typeof document === 'undefined' || document.visibilityState !== 'visible' ? 'hidden' : 'visible',
      });
      if (pending && pending === pendingCreation && pending.project === project && pending.revision === revision) {
        const created = fresh.find(volume => volume.id === pending.id);
        if (performance.now() >= pending.expiresAt) {
          experienceDiscarded(pending.context, 'unknown');
          pendingCreation = undefined;
        } else if (!created) {
          // A row never listed may still be propagating; a disappeared row has no inferred outcome.
          if (pending.seen) {
            experienceDiscarded(pending.context, 'unknown');
            pendingCreation = undefined;
          }
        } else if (created.status === 'available') {
          experienceState(pending.context, 'ready', 3);
          pendingCreation = undefined;
        } else if (created.status.startsWith('error')) {
          experienceState(pending.context, 'error', 3);
          pendingCreation = undefined;
        } else if (created.status === 'creating' || created.status === 'downloading') {
          pending.seen = true;
          if (pending.lastCreatingState !== created.status) experienceState(pending.context, 'loading', 3);
          pending.lastCreatingState = created.status;
        } else {
          // Attached/reserved/deleting/other states are not this create readback's readiness proof.
          experienceDiscarded(pending.context, 'unknown');
          pendingCreation = undefined;
        }
      }
    } catch (e) {
      if (!owns()) {
        experienceDiscarded(readContext, destroyed ? 'unmounted'
          : project !== opts.projectId() || revision !== scopeRevision ? 'scope_changed' : 'stale');
        return;
      }
      error = e instanceof ApiError ? t('listController.fetchFailed', { status: e.status }) : t('listController.serverError');
      loading = false;
      refreshing = false;
      experienceDiscarded(readContext, e instanceof DOMException && e.name === 'AbortError' ? 'aborted' : 'unknown');
      await experienceApplied(readContext, undefined, owns);
    } finally {
      if (seq === volumesRequestSeq) {
        volumeReadPending = false;
        loading = false;
        refreshing = false;
      }
    }
  }

  async function fetchSnapshots(manual = false) {
    const seq = ++snapshotsRequestSeq;
    const project = opts.projectId();
    const token = opts.token();
    const revision = scopeRevision;
    const owner = readOwner();
    const owns = () => !destroyed && revision === scopeRevision && owner === readOwner() && seq === snapshotsRequestSeq && project === opts.projectId() && token === opts.token();
    if (!volumeSnapshotsOn()) {
      snapshots = [];
      snapshotsKnown = false;
      snapshotsPending = false;
      snapshotsError = '';
      snapshotsLoading = false;
      return;
    }
    snapshotsPending = true;
    try {
      const result = await api.get<Snapshot[]>('/api/v1/volume-snapshots', token, project, manual ? { refresh: true } : undefined);
      if (!owns()) return;
      snapshots = result;
      snapshotsKnown = true;
      snapshotsError = '';
    } catch {
      if (owns()) snapshotsError = t('page.snapshotsUnavailable');
    } finally {
      if (owns()) { snapshotsPending = false; snapshotsLoading = false; }
    }
  }

  async function fetchBackups(manual = false) {
    const seq = ++backupsRequestSeq;
    const project = opts.projectId();
    const token = opts.token();
    const revision = scopeRevision;
    const owner = readOwner();
    const owns = () => !destroyed && revision === scopeRevision && owner === readOwner() && seq === backupsRequestSeq && project === opts.projectId() && token === opts.token();
    backupsPending = true;
    try {
      const result = await api.get<VolumeBackup[]>('/api/v1/volumes/backups', token, project, manual ? { refresh: true } : undefined);
      if (!owns()) return;
      backups = result;
      backupsKnown = true;
      backupsError = '';
    } catch {
      if (owns()) backupsError = t('page.backupsUnavailable');
    } finally {
      if (owns()) { backupsPending = false; backupsLoading = false; }
    }
  }

  async function fetchQuotas(manual = false) {
    const seq = ++quotasRequestSeq;
    const project = opts.projectId();
    const token = opts.token();
    const revision = scopeRevision;
    const owner = readOwner();
    const owns = () => !destroyed && revision === scopeRevision && owner === readOwner() && seq === quotasRequestSeq && project === opts.projectId() && token === opts.token();
    quotasPending = true;
    try {
      const result = await api.get<VolumeQuotas>('/api/v1/dashboard/quotas', token, project, manual ? { refresh: true } : undefined);
      if (!owns()) return;
      quotas = result;
      quotasError = '';
    } catch {
      if (owns()) quotasError = t('page.quotasUnavailable');
    } finally {
      if (owns()) quotasPending = false;
    }
  }

  function fetchAll(manual = false, skipPending = false) {
    if (!opts.projectId() || !opts.token()) return;
    if (!skipPending || !volumeReadPending) void fetchVolumes(manual);
    if (!skipPending || !snapshotsPending) void fetchSnapshots(manual);
    if (!skipPending || !backupsPending) void fetchBackups(manual);
    if (!skipPending || !quotasPending) void fetchQuotas(manual);
  }

  function openVolumePanel(id: string) {
    selectedVolumeId = id;
    history.pushState({ volumeId: id }, '', `/dashboard/volumes/${id}`);
  }

  function closeVolumePanel() {
    selectedVolumeId = null;
    history.pushState({}, '', '/dashboard/volumes');
  }

  function refreshSelectedDetail() {
    if (selectedVolumeId) detailRefreshKey += 1;
  }

  async function deleteVolume(id: string, name: string) {
    if (!(await confirmDialog(t('listController.deleteConfirm', { name: name || id.slice(0, 8) })))) return;
    deleting = id;
    try {
      await apiMut(t('listController.delete'), () => api.delete(`/api/v1/volumes/${id}`, opts.token(), opts.projectId()));
      await fetchVolumes();
    } catch {
      // error toast shown by apiMut
    } finally {
      deleting = null;
    }
  }

  async function deleteSnapshot(id: string, name: string) {
    if (!volumeSnapshotsOn()) return;
    if (!(await confirmDialog(t('listController.deleteSnapshotConfirm', { name: name || id.slice(0, 8) })))) return;
    deleting = id;
    try {
      await apiMut(t('listController.deleteSnapshot'), () =>
        api.delete(`/api/v1/volume-snapshots/${id}`, opts.token(), opts.projectId()),
      );
      await fetchSnapshots();
    } catch {
      // error toast shown by apiMut
    } finally {
      deleting = null;
    }
  }

  function openTransferModal(id = '', name = '', mode: 'create' | 'receive' | 'list' = 'create') {
    transferVolumeId = id;
    transferVolumeName = name;
    transferMode = mode;
    showTransferModal = true;
  }

  async function forceDeleteVolume(id: string, name: string) {
    if (!(await confirmDialog(t('listController.forceDeleteConfirm', { name: name || id.slice(0, 8) })))) return;
    deleting = id;
    try {
      await apiMut(t('listController.forceDelete'), () => api.post(`/api/v1/volumes/${id}/force-delete`, {}, opts.token(), opts.projectId()));
      await fetchVolumes();
    } catch {
      // error toast shown by apiMut
    } finally {
      deleting = null;
    }
  }

  /** Apply a successful PATCH response to the list and any open detail panel, then resync. */
  function applyRenamedVolume(updated: Volume, source: 'list' | 'detail') {
    renameTargetVol = null;
    volumes = volumes.map((vol) => (vol.id === updated.id ? { ...vol, ...updated } : vol));
    swrSet('/api/v1/volumes', volumes);
    if (source === 'list' && selectedVolumeId === updated.id) detailRefreshKey += 1;
    void fetchVolumes();
  }

  function applyVolumeObservation(id: string, result: Volume | null) {
    const index = volumes.findIndex(volume => volume.id === id);
    if (index === -1) return;
    if (result === null) {
      volumeListNeedsRefresh = true;
      volumes.splice(index, 1);
    } else {
      if (result.id !== id) return;
      if (volumes[index].status !== result.status) volumeListNeedsRefresh = true;
      volumes[index] = { ...volumes[index], ...result };
    }
    swrSet('/api/v1/volumes', volumes);
  }

  /** Drop per-project UI targets so a project switch never acts on the previous tenant's volume. */
  function resetProjectScope() {
    scopeRevision += 1;
    volumesRequestSeq += 1;
    volumes = [];
    error = '';
    volumesKnown = snapshotsKnown = backupsKnown = false;
    snapshotsPending = backupsPending = quotasPending = false;
    volumeReadPending = false;
    volumeListNeedsRefresh = false;
    experienceDiscarded(pendingCreation?.context, 'scope_changed');
    pendingCreation = undefined;
    snapshotsRequestSeq += 1;
    backupsRequestSeq += 1;
    quotasRequestSeq += 1;
    snapshotsLoading = true;
    snapshotsError = '';
    quotasError = '';
    snapshots = [];
    backups = [];
    backupsLoading = true;
    backupsError = '';
    quotas = null;
    renameTargetVol = null;
    extendTargetVol = null;
    backupTargetVol = null;
    snapshotTargetVol = null;
    showTransferModal = false;
    openActionMenu = null;
    openSnapshotActionMenu = null;
    if (selectedVolumeId) closeVolumePanel();
  }

  function destroy() {
    destroyed = true;
    experienceDiscarded(pendingCreation?.context, 'unmounted');
    pendingCreation = undefined;
  }

  return {
    get volumes() { return volumes; },
    get volumesKnown() { return volumesKnown; },
    get snapshotsKnown() { return snapshotsKnown; },
    get backupsKnown() { return backupsKnown; },
    get volumeReadPending() { return volumeReadPending; },
    get volumesRequestSeq() { return volumesRequestSeq; },
    applyVolumeObservation,
    get snapshots() { return snapshots; },
    get backups() { return backups; },
    get backupsLoading() { return backupsLoading; },
    get backupsError() { return backupsError; },
    get loading() { return loading; },
    set loading(v: boolean) { loading = v; },
    get refreshing() { return refreshing; },
    get error() { return error; },
    get snapshotsLoading() { return snapshotsLoading; },
    get snapshotsError() { return snapshotsError; },
    get quotasError() { return quotasError; },
    get deleting() { return deleting; },
    get showModal() { return showModal; },
    set showModal(v: boolean) { showModal = v; },
    get showTransferModal() { return showTransferModal; },
    set showTransferModal(v: boolean) { showTransferModal = v; },
    get transferVolumeId() { return transferVolumeId; },
    get transferVolumeName() { return transferVolumeName; },
    get transferMode() { return transferMode; },
    get tab() { return tab; },
    set tab(v: 'volumes' | 'snapshots') { tab = v; },
    get selectedVolumeId() { return selectedVolumeId; },
    get openActionMenu() { return openActionMenu; },
    set openActionMenu(v: string | null) { openActionMenu = v; },
    get openSnapshotActionMenu() { return openSnapshotActionMenu; },
    set openSnapshotActionMenu(v: string | null) { openSnapshotActionMenu = v; },
    get extendTargetVol() { return extendTargetVol; },
    set extendTargetVol(v: Volume | null) { extendTargetVol = v; },
    get backupTargetVol() { return backupTargetVol; },
    set backupTargetVol(v: Volume | null) { backupTargetVol = v; },
    get snapshotTargetVol() { return snapshotTargetVol; },
    set snapshotTargetVol(v: Volume | null) { snapshotTargetVol = v; },
    get renameTargetVol() { return renameTargetVol; },
    set renameTargetVol(v: Volume | null) { renameTargetVol = v; },
    get detailRefreshKey() { return detailRefreshKey; },
    get quotas() { return quotas; },
    destroy,
    fetchVolumes,
    fetchSnapshots,
    fetchBackups,
    fetchQuotas,
    fetchAll,
    openVolumePanel,
    closeVolumePanel,
    refreshSelectedDetail,
    deleteVolume,
    deleteSnapshot,
    openTransferModal,
    forceDeleteVolume,
    bootFromVolume,
    applyRenamedVolume,
    resetProjectScope,
  };
}
