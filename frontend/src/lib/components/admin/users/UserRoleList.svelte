<script lang="ts">
  import Pill from '$lib/components/ui/Pill.svelte';
  import type { DirectoryRole } from '$lib/types/adminDirectory';
  import { t } from '$lib/i18n/ns/admin-identity';

  let { roles, unchecked }: { roles: DirectoryRole[]; unchecked: boolean } = $props();
</script>

{#if roles.length}
  <ul class="flex min-w-0 flex-wrap gap-1">
    {#each roles as role (role.name)}
      <li class="min-w-0 max-w-full"><Pill class="max-w-full"><span class="min-w-0 whitespace-normal text-xs [overflow-wrap:anywhere]"
        >{role.name}{#if role.targets > 1}{' '}{t('userRoles.targets', { count: role.targets })}{/if}{#if role.direct && (role.group || role.inherited)}{' · '}{t('userRoles.direct')}{/if}{#if role.group}{' · '}{t('userRoles.group')}{/if}{#if role.inherited}{' · '}{t('userRoles.inherited')}{/if}</span
      ></Pill></li>
    {/each}
  </ul>
{/if}
{#if unchecked}
  <span class="text-xs text-[var(--color-state-warning-text)]">{t(roles.length ? 'userRoles.partial' : 'userRoles.unchecked')}</span>
{:else if !roles.length}
  <span class="text-xs text-ink-2">{t('userRoles.none')}</span>
{/if}
