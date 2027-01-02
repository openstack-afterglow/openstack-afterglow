<script lang="ts">
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import DateTimePicker from '$lib/components/ui/DateTimePicker.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import SelectInput from '$lib/components/ui/SelectInput.svelte';
	import TextareaInput from '$lib/components/ui/TextareaInput.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import AccountSecondFactorField from './AccountSecondFactorField.svelte';
	import { t } from '$lib/i18n/ns/account';
	import type { ApiAccessController } from '$lib/stores/apiAccessController.svelte';
	import { startLogout } from '$lib/utils/logout';

	let { ctrl }: { ctrl: ApiAccessController } = $props();
	const uid = $props.id();
	const METHODS = ['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE'];
	const LIFETIMES = ['30', '90', '180', '365'] as const;
	const roles = $derived(ctrl.options?.context?.roles ?? []);
	const roleName = (id: string) => roles.find(role => role.id === id)?.name || id;
	const application = $derived(ctrl.creating === 'application');

	function submit(event: SubmitEvent) { event.preventDefault(); void ctrl.submit(); }
</script>

<form class="space-y-4" onsubmit={submit} autocomplete="off" data-tour={application ? 'api-access-form' : undefined}>
	<Field for={`${uid}-name`} label={t('keypairs.name')} help={t('apiAccess.form.nameHelp')} required>
		<TextInput id={`${uid}-name`} dataTourName="" bind:value={ctrl.draft.name} maxlength={100} disabled={ctrl.busy} required />
	</Field>
	{#if application}
		<Field for={`${uid}-description`} label={t('apiAccess.form.description')}>
			<TextareaInput id={`${uid}-description`} rows={2} bind:value={ctrl.draft.description} disabled={ctrl.busy} />
		</Field>
		<fieldset class="space-y-1">
			<legend class="mb-1 text-sm text-ink-1">{t('apiAccess.roles')}</legend>
			<p class="text-xs text-ink-2">{t('apiAccess.form.rolesHelp')}</p>
			{#each roles as role (role.id)}
				<label class="flex min-h-11 items-center gap-2 text-sm">
					<input type="checkbox" value={role.id} bind:group={ctrl.draft.role_ids} disabled={ctrl.busy} />
					<span class="break-words">{role.name || role.id}{#if role.implies?.length} <span class="text-ink-2">{t('apiAccess.implies', { roles: role.implies.map(roleName).join(', ') })}</span>{/if}</span>
				</label>
			{/each}
		</fieldset>
		<Field for={`${uid}-lifetime`} label={t('apiAccess.expiry')}>
			<SelectInput id={`${uid}-lifetime`} bind:value={ctrl.draft.lifetime} disabled={ctrl.busy}>
				{#each LIFETIMES as days (days)}<option value={days}>{t('apiAccess.form.days', { days })}</option>{/each}
				<option value="date">{t('apiAccess.form.date')}</option>
				<option value="never">{t('apiAccess.neverExpires')}</option>
			</SelectInput>
		</Field>
		{#if ctrl.draft.lifetime === 'date'}
			<Field for={`${uid}-date`} label={t('apiAccess.form.dateLabel')} required>
				<DateTimePicker id={`${uid}-date`} value={ctrl.draft.date} onchange={value => ctrl.draft.date = value} ariaLabel={t('apiAccess.form.dateLabel')} disabled={ctrl.busy} />
			</Field>
		{:else if ctrl.draft.lifetime === 'never'}
			<Alert tone="warning">{t('apiAccess.form.neverWarning')}</Alert>
		{/if}
		<details class="rounded-md border border-line-2 px-3 py-2">
			<summary class="min-h-11 cursor-pointer content-center text-sm text-ink-1">{t('apiAccess.form.more')}</summary>
			<div class="space-y-4 pb-2">
				<label class="flex min-h-11 items-center gap-2 text-sm">
					<input type="checkbox" bind:checked={ctrl.draft.unrestricted} disabled={ctrl.busy} />
					<span>{t('apiAccess.form.unrestricted')}</span>
				</label>
				{#if ctrl.draft.unrestricted}
					<Alert tone="danger">{t('apiAccess.form.unrestrictedWarning')}</Alert>
				{:else}
					<fieldset class="space-y-3">
						<legend class="mb-1 text-sm text-ink-1">{t('apiAccess.form.rules')}</legend>
						<p class="text-xs text-ink-2">{t('apiAccess.form.rulesHelp')}</p>
						{#each ctrl.draft.rules as rule, index (rule)}
							<div class="grid grid-cols-2 gap-2 border-t border-line-2 pt-3">
								<Field for={`${uid}-service-${index}`} label={t('apiAccess.form.service')}>
									<SelectInput id={`${uid}-service-${index}`} bind:value={rule.service} disabled={ctrl.busy}>
										<option value=""></option>
										{#each ctrl.options?.services ?? [] as service (service)}<option value={service}>{service}</option>{/each}
									</SelectInput>
								</Field>
								<Field for={`${uid}-method-${index}`} label={t('apiAccess.form.method')}>
									<SelectInput id={`${uid}-method-${index}`} bind:value={rule.method} disabled={ctrl.busy}>
										{#each METHODS as method (method)}<option value={method}>{method}</option>{/each}
									</SelectInput>
								</Field>
								<Field for={`${uid}-path-${index}`} label={t('apiAccess.form.path')} class="col-span-2">
									<TextInput id={`${uid}-path-${index}`} bind:value={rule.path} maxlength={128} placeholder="/v2.1/servers" spellcheck={false} disabled={ctrl.busy} />
								</Field>
								<Button variant="ghost" size="sm" class="col-span-2 justify-self-end" disabled={ctrl.busy} onclick={() => ctrl.draft.rules = ctrl.draft.rules.filter(item => item !== rule)}>{t('apiAccess.form.removeRule', { number: index + 1 })}</Button>
							</div>
						{/each}
						<Button variant="secondary" size="sm" disabled={ctrl.busy || ctrl.draft.rules.length >= (ctrl.options?.limits.access_rules ?? 0)} onclick={() => ctrl.draft.rules.push({ service: '', method: 'GET', path: '' })}>{t('apiAccess.form.addRule')}</Button>
					</fieldset>
				{/if}
			</div>
		</details>
	{:else}
		<Alert tone="warning">{t('apiAccess.key.help')}</Alert>
	{/if}

	{#if ctrl.proof === 'sign_in'}
		<Alert tone="warning" title={t('apiAccess.proof.title')}>{t('apiAccess.proof.signIn')}
			{#snippet actions()}<Button variant="secondary" size="sm" onclick={() => void startLogout()}>{t('apiAccess.proof.signOut')}</Button>{/snippet}
		</Alert>
	{:else if ctrl.proof !== 'none'}
		<fieldset class="space-y-3 border-t border-line-2 pt-4">
			<legend class="sr-only">{t('apiAccess.proof.title')}</legend>
			<p class="text-sm text-ink-1">{t('apiAccess.proof.help')}</p>
			<Field for={`${uid}-password`} label={t('apiAccess.proof.password')} required>
				<TextInput id={`${uid}-password`} type="password" bind:value={ctrl.draft.password} autocomplete="current-password" disabled={ctrl.busy} required />
			</Field>
			{#if ctrl.proof === 'code'}<AccountSecondFactorField bind:code={ctrl.draft.code} disabled={ctrl.busy} />{/if}
		</fieldset>
	{/if}
	{#if ctrl.formError}<Alert>{ctrl.formError}</Alert>{/if}
	<div class="flex flex-wrap justify-end gap-3">
		<Button variant="secondary" disabled={ctrl.busy} onclick={ctrl.close}>{t('keypairs.cancel')}</Button>
		<Button type="submit" disabled={ctrl.busy || ctrl.proof === 'sign_in'} dataTour={application ? 'api-access-submit' : undefined}>
			{#if ctrl.busy}<LoadingState variant="control" label={t('apiAccess.form.busy')} />{:else}{t('apiAccess.form.submit')}{/if}
		</Button>
	</div>
</form>
