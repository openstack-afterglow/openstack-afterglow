<script lang="ts">
  import { Button, Field, TextInput } from '$lib/components/ui';
  import { t } from '$lib/i18n/ns/domain-auth';

  let { code = $bindable(''), disabled }: { code: string; disabled: boolean } = $props();
  const id = $props.id();
  let recovery = $state(false);
  let input = $state<HTMLInputElement | null>(null);
  $effect(() => { if (!disabled) input?.focus(); });
</script>

<Field for={id} label={t(recovery ? 'secondFactor.recoveryCode' : 'secondFactor.code')} required>
  <TextInput {id} bind:value={code} bind:element={input} inputmode={recovery ? 'text' : 'numeric'}
    autocomplete={recovery ? 'off' : 'one-time-code'} maxlength={recovery ? 64 : 6}
    spellcheck={false} {disabled} required />
</Field>
<Button variant="secondary" {disabled} onclick={() => { code = ''; recovery = !recovery; input?.focus(); }}>
  {t(recovery ? 'secondFactor.useCode' : 'secondFactor.useRecovery')}
</Button>
