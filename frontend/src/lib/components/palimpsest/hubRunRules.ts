import type { HubImageJob, HubInstanceOptions, HubRunAction, HubRunInstance } from '$lib/api/palimpsestHubRun';

export function instanceActions(row: HubRunInstance, writable: boolean, ownAdmission: boolean): HubRunAction[] {
  if (!writable || row.status === 'deleted') return [];
  const actions: HubRunAction[] = [];
  if (row.provider_phase === 'volume_ready' && row.server_create_attempted === false && row.boot_volume_id && row.request_id) actions.push('start');
  if (row.provider_phase === 'delete_volume_ready' && row.boot_volume_id && row.request_id) actions.push('removeVolume');
  if (row.server_id && ['ready', 'error', 'booting', 'resumed'].includes(row.status)) actions.push('stop');
  if (row.server_id && row.lifecycle === 'dev' && ['shelved', 'stopped'].includes(row.status)) actions.push('resume');
  if (ownAdmission && row.lifecycle === 'dev' && !['deleting', 'uncertain'].includes(row.status)) actions.push('renew');
  if (row.status !== 'deleting') actions.push('delete');
  return actions;
}

export function observeInstance(row: HubRunInstance): boolean {
  if (row.status === 'uncertain' || row.provider_phase === 'uncertain') return true;
  if (row.provider_phase === 'delete_volume_ready' || (row.provider_phase === 'volume_ready' && row.server_create_attempted === false)) return false;
  return ['preparing', 'booting', 'stopping', 'deleting', 'resumed'].includes(row.status);
}

export function actionObserved(action: HubRunAction, row: HubRunInstance): boolean {
  switch (action) {
    case 'start': return row.server_create_attempted || !!row.server_id;
    case 'removeVolume': return row.status === 'deleted';
    case 'stop': return ['stopping', 'stopped', 'deleting', 'deleted'].includes(row.status);
    case 'resume': return ['resumed', 'ready', 'deleting', 'deleted'].includes(row.status)
      || (row.status === 'error' && row.error_code === 'resume_state_missing');
    case 'delete': return row.status === 'deleting' || row.status === 'deleted';
    case 'renew': return row.status === 'deleted'; // GET does not project the expiry receipt.
  }
}

export function runnableJob(job: HubImageJob): boolean {
  return job.status === 'complete' && !!job.output_digests?.length && !job.devcontainer;
}

export function minimumBoot(image: HubInstanceOptions['images'][number] | undefined, writable: number): number {
  return Math.max(2, writable + 1, image?.min_disk_gib ?? 0, Math.ceil((image?.size_bytes ?? 0) / 1024 ** 3));
}

/** One UUID and immutable descriptor per unconfirmed intent. Volatile and owner-scoped. */
export function admissionJournal<T extends object>(uuid: () => string = () => crypto.randomUUID()) {
  const attempts = new Map<string, { id: string; intent: T }>();
  return {
    prepare(intent: T) {
      const key = JSON.stringify(intent);
      let attempt = attempts.get(key);
      if (!attempt) {
        attempt = { id: uuid(), intent: JSON.parse(key) as T };
        attempts.set(key, attempt);
      }
      return attempt;
    },
    confirm(id: string) {
      for (const [key, attempt] of attempts) {
        if (attempt.id === id) { attempts.delete(key); return true; }
      }
      return false;
    },
  };
}
