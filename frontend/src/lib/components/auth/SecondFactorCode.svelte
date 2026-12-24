<script lang="ts">
	import { onMount, tick } from 'svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import { t } from '$lib/i18n/ns/domain-auth';

	let { onverify, oncancel, error = '', busy = false, allowRecovery = true, submitLabel, cancelLabel }: {
		onverify: (code: string) => void | Promise<void>;
		oncancel?: () => void;
		error?: string;
		busy?: boolean;
		allowRecovery?: boolean;
		submitLabel?: string;
		cancelLabel?: string;
	} = $props();
	const id = $props.id();
	let code = $state('');
	let recovery = $state(false);
	let invalid = $state(false);
	let input = $state<HTMLInputElement | null>(null);
	onMount(() => { input?.focus(); return () => { code = ''; }; });

	async function toggle() {
		code = ''; invalid = false; recovery = !recovery;
		await tick(); input?.focus();
	}
	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		const value = code.trim();
		invalid = recovery ? value.length < 6 || value.length > 64 : !/^[0-9]{6}$/.test(value);
		if (invalid) { input?.focus(); return; }
		code = '';
		await onverify(value);
		await tick(); input?.focus();
	}
</script>

<form class="auth-flow" onsubmit={submit} novalidate>
	{#if error}<Alert tone="danger">{error}</Alert>{/if}
	<Field for={id} label={t(recovery ? 'secondFactor.recoveryCode' : 'secondFactor.code')}
		error={invalid ? t(recovery ? 'secondFactor.formatRecovery' : 'secondFactor.formatCode') : undefined} required>
		<TextInput {id} bind:value={code} bind:element={input} inputmode={recovery ? 'text' : 'numeric'}
			autocomplete={recovery ? 'off' : 'one-time-code'} spellcheck={false} maxlength={recovery ? 64 : 6}
			ariaInvalid={invalid} disabled={busy} required />
	</Field>
	<Button type="submit" ariaBusy={busy} disabled={busy}>{submitLabel ?? t('secondFactor.verify')}</Button>
	<div class="auth-flow-actions">
		{#if allowRecovery}<Button variant="secondary" onclick={toggle} disabled={busy}>{t(recovery ? 'secondFactor.useCode' : 'secondFactor.useRecovery')}</Button>{/if}
		{#if oncancel}<Button variant="ghost" onclick={oncancel} disabled={busy}>{cancelLabel ?? t('select.cancel')}</Button>{/if}
	</div>
</form>
