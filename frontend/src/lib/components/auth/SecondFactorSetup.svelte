<script lang="ts">
	import { onMount, tick } from 'svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { secondFactorCode, secondFactorMessage, type SecondFactorSetup, type SecondFactorRecovery } from '$lib/api/secondFactor';
	import { t } from '$lib/i18n/ns/domain-auth';
	import RecoveryCodes from './RecoveryCodes.svelte';
	import SecondFactorCode from './SecondFactorCode.svelte';
	import { secondFactorQr } from './secondFactorQr';

	let { begin, confirm, oncancel, onsaved, onconfirmed, forced = false, autoStart = false }: {
		begin: () => Promise<SecondFactorSetup>;
		confirm: (code: string) => Promise<SecondFactorRecovery>;
		oncancel: () => void;
		onsaved: () => void;
		onconfirmed?: () => void;
		forced?: boolean;
		autoStart?: boolean;
	} = $props();
	let setup = $state.raw<SecondFactorSetup>();
	let codes = $state.raw<string[]>();
	let busy = $state(false);
	let error = $state('');
	let closed = $state(false);
	let active = false;
	let controls = $state<HTMLDivElement>();
	function focusControls() { controls?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus(); }
	onMount(() => {
		active = true; focusControls();
		if (autoStart) void start();
		return () => { active = false; setup = undefined; codes = undefined; };
	});
	const qr = $derived.by(() => {
		try { return setup && secondFactorQr(setup.otpauth_uri); }
		catch { return undefined; } // The manual key remains usable if the QR cannot be rendered.
	});
	function fail(cause: unknown) {
		error = secondFactorMessage(cause);
		const code = secondFactorCode(cause);
		if (code === 'second_factor_ticket_invalid' || (forced && code === 'second_factor_limited')) { closed = true; setup = undefined; }
		if (code === 'second_factor_setup_expired') setup = undefined;
	}
	async function start() {
		if (busy || closed) return;
		busy = true; error = '';
		try { const result = await begin(); if (active) setup = result; }
		catch (cause) { if (active) fail(cause); }
		finally { if (active) busy = false; }
		if (!setup && !codes) { await tick(); if (active) focusControls(); }
	}
	async function verify(code: string) {
		if (busy || !setup) return;
		busy = true; error = '';
		try {
			const result = await confirm(code);
			if (!active) return;
			setup = undefined; codes = result.recovery_codes; onconfirmed?.();
		} catch (cause) { if (active) fail(cause); }
		finally { if (active) busy = false; }
		if (!setup && !codes) { await tick(); if (active) focusControls(); }
	}
	function saved() { codes = undefined; onsaved(); }
</script>

{#if codes}
	<RecoveryCodes {codes} onsaved={saved} signInAgain />
{:else}
	<div class="auth-flow" bind:this={controls}>
		{#if forced}<Alert tone="info">{t('secondFactor.required')}</Alert>{/if}
		{#if setup}
			<p>{t('secondFactor.scan')}</p>
			{#if qr}
				<svg role="img" aria-label={t('secondFactor.qr')} viewBox={`0 0 ${qr.size} ${qr.size}`} width="232" height="232" class="max-w-full h-auto" shape-rendering="crispEdges">
					<rect width={qr.size} height={qr.size} fill="white" />
					<path d={qr.path} fill="black" />
				</svg>
			{/if}
			<p>{t('secondFactor.manualKey')} <code class="break-all select-all">{setup.secret}</code></p>
			<SecondFactorCode onverify={verify} {oncancel} cancelLabel={forced ? t('common.backToLogin') : undefined} {busy} {error} allowRecovery={false} />
		{:else}
			{#if error}<Alert tone="danger">{error}</Alert>{/if}
			{#if !closed}<Button onclick={start} ariaBusy={busy} disabled={busy}>{t('secondFactor.setup')}</Button>{/if}
			<Button variant="secondary" onclick={oncancel} disabled={busy}>{t(forced ? 'common.backToLogin' : 'select.cancel')}</Button>
		{/if}
	</div>
{/if}
