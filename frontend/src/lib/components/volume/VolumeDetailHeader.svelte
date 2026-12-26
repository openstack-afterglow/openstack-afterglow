<script lang="ts">
  import { t } from '$lib/i18n/ns/volume';
  import { useVolumeDetailController } from '$lib/stores/volumeDetailController.svelte';
  import DetailHeader from '$lib/components/ui/DetailHeader.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import AutoRefreshControl from '$lib/components/AutoRefreshControl.svelte';
  import type { AutoRefreshController } from '$lib/utils/autoRefresh.svelte';

  interface Props {
    ar: AutoRefreshController;
  }
  let { ar = $bindable() }: Props = $props();

  const s = useVolumeDetailController();
</script>

<DetailHeader
  title={s.volume ? s.volume.name || s.volume.id : t('detailHeader.title')}
  subtitle={s.volume?.name ? s.volume.id : undefined}
  status={s.volume?.status ?? null}
  statusKind="volume"
>
  {#snippet actions()}
    <div class="flex min-w-0 flex-col items-end gap-2">
    {#if s.volume}<Button onclick={() => s.openRenameModal()} size="sm" variant="secondary">{t('volumeActions.rename')}</Button>{/if}
    <AutoRefreshControl
      bind:active={ar.active}
      bind:intervalSeconds={ar.intervalSeconds}
      intervalOptions={ar.intervalOptions}
      refreshing={s.loading}
      onManualRefresh={ar.refresh}
    />
    </div>
    <!-- 닫기는 SlidePanel(`[data-slide-panel-close]`) 또는 전체 화면 라우트의 목록 링크가 제공한다 -->
  {/snippet}
</DetailHeader>
