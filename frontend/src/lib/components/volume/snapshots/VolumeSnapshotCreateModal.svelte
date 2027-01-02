<script lang="ts">
  import type { Volume } from '$lib/types/volume';
  import { formatStorage } from '$lib/utils/format';
  import { dialogFocus } from '$lib/utils/dialogFocus';
  import { t } from '$lib/i18n/ns/volume';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import { Alert, Button } from '$lib/components/ui';

  let {
    open = $bindable(),
    volumes,
    initialVolumeId = '',
    onCreate,
  }: {
    open: boolean;
    volumes: Volume[];
    initialVolumeId?: string;
    onCreate: (form: { volume_id: string; name: string; description: string; force: boolean }) => Promise<string | true>;
  } = $props();

  let form = $state({ volume_id: '', name: '', description: '', force: false });
  let creating = $state(false);
  let error = $state('');

  $effect(() => {
    if (!open) {
      form = { volume_id: '', name: '', description: '', force: false };
      error = '';
      creating = false;
    } else if (volumes.length > 0 && !form.volume_id) {
      form.volume_id = initialVolumeId || volumes[0].id;
    }
  });

  async function submit() {
    if (!form.volume_id || !form.name.trim()) return;
    creating = true;
    error = '';
    const result = await onCreate({ ...form });
    creating = false;
    if (result === true) open = false;
    else error = result;
  }
</script>

{#if open}
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }} class="motion-fade fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50" onclick={() => { open = false; error = ''; }} role="dialog" aria-modal="true" tabindex="-1">
    <div data-tour="volume-snapshots-create-form" class="motion-pop bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]" onclick={(e) => e.stopPropagation()} role="none">
      <h2 class="text-lg font-semibold text-ink-0 mb-5">{t('snapshotCreateModal.title')}</h2>
      <div class="space-y-4">
        <Alert tone="info"><p>{t('snapshotGroups.methodHelp')}</p><a class="inline-flex min-h-11 items-center text-warm-text underline" href={`/dashboard/volumes/backups?volume=${encodeURIComponent(form.volume_id)}`}>{t('snapshotGroups.fullBackup')}</a></Alert>
        <div>
          <label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('snapshotCreateModal.volumeLabel')}
            <select bind:value={form.volume_id} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5">
              <option value="">{t('snapshotCreateModal.volumePlaceholder')}</option>
              {#each volumes as vol}
                <option value={vol.id}>{t('snapshotCreateModal.volumeOption', { name: vol.name || vol.id.slice(0, 8), size: formatStorage(vol.size) })}</option>
              {/each}
            </select>
          </label>
        </div>
        <div>
          <label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('snapshotCreateModal.nameLabel')}
            <input data-tour-name bind:value={form.name} type="text" placeholder={t('snapshotCreateModal.namePlaceholder')} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
          </label>
        </div>
        <div>
          <label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('snapshotCreateModal.descriptionLabel')}
            <input bind:value={form.description} type="text" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
          </label>
        </div>
        <div class="flex items-center gap-2">
          <input type="checkbox" id="force" bind:checked={form.force} class="rounded border-line-2" />
          <label for="force" class="text-sm text-ink-2">{t('snapshotCreateModal.forceLabel')}</label>
        </div>
      </div>
      {#if error}<Alert tone="danger" class="mt-4">{error}</Alert>{/if}
      {#if creating}<LoadingState variant="inline" label={t('snapshotCreateModal.title')} class="mt-4" />{/if}
      <div class="flex justify-end gap-3 mt-6">
        <button onclick={() => { open = false; error = ''; }} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors">{t('snapshotCreateModal.cancel')}</button>
        <Button onclick={submit} disabled={creating} ariaBusy={creating} dataTour="volume-snapshots-create-submit">{#if creating}<LoadingState variant="control" label="" />{t('snapshotCreateModal.creating')}{:else}{t('snapshotCreateModal.create')}{/if}</Button>
      </div>
    </div>
  </div>
{/if}
