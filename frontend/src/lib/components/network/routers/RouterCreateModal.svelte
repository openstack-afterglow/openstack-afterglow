<script lang="ts">
	import { t } from '$lib/i18n/ns/network-resources';
  import type { Network } from '$lib/types/networks';
  import { dialogFocus } from '$lib/utils/dialogFocus';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';

  let {
    open = $bindable(),
    externalNetworks,
    onCreate,
  }: {
    open: boolean;
    externalNetworks: Network[];
    onCreate: (form: { name: string; external_network_id: string }) => Promise<string | true>;
  } = $props();

  let form = $state({ name: '', external_network_id: '' });
  let creating = $state(false);
  let error = $state('');

  $effect(() => {
    if (!open) {
      form = { name: '', external_network_id: '' };
      error = '';
      creating = false;
    }
  });

  async function submit() {
    if (!form.name.trim()) return;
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
		use:dialogFocus={{ enabled: true, onEscape: () => (open = false) }} class="motion-fade fixed inset-0 bg-surface-scrim/60 flex items-center justify-center z-50" onclick={() => { open = false; }} role="dialog" aria-modal="true" tabindex="-1">
    <div data-tour="routers-create-form" class="motion-pop bg-surface-base border border-line-2 rounded-xl p-6 w-full max-w-md mx-4 shadow-[var(--shadow-restraint)]" onclick={(e) => e.stopPropagation()} role="none">
      <h2 class="text-lg font-semibold text-ink-0 mb-5">{t('router.create.title')}</h2>
      <div class="space-y-4">
        <div>
          <label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('router.create.name')}
            <input data-tour-name bind:value={form.name} type="text" placeholder="my-router" class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5" />
          </label>
        </div>
        <div>
          <label class="block text-xs text-ink-2 mb-1.5 uppercase tracking-wide">{t('router.create.externalNetwork')}
            <select bind:value={form.external_network_id} class="w-full bg-surface-sunken border border-line-2 rounded-lg px-3 py-2 text-ink-0 text-sm focus:outline-none focus:border-action-warm mt-1.5">
              <option value="">{t('router.create.noGateway')}</option>
              {#each externalNetworks as net}
                <option value={net.id}>{net.name || net.id.slice(0, 12)}</option>
              {/each}
            </select>
          </label>
        </div>
      </div>
      {#if error}<div class="mt-4 text-red-400 text-xs bg-red-900/20 border border-red-800 rounded px-3 py-2">{error}</div>{/if}
      <div class="flex justify-end gap-3 mt-6">
        <button onclick={() => { open = false; }} class="px-4 py-2 text-sm text-ink-2 hover:text-ink-0 transition-colors">{t('router.actions.cancel')}</button>
        <button data-tour="routers-create-submit" onclick={submit} disabled={creating} aria-busy={creating} class="inline-flex items-center gap-1.5 px-5 py-2 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 text-ink-0 text-sm font-medium rounded-lg transition-colors">{#if creating}<LoadingState variant="control" label="" />{/if}{creating ? t('router.create.creating') : t('router.create.submit')}</button>
      </div>
    </div>
  </div>
{/if}
