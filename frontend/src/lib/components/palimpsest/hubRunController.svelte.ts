import { hubRunApi, HubRunError, imageDeleteReason, type ImageDeleteReason, type HubBuildIntent, type HubImageJob, type HubInstanceOptions, type HubRunAction, type HubRunInstance, type HubRunIntent, type HubRunOwner } from '$lib/api/palimpsestHubRun';
import type { HubMe } from '$lib/api/palimpsestHub';
import { actionObserved, admissionJournal, instanceActions, observeInstance } from './hubRunRules';

const interval = 10_000;
const idleLimit = 600_000;
type Admission = 'build' | 'run';
type Read = 'identity' | 'jobs' | 'instances' | 'options' | `job:${string}` | `instance:${string}` | `connection:${string}`;
type Notice = { result: 'error' | 'unknown' | 'accepted'; detail?: string; id?: string; reason?: ImageDeleteReason };
const jobActive = (job: HubImageJob) => ['queued', 'building'].includes(job.status);
const text = (error: unknown) => error instanceof Error ? error.message : String(error);
const retryAt = (error: unknown) => error instanceof HubRunError ? error.retryAt : 0;
function unknownEffect(error: unknown, instanceAdmission: boolean): boolean {
  if (!(error instanceof HubRunError)) return true;
  if (instanceAdmission && error.status === 409 && error.retryAt) return false;
  return error.status >= 500 || [408, 409].includes(error.status);
}

export function createHubRunController(owner: HubRunOwner, canRead: () => boolean, canWrite: () => boolean, isActive: () => boolean) {
  const abort = new AbortController();
  const api = hubRunApi(owner, abort.signal);
  const builds = admissionJournal<HubBuildIntent>();
  const runs = admissionJournal<HubRunIntent>();
  const own = new Set<string>();
  let listedJobs = new Set<string>();
  // A list read that started before a delete must not bring the row back.
  const deletedJobs = new Set<string>();
  let jobCursor = 0;
  let jobDetailRetryAt = 0;
  const readBackoff = new Map<Read, { failures: number; until: number; server?: number }>();
  const reads = new Map<Read, Promise<boolean>>();
  const waitingAdmission = new Set<Admission>();
  const mutationDeadlines = new Map<string, number>();
  let me = $state.raw<HubMe | null>(null);
  let options = $state.raw<HubInstanceOptions | null>(null);
  let jobs = $state.raw<Record<string, HubImageJob>>({});
  let instances = $state.raw<Record<string, HubRunInstance>>({});
  let connections = $state.raw<Record<string, unknown>>({});
  let renewals = $state.raw<Record<string, string>>({});
  let uncertainties = $state.raw<Record<string, { action: HubRunAction; retryAt: number }>>({});
  let errors = $state.raw<Partial<Record<Read, string>>>({});
  let busy = $state.raw<Record<string, boolean>>({});
  let cooldown = $state.raw<Record<string, boolean>>({});
  let notices = $state.raw<Partial<Record<string, Notice>>>({});
  let stopped = $state(false);
  let refreshRunning = $state(false);
  let seenJobs = $state(false);
  let seenInstances = $state(false);
  let reconcileAdmissions = $state.raw<Partial<Record<Admission, boolean>>>({});
  let timer: ReturnType<typeof setTimeout> | undefined;
  let quietSince = Date.now();
  let enabled = false;
  let authority = false;
  let authorityVersion = 0;
  let refreshFlight: Promise<void> | undefined;
  let refreshAgain = false;
  const writable = () => !!me?.capabilities.upload && authority && canWrite();
  const visible = () => enabled && isActive() && canRead() && !abort.signal.aborted;

  function rememberJob(row: HubImageJob) {
    if (deletedJobs.has(row.id)) return;
    const previous = jobs[row.id];
    // A list or admission response can arrive after an observed detail.
    if (previous && ((previous.completed_at && !row.completed_at) || (previous.started_at && row.status === 'queued'))) return;
    const next = { ...previous, ...row };
    if (JSON.stringify([row.status, row.started_at, row.completed_at, row.error_code, row.output_digests, row.published_image_id]) !==
        JSON.stringify(previous && [previous.status, previous.started_at, previous.completed_at, previous.error_code, previous.output_digests, previous.published_image_id])) quietSince = Date.now();
    jobs = { ...jobs, [row.id]: next };
    if (builds.confirm(row.request_id) && notices.build?.id === row.request_id) {
      notices = { ...notices, build: { result: 'accepted', id: row.id } };
    }
  }

  function rememberInstance(row: HubRunInstance, reconciliation?: (typeof uncertainties)[string]) {
    const previous = instances[row.id];
    if (previous && previous.updated_at > row.updated_at) return;
    if (!previous || previous.updated_at !== row.updated_at || previous.status !== row.status || previous.provider_phase !== row.provider_phase
      || previous.result_recorded_at !== row.result_recorded_at || JSON.stringify(previous.resume_result) !== JSON.stringify(row.resume_result)) quietSince = Date.now();
    if (runs.confirm(row.request_id)) {
      own.add(row.id);
      if (notices.run?.id === row.request_id) notices = { ...notices, run: { result: 'accepted', id: row.id } };
    }
    instances = { ...instances, [row.id]: row };
    const uncertain = uncertainties[row.id];
    // Only an exact detail read dispatched after the hold may release the lock.
    // Its row can be a committed snapshot, not evidence that the action failed.
    if (uncertain && uncertain === reconciliation) {
      const remaining = { ...uncertainties };
      delete remaining[row.id];
      uncertainties = remaining;
      if (actionObserved(uncertain.action, row)) notices = { ...notices, [row.id]: undefined };
    }
  }

  function read<T>(key: Read, call: () => Promise<T>, apply: (value: T) => void, manual = false): Promise<boolean> {
    if (!visible()) return Promise.resolve(false);
    const existing = reads.get(key);
    if (existing) return existing;
    const delay = readBackoff.get(key);
    if (delay && (manual ? delay.server ?? 0 : delay.until) > Date.now()) return Promise.resolve(false);
    const version = authorityVersion;
    const current = () => visible() && version === authorityVersion;
    const work = (async () => {
      try {
        const value = await call();
        if (!current()) return false;
        apply(value);
        readBackoff.delete(key);
        if (errors[key]) errors = { ...errors, [key]: undefined };
        return true;
      } catch (error) {
        if (!current()) return false;
        const failures = (delay?.failures ?? 0) + 1;
        const header = retryAt(error);
        // Manual refresh bypasses local error backoff, never server Retry-After.
        if (header > Date.now() || !manual) {
          readBackoff.set(key, { failures, server: header, until: Math.max(header, Date.now() + Math.min(interval * 2 ** (failures - 1), 60_000) + Math.random() * 1_000) });
        }
        errors = { ...errors, [key]: text(error) };
        return false;
      } finally { reads.delete(key); }
    })();
    reads.set(key, work);
    return work;
  }

  async function list(manual: boolean) {
    const afterBuild = waitingAdmission.has('build');
    const afterRun = waitingAdmission.has('run');
    await Promise.all([
      read('jobs', api.jobs, rows => {
        listedJobs = new Set(rows.map(row => row.id));
        rows.forEach(rememberJob); seenJobs = true;
        if (afterBuild) {
          waitingAdmission.delete('build'); reconcileAdmissions = { ...reconcileAdmissions, build: false };
        }
      }, manual),
      read('instances', api.instances, rows => {
        rows.forEach(row => rememberInstance(row)); seenInstances = true;
        if (afterRun) {
          waitingAdmission.delete('run'); reconcileAdmissions = { ...reconcileAdmissions, run: false };
        }
      }, manual),
    ]);
  }

  function jobDetail(id: string, manual = true) {
    if (jobDetailRetryAt > Date.now()) return Promise.resolve(false);
    return read(`job:${id}`, async () => {
      try { return await api.job(id); }
      catch (error) {
        if (error instanceof HubRunError && error.status === 429) jobDetailRetryAt = error.retryAt || Date.now() + 60_000;
        throw error;
      }
    }, rememberJob, manual);
  }
  function instanceDetail(id: string, manual = true) {
    let reconciliation: (typeof uncertainties)[string] | undefined;
    return read(`instance:${id}`, () => {
      const pending = uncertainties[id];
      if (pending && Date.now() >= pending.retryAt) reconciliation = pending;
      return api.instance(id);
    }, row => rememberInstance(row, reconciliation), manual);
  }
  function checkInstance(id: string) {
    quietSince = Date.now(); stopped = false;
    return instanceDetail(id).finally(schedule);
  }

  const hasWork = () => waitingAdmission.size > 0 || Object.values(jobs).some(jobActive)
    || Object.values(instances).some(row => observeInstance(row) || !!uncertainties[row.id]);

  function schedule() {
    clearTimeout(timer);
    const now = Date.now();
    for (const [key, deadline] of mutationDeadlines) {
      if (deadline <= now) { mutationDeadlines.delete(key); cooldown = { ...cooldown, [key]: false }; }
    }
    if (!visible()) return;
    const remaining = quietSince + idleLimit - now;
    const watch = !!me?.capabilities.inventory && hasWork();
    stopped = watch && remaining <= 0;
    const nextPoll = watch && !stopped && !refreshFlight ? Math.min(interval, remaining) : Infinity;
    const nextUnlock = Math.min(...mutationDeadlines.values()) - now;
    if (!Number.isFinite(Math.min(nextPoll, nextUnlock))) return;
    timer = setTimeout(() => {
      if (nextPoll <= nextUnlock && Date.now() < quietSince + idleLimit) void refresh(false);
      else schedule();
    }, Math.min(nextPoll, nextUnlock, 2_147_483_647));
  }

  function refresh(manual = true): Promise<void> {
    if (!visible()) return Promise.resolve();
    if (manual) { quietSince = Date.now(); stopped = false; }
    if (refreshFlight) {
      refreshAgain ||= manual;
      return refreshFlight;
    }
    refreshRunning = true;
    refreshFlight = (async () => {
      if (manual || !me) {
        const verified = await read('identity', api.me, value => {
          if (value.user_id !== owner.userId || value.project_id !== owner.projectId) throw new Error('Hub identity mismatch');
          me = value;
        }, manual);
        if (!verified) { me = null; return; }
        if (!me?.capabilities.inventory) { jobs = {}; instances = {}; connections = {}; renewals = {}; return; }
      }
      if (!me?.capabilities.inventory) return;
      await Promise.all([
        list(manual),
        manual && writable() ? read('options', api.options, value => { options = value; }, true) : undefined,
      ]);
      if (!visible()) return;
      // The Hub limits per-job detail reads to 30/minute. The bounded list already carries progress.
      const missing = Object.values(jobs).filter(row => !listedJobs.has(row.id) && (manual || jobActive(row)));
      const nextJobs = missing.length > 4
        ? Array.from({ length: 4 }, (_, index) => missing[(jobCursor + index) % missing.length]) : missing;
      jobCursor += nextJobs.length;
      const work = [
        ...nextJobs.map(row => () => jobDetail(row.id, manual)),
        ...Object.values(instances).filter(row => manual || !!uncertainties[row.id] || observeInstance(row))
          .map(row => () => instanceDetail(row.id, manual)),
      ];
      for (let i = 0; i < work.length && visible(); i += 8) await Promise.all(work.slice(i, i + 8).map(call => call()));
    })().finally(() => {
      refreshFlight = undefined;
      refreshRunning = false;
      if (refreshAgain && visible()) { refreshAgain = false; void refresh(); }
      else schedule();
    });
    return refreshFlight;
  }

  function hold(key: string, error: unknown) {
    const deadline = retryAt(error);
    if (deadline <= Date.now()) return;
    mutationDeadlines.set(key, deadline);
    cooldown = { ...cooldown, [key]: true };
  }

  function canSubmit(key: Admission) {
    return visible() && writable() && !busy[key] && !cooldown[key] && !reconcileAdmissions[key]
      && (key !== 'build' || !!me?.capabilities.build);
  }

  async function admit<T extends HubBuildIntent | HubRunIntent>(key: Admission, intent: T) {
    if (!canSubmit(key)) return;
    const attempt = key === 'build' ? builds.prepare(intent as HubBuildIntent) : runs.prepare(intent as HubRunIntent);
    const id = attempt.id;
    const version = authorityVersion;
    busy = { ...busy, [key]: true };
    notices = { ...notices, [key]: undefined };
    quietSince = Date.now();
    try {
      const row = key === 'build'
        ? await api.build(attempt.intent as HubBuildIntent, id)
        : await api.run(attempt.intent as HubRunIntent, id);
      if (!row?.id || row.request_id !== id) throw new Error('Hub admission receipt does not match the request');
      if (!abort.signal.aborted && version === authorityVersion && canRead()) {
        if (key === 'build') rememberJob(row as HubImageJob);
        else rememberInstance(row as HubRunInstance);
        notices = { ...notices, [key]: { result: 'accepted', id: row.id } };
      }
    } catch (error) {
      if (abort.signal.aborted || version !== authorityVersion || !canRead()) return;
      const unknown = unknownEffect(error, key === 'run');
      notices = { ...notices, [key]: { result: unknown ? 'unknown' : 'error', id, detail: text(error) } };
      if (unknown || (key === 'run' && error instanceof HubRunError && error.status === 409 && error.retryAt)) {
        const listKey = key === 'build' ? 'jobs' : 'instances';
        waitingAdmission.add(key);
        reconcileAdmissions = { ...reconcileAdmissions, [key]: true };
        if (retryAt(error) > Date.now()) readBackoff.set(listKey, { failures: 0, until: retryAt(error), server: retryAt(error) });
        else if (!refreshFlight && !reads.has(listKey)) void list(false);
      }
      hold(key, error);
    } finally {
      if (!abort.signal.aborted) { busy = { ...busy, [key]: false }; schedule(); }
    }
  }

  async function mutate(id: string, action: HubRunAction) {
    const row = instances[id];
    if (!visible() || !row || busy[id] || cooldown[id] || uncertainties[id]
      || !instanceActions(row, writable(), own.has(id)).includes(action)) return;
    const version = authorityVersion;
    const current = () => !abort.signal.aborted && version === authorityVersion && canRead();
    busy = { ...busy, [id]: true };
    notices = { ...notices, [id]: undefined };
    quietSince = Date.now();
    try {
      if (action === 'renew') {
        const result = await api.renew(id);
        if (current()) renewals = { ...renewals, [id]: result.trust_expires_at };
      } else {
        const result = await api.action(row, action);
        if (current()) rememberInstance(result);
      }
      if (current()) notices = { ...notices, [id]: { result: 'accepted' } };
    } catch (error) {
      if (!current()) return;
      const unknown = unknownEffect(error, false);
      notices = { ...notices, [id]: { result: unknown ? 'unknown' : 'error', detail: text(error) } };
      if (unknown) uncertainties = { ...uncertainties, [id]: { action, retryAt: retryAt(error) } };
      if (retryAt(error) > Date.now()) readBackoff.set(`instance:${id}`, { failures: 0, until: retryAt(error), server: retryAt(error) });
      hold(id, error);
    } finally {
      if (!abort.signal.aborted) {
        if (current()) await instanceDetail(id, false);
        busy = { ...busy, [id]: false };
        schedule();
      }
    }
  }

  function forgetJob(id: string) {
    deletedJobs.add(id);
    listedJobs.delete(id);
    const { [id]: _removed, ...rest } = jobs;
    jobs = rest;
  }

  async function removeJob(id: string) {
    const row = jobs[id];
    const key = `job:${id}`;
    if (!visible() || !writable() || !row || jobActive(row) || busy[key] || cooldown[key]) return;
    const version = authorityVersion;
    const current = () => !abort.signal.aborted && version === authorityVersion && canRead();
    busy = { ...busy, [key]: true };
    notices = { ...notices, [key]: undefined };
    try {
      await api.deleteJob(id);
      if (current()) forgetJob(id);
    } catch (error) {
      if (!current()) return;
      // 404 also covers a job of another user, so only an unreadable job counts as gone.
      const missing = error instanceof HubRunError && error.status === 404;
      const gone = missing && await api.job(id).then(() => false,
        (failure: unknown) => failure instanceof HubRunError && failure.status === 404);
      if (!current()) return;
      if (gone) forgetJob(id);
      else {
        const reason = imageDeleteReason(error);
        notices = { ...notices, [key]: { result: reason === 'unknown' ? 'unknown' : 'error', reason } };
        hold(key, error);
      }
    } finally {
      if (!abort.signal.aborted) { busy = { ...busy, [key]: false }; schedule(); }
    }
  }

  return {
    get me() { return me; }, get options() { return options; }, get jobs() { return Object.values(jobs); }, get instances() { return Object.values(instances); },
    get connections() { return connections; }, get renewals() { return renewals; }, get errors() { return errors; }, get busy() { return busy; },
    get cooldown() { return cooldown; }, get notices() { return notices; }, get stopped() { return stopped; }, get refreshing() { return refreshRunning; },
    get seenJobs() { return seenJobs; }, get seenInstances() { return seenInstances; }, get reconcileAdmissions() { return reconcileAdmissions; },
    get canWrite() { return writable(); },
    get canBuild() { return writable() && !!me?.capabilities.build; },
    bind(active: boolean, write: boolean) {
      if (enabled !== active || authority !== write) {
        // In-flight mutation receipts still belong to this owner when only the tab is hidden.
        if (authority !== write) authorityVersion++;
        enabled = active;
        authority = write;
        if (visible()) void refresh();
        else clearTimeout(timer);
      }
    },
    refresh, jobDetail, checkInstance,
    connection: (id: string) => read(`connection:${id}`, () => api.connection(id), value => { connections = { ...connections, [id]: value }; }, true),
    admit, mutate, removeJob,
    canRemoveJob: (row: HubImageJob) => writable() && !jobActive(row),
    actions: (row: HubRunInstance) => instanceActions(row, writable(), own.has(row.id)),
    actionLocked: (id: string) => !!(busy[id] || cooldown[id] || uncertainties[id]),
    dispose() { abort.abort(); clearTimeout(timer); },
  };
}
