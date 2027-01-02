<script lang="ts">
	import { tick } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import type { ProviderSignupTicket } from '$lib/api/errors';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Field from '$lib/components/ui/Field.svelte';
	import TextInput from '$lib/components/ui/TextInput.svelte';
	import LoadingState from '$lib/components/ui/LoadingState.svelte';
	import { t } from '$lib/i18n/ns/domain-auth';

	// Administrator-reviewed signup for a verified provider identity. The email and username are
	// display-only: the server takes them from the browser-bound ticket, never from this form.
	// Submitting creates a request for review and never signs the person in.
	let { ticket, loginPath }: { ticket: ProviderSignupTicket; loginPath: string } = $props();

	type MessageKey = Parameters<typeof t>[0];
	const SECRET_MIN = 12;
	const SECRET_MAX = 1024;
	const CODE_MINUTES = 10;
	const requestOptions = { suppressAuthRedirect: true, cache: 'no-store', replayOnUnauthorized: false } as const;
	const base = '/api/v1/auth/providers/signup';
	// After these the ticket can no longer be used; the person must start from sign-in again.
	const TERMINAL: Record<string, MessageKey> = {
		invalid_signup_ticket: 'providerSignup.error.expired',
		invalid_state: 'providerSignup.error.expired',
		signup_code_attempts_exceeded: 'providerSignup.error.attempts',
		signup_code_resend_limit: 'providerSignup.error.resendLimit',
		signup_email_not_allowed: 'providerSignup.error.notAllowed',
		signup_username_invalid: 'callback.signupUsernameInvalid',
		provider_changed: 'callback.providerChanged',
		provider_disabled: 'callback.providerDisabled',
		account_changed: 'callback.accountChanged',
		email_domain_not_allowed: 'callback.emailDomainNotAllowed',
	};
	const RETRYABLE: Record<string, MessageKey> = {
		signup_code_invalid: 'providerSignup.error.codeInvalid',
		signup_code_expired: 'providerSignup.error.codeExpired',
		signup_email_unverified: 'providerSignup.error.codeExpired',
		signup_code_cooldown: 'providerSignup.error.cooldown',
		signup_code_delivery_failed: 'providerSignup.error.delivery',
		smtp_not_configured: 'providerSignup.error.delivery',
		signup_password_invalid: 'providerSignup.error.secretInvalid',
		signup_password_mismatch: 'onboarding.passwordMismatch',
		signup_account_outcome_unknown: 'providerSignup.error.unknownOutcome',
	};

	let step = $state<'code' | 'secret' | 'done' | 'rejected' | 'closed'>('code');
	let codeSent = $state(false);
	let code = $state('');
	let secret = $state('');
	let confirm = $state('');
	let busy = $state<'send' | 'verify' | 'submit' | null>(null);
	let attempted = $state(false);
	let error = $state<MessageKey | null>(null);
	let codeInput = $state<HTMLInputElement | null>(null);
	let secretInput = $state<HTMLInputElement | null>(null);

	const codeError = $derived(attempted && step === 'code' && codeSent && !/^[0-9]{6}$/.test(code.trim()) ? t('providerSignup.codeHelp') : '');
	const secretError = $derived(
		step !== 'secret' ? ''
			: attempted && !secret ? t('onboarding.required')
				: secret && (secret.length < SECRET_MIN || secret.length > SECRET_MAX) && (attempted || confirm) ? t('onboarding.passwordTooShort')
					: '',
	);
	const confirmError = $derived(
		step !== 'secret' ? '' : confirm && confirm !== secret ? t('onboarding.passwordMismatch') : attempted && !confirm ? t('onboarding.required') : '',
	);

	function fail(cause: unknown) {
		const reason = cause instanceof ApiError ? cause.code ?? cause.message : '';
		if (reason === 'signup_approval_pending') { step = 'done'; error = null; return; }
		if (reason === 'signup_approval_rejected') { step = 'rejected'; error = null; return; }
		if (reason in TERMINAL) { step = 'closed'; error = TERMINAL[reason]; return; }
		if (reason === 'signup_email_unverified') { step = 'code'; codeSent = false; code = ''; }
		error = RETRYABLE[reason] ?? (cause instanceof ApiError && cause.status !== 0 && cause.status < 500 ? 'onboarding.failed' : 'onboarding.unavailable');
	}

	// Controls are disabled while a request runs; move focus only once they are usable again.
	async function focusStep() {
		await tick();
		if (step === 'secret') secretInput?.focus();
		else if (step === 'code' && codeSent) codeInput?.focus();
	}

	async function sendCode() {
		if (busy || step !== 'code') return;
		busy = 'send'; error = null; attempted = false;
		try {
			const result = await api.post<{ sent: boolean; verified: boolean }>(`${base}/code`, { signup_ticket: ticket.signup_ticket }, undefined, undefined, requestOptions);
			if (result.verified) step = 'secret';
			else { codeSent = true; code = ''; }
		} catch (cause) { fail(cause); } finally { busy = null; }
		await focusStep();
	}

	async function verifyCode(event: SubmitEvent) {
		event.preventDefault();
		if (busy || step !== 'code' || !codeSent) return;
		attempted = true;
		const value = code.trim();
		if (!/^[0-9]{6}$/.test(value)) { codeInput?.focus(); return; }
		busy = 'verify'; error = null;
		try {
			await api.post(`${base}/verify`, { signup_ticket: ticket.signup_ticket, code: value }, undefined, undefined, requestOptions);
			code = ''; attempted = false; step = 'secret';
		} catch (cause) { code = ''; fail(cause); } finally { busy = null; }
		await focusStep();
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy || step !== 'secret') return;
		attempted = true;
		if (secret.length < SECRET_MIN || secret.length > SECRET_MAX || confirm !== secret) { secretInput?.focus(); return; }
		// Only the ticket and the chosen secret are sent; the email is never accepted from here.
		const body = { signup_ticket: ticket.signup_ticket, password: secret, password_confirm: confirm };
		secret = ''; confirm = ''; attempted = false;
		busy = 'submit'; error = null;
		try {
			await api.post(base, body, undefined, undefined, { ...requestOptions, signal: AbortSignal.timeout(120_000) });
			step = 'done';
		} catch (cause) { fail(cause); } finally { busy = null; }
		await focusStep();
	}
</script>

<div class="auth-flow" data-testid="provider-signup" data-step={step}>
	{#if step === 'done'}
		<Alert tone="success" title={t('providerSignup.submittedTitle')}>{t('providerSignup.submitted', { email: ticket.email })}</Alert>
		<Button href={loginPath} class="w-full">{t('common.backToLogin')}</Button>
	{:else if step === 'rejected'}
		<Alert tone="warning" title={t('signup.approval.rejectedTitle')}>{t('signup.approval.providerRejected')}</Alert>
		<Button href={loginPath} class="w-full">{t('common.backToLogin')}</Button>
	{:else if step === 'closed'}
		{#if error}<Alert tone="danger">{t(error)}</Alert>{/if}
		<Button href={loginPath} class="w-full">{t('common.backToLogin')}</Button>
	{:else}
		<Alert tone="info">{t('providerSignup.description', { provider: ticket.provider_name || t('providerSignup.provider') })}</Alert>
		<dl class="auth-flow-fields text-sm">
			{#if ticket.provider_name}<div><dt class="text-ink-2">{t('providerSignup.provider')}</dt><dd class="text-ink-0 break-words">{ticket.provider_name}</dd></div>{/if}
			<div><dt class="text-ink-2">{t('entry.email')}</dt><dd class="text-ink-0 break-words">{ticket.email}</dd></div>
			<div><dt class="text-ink-2">{t('entry.username')}</dt><dd class="text-ink-0 break-words">{ticket.username}</dd></div>
		</dl>
		<p class="text-sm text-ink-2">{t('providerSignup.emailFixed')}</p>
		{#if error}<Alert tone="danger">{t(error)}</Alert>{/if}
		{#if step === 'code'}
			{#if codeSent}
				<Alert tone="info">{t('providerSignup.codeSent', { email: ticket.email, minutes: CODE_MINUTES })}</Alert>
				<form onsubmit={verifyCode} class="auth-flow" novalidate>
					<div class="auth-flow-fields">
						<Field for="provider-signup-code" label={t('providerSignup.code')} help={t('providerSignup.codeHelp')} error={codeError} required>
							<TextInput id="provider-signup-code" bind:value={code} bind:element={codeInput} inputmode="numeric" autocomplete="one-time-code" maxlength={6} pattern="[0-9]{'{6}'}" disabled={busy !== null} ariaInvalid={!!codeError} required />
						</Field>
					</div>
					<Button type="submit" disabled={busy !== null} ariaBusy={busy === 'verify'} class="w-full">{#if busy === 'verify'}<LoadingState variant="control" label={t('onboarding.processing')} />{:else}{t('providerSignup.verifyCode')}{/if}</Button>
				</form>
				<Button variant="secondary" class="w-full" onclick={sendCode} disabled={busy !== null} ariaBusy={busy === 'send'}>{#if busy === 'send'}<LoadingState variant="control" label={t('onboarding.processing')} />{:else}{t('providerSignup.resendCode')}{/if}</Button>
			{:else}
				<Button class="w-full" onclick={sendCode} disabled={busy !== null} ariaBusy={busy === 'send'}>{#if busy === 'send'}<LoadingState variant="control" label={t('onboarding.processing')} />{:else}{t('providerSignup.sendCode')}{/if}</Button>
			{/if}
		{:else}
			<Alert tone="success">{t('providerSignup.verified')}</Alert>
			<form onsubmit={submit} class="auth-flow" novalidate>
				<!-- Lets a credential manager store the new secret under the provider's username. -->
				<input class="sr-only" type="text" name="username" autocomplete="username" value={ticket.username} readonly tabindex="-1" aria-hidden="true" />
				<div class="auth-flow-fields">
					<Field for="provider-signup-secret" label={t('onboarding.password')} help={t('onboarding.passwordHelp')} error={secretError} required>
						<TextInput id="provider-signup-secret" bind:value={secret} bind:element={secretInput} type="password" autocomplete="new-password" maxlength={SECRET_MAX} disabled={busy !== null} ariaInvalid={!!secretError} required />
					</Field>
					<Field for="provider-signup-confirm" label={t('onboarding.passwordConfirm')} error={confirmError} required>
						<TextInput id="provider-signup-confirm" bind:value={confirm} type="password" autocomplete="new-password" maxlength={SECRET_MAX} disabled={busy !== null} ariaInvalid={!!confirmError} required />
					</Field>
				</div>
				<Button type="submit" disabled={busy !== null} ariaBusy={busy === 'submit'} class="w-full">{#if busy === 'submit'}<LoadingState variant="control" label={t('onboarding.processing')} />{:else}{t('providerSignup.submit')}{/if}</Button>
			</form>
		{/if}
		<div class="auth-flow-actions">
			<Button variant="secondary" href={loginPath} disabled={busy !== null} class="w-full">{t('common.backToLogin')}</Button>
		</div>
	{/if}
</div>

<style>
	.sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0; }
</style>
