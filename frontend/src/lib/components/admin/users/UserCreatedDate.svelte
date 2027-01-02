<script lang="ts">
  import type { DirectoryUser } from '$lib/types/adminDirectory';
  import { t } from '$lib/i18n/ns/admin-identity';
  import { formatDay, formatMoment } from '$lib/utils/userDirectory';

  let { user }: { user: Pick<DirectoryUser, 'created_at' | 'created_at_source' | 'created_after'> } = $props();
  // Anything but a creation record is spelled out next to the date, not only in a tooltip.
  const note = $derived.by(() => {
    if (!user.created_at) return '';
    if (user.created_at_source === 'first_activity') return t('userCreated.firstActivityNote');
    if (user.created_at_source !== 'observed') return '';
    return user.created_after
      ? t('userCreated.observedBetween', { after: formatMoment(user.created_after), before: formatMoment(user.created_at) })
      : t('userCreated.observedBefore', { before: formatMoment(user.created_at) });
  });
</script>

{#if user.created_at}
  <time datetime={user.created_at} title={formatMoment(user.created_at)}>{formatDay(user.created_at)}</time>
  {#if note}<span class="block text-xs text-ink-2">{note}</span>{/if}
{:else}
  <span>{t('userCreated.unknown')}</span>
{/if}
