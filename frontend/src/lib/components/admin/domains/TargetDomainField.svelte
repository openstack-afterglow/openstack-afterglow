<script lang="ts">
  import Alert from '$lib/components/ui/Alert.svelte';
  import Field from '$lib/components/ui/Field.svelte';
  import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
  import type { DirectoryDomain } from '$lib/types/adminDirectory';
  import { t } from '$lib/i18n/ns/admin-identity';

  /** Asks a create dialog's one question the cross-domain table cannot answer: which domain. */
  let { id, value = $bindable(''), domains, help, disabled = false }: { id: string; value?: string; domains: DirectoryDomain[]; help: string; disabled?: boolean } = $props();
</script>

<Field for={id} label={t('directory.targetDomain')} {help} required>
  <SearchSelect {id} {value} options={domains.map((domain) => ({ value: domain.id, label: domain.name, description: domain.id }))} {disabled} placeholder={t('directory.chooseDomain')} ariaLabel={t('directory.targetDomain')} onchange={(next) => { value = next; }} />
</Field>
{#if !domains.length}<Alert tone="warning">{t('directory.noTargetDomain')}</Alert>{/if}
