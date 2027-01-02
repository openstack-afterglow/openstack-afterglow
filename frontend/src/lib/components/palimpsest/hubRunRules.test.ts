import { expect, it, vi } from 'vitest';
import type { HubRunInstance } from '$lib/api/palimpsestHubRun';
import { actionObserved, admissionJournal, instanceActions, minimumBoot, observeInstance } from './hubRunRules';

const preparing: HubRunInstance = {
  id: 'vm', request_id: 'request', name: 'vm', lifecycle: 'dev', status: 'booting', provider_phase: 'volume_preparing',
  boot_volume_id: 'volume', server_create_attempted: false, layer_digests: [], writable_gib: 8, created_at: '', updated_at: '',
};
const ready = { ...preparing, status: 'ready', provider_phase: 'server_attempted', server_create_attempted: true, server_id: 'server' };

it('matches console action state, exact advance bindings, and known creator-only renewal', () => {
  expect(instanceActions(ready, false, true)).toEqual([]);
  expect(instanceActions(preparing, true, false)).toEqual(['delete']);
  const volumeReady = { ...preparing, provider_phase: 'volume_ready' };
  expect(instanceActions(volumeReady, true, false)).toEqual(['start', 'delete']);
  expect(instanceActions({ ...volumeReady, request_id: '' }, true, false)).not.toContain('start');
  expect(instanceActions({ ...volumeReady, server_create_attempted: true }, true, false)).not.toContain('start');
  expect(instanceActions(ready, true, true)).toEqual(['stop', 'renew', 'delete']);
  expect(instanceActions(ready, true, false)).toEqual(['stop', 'delete']);
  expect(instanceActions({ ...ready, status: 'stopped' }, true, false)).toEqual(['resume', 'delete']);
  expect(instanceActions({ ...ready, status: 'shelved' }, true, false)).toEqual(['resume', 'delete']);
  expect(instanceActions({ ...ready, lifecycle: 'service', status: 'stopped' }, true, true)).toEqual(['delete']);
  const pendingDelete = { ...ready, status: 'deleting', server_id: null, provider_phase: 'delete_volume_pending' };
  expect(instanceActions(pendingDelete, true, false)).toEqual([]);
  expect(instanceActions({ ...pendingDelete, provider_phase: 'delete_volume_ready' }, true, false)).toEqual(['removeVolume']);
  expect(instanceActions({ ...pendingDelete, status: 'deleted' }, true, true)).toEqual([]);
});

it('reads unresolved provider effects without inferring settlement from a normal row', () => {
  expect(observeInstance(preparing)).toBe(true);
  expect(observeInstance({ ...preparing, provider_phase: 'volume_ready' })).toBe(false);
  expect(observeInstance({ ...ready, status: 'uncertain' })).toBe(true);
  expect(observeInstance({ ...ready, status: 'deleting', provider_phase: 'delete_volume_ready' })).toBe(false);
  expect(observeInstance(ready)).toBe(false);
  expect(actionObserved('stop', ready)).toBe(false);
  expect(actionObserved('stop', { ...ready, status: 'stopped' })).toBe(true);
  expect(actionObserved('renew', ready)).toBe(false);
});

it('uses the larger of image metadata, file size and writable space plus one', () => {
  expect(minimumBoot(undefined, 8)).toBe(9);
  const image = { id: 'base', name: 'base', disk_format: 'raw', min_disk_gib: 12, size_bytes: 1 };
  expect(minimumBoot(image, 8)).toBe(12);
  expect(minimumBoot({ ...image, size_bytes: 13 * 1024 ** 3 + 1 }, 8)).toBe(14);
  expect(minimumBoot(image, 14)).toBe(15);
});

it('reuses UUID only for exact pending intent, preserves order and rotates after confirmation', () => {
  const uuid = vi.fn().mockReturnValueOnce('admission-1').mockReturnValueOnce('admission-2').mockReturnValueOnce('admission-3');
  const journal = admissionJournal<{ layer_digests: string[] }>(uuid);
  const original = { layer_digests: ['bottom', 'top'] };
  const first = journal.prepare(original);
  original.layer_digests.reverse();
  expect(first.intent.layer_digests).toEqual(['bottom', 'top']);
  expect(journal.prepare(original).id).toBe('admission-2');
  expect(journal.prepare({ layer_digests: ['bottom', 'top'] })).toBe(first);
  expect(journal.confirm('admission-1')).toBe(true);
  expect(journal.prepare({ layer_digests: ['bottom', 'top'] }).id).toBe('admission-3');
  expect(uuid).toHaveBeenCalledTimes(3);
});
