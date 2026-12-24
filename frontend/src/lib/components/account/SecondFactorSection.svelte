<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { api, beginSecondFactorChange } from '$lib/api/client';
	import { auth, authReady, clearAuth, logoutInProgress, projectSwitching } from '$lib/stores/auth';
	import { sessionScopeKey } from '$lib/utils/authSession';
	import { profileSecondFactor as base, secondFactorRequest, secondFactorCode, secondFactorMessage, type SecondFactorStatus as Status, type SecondFactorSetup as Setup, type SecondFactorRecovery } from '$lib/api/secondFactor';
	import { t } from '$lib/i18n/ns/domain-auth';
	import Card from '$lib/components/ui/Card.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import SecondFactorStatus from '$lib/components/auth/SecondFactorStatus.svelte';
	import SecondFactorCode from '$lib/components/auth/SecondFactorCode.svelte';
	import SecondFactorSetup from '$lib/components/auth/SecondFactorSetup.svelte';
	import RecoveryCodes from '$lib/components/auth/RecoveryCodes.svelte';

	let status = $state.raw<Status>();
	let mode = $state<'status' | 'setup' | 'disable' | 'replace' | 'disabled'>('status');
	let codes = $state.raw<string[]>();
	let error = $state('');
	let busy = $state(false);
	let mounted = false;
	let owner = '';
	let revoked = false;
	let release: (() => void) | undefined;
	const id = $props.id();
	const owns = () => mounted && owner === sessionScopeKey(get(auth)) && !!get(auth).token
		&& get(authReady) && !get(logoutInProgress) && !get(projectSwitching);
	function endHold() { release?.(); release = undefined; }

	onMount(() => {
		mounted = true;
		const unsubscribe = authReady.subscribe(ready => {
			if (ready && !owner && get(auth).token) {
				owner = sessionScopeKey(get(auth)); void load();
			}
		});
		return () => {
			if (revoked && owns()) clearAuth({ broadcast: false });
			mounted = false; unsubscribe(); codes = undefined; endHold();
		};
	});
	async function load() {
		if (!owns()) return;
		error = '';
		try {
			const result = await api.get<Status>(base, get(auth).token ?? undefined, undefined, { ...secondFactorRequest, refresh: true });
			if (owns()) status = result;
		} catch (cause) {
			if (owns() && secondFactorCode(cause) !== 'second_factor_disabled') error = secondFactorMessage(cause);
		}
	}
	function post<T>(suffix: string, body: object) {
		return api.post<T>(`${base}/${suffix}`, body, get(auth).token ?? undefined, undefined, secondFactorRequest);
	}
	async function change<T>(suffix: string, code: string, revokes: boolean) {
		if (!owns()) throw new Error();
		const guard = beginSecondFactorChange();
		release = guard.release;
		try {
			await guard.settled;
			if (!owns()) throw new Error();
			const result = await post<T>(suffix, { code });
			if (!owns()) throw new Error();
			revoked = revokes;
			return result;
		} catch (cause) {
			endHold();
			throw cause;
		}
	}
	let resultHeading: HTMLHeadingElement | undefined = $state();
	async function verify(code: string) {
		if (busy) return;
		busy = true; error = '';
		try {
			if (mode === 'disable') {
				await change('disable', code, true);
				mode = 'disabled';
				await tick(); resultHeading?.focus();
			} else {
				const result = await change<SecondFactorRecovery>('recovery-codes', code, false);
				codes = result.recovery_codes;
			}
		} catch (cause) { if (mounted) error = secondFactorMessage(cause); }
		finally { if (mounted) busy = false; }
	}
	let actionGroup: HTMLDivElement | undefined = $state();
	async function cancel() { mode = 'status'; error = ''; await tick(); actionGroup?.querySelector('button')?.focus(); }
	function savedReplacement() { codes = undefined; endHold(); void cancel(); void load(); }
	async function loginAgain() {
		if (owns()) clearAuth({ broadcast: false });
		revoked = false;
		try { await goto('/login?reauthenticate=1', { replaceState: true }); }
		finally { endHold(); }
	}
</script>

{#if status || error || mode !== 'status'}
	<Card>
		<section aria-labelledby={id} class="factor-section space-y-3">
			<h2 {id} class="text-ink-0 font-semibold">{t('secondFactor.title')}</h2>
			{#if mode === 'setup'}
				<SecondFactorSetup autoStart begin={() => post<Setup>('enrolment', {})} confirm={(code) => change<SecondFactorRecovery>('enrolment/confirm', code, true)}
					oncancel={cancel} onsaved={loginAgain} />
			{:else if mode === 'disabled'}
				<h3 bind:this={resultHeading} tabindex="-1">{t('secondFactor.disabled')}</h3>
				<Button onclick={loginAgain}>{t('common.backToLogin')}</Button>
			{:else if codes}
				<RecoveryCodes {codes} onsaved={savedReplacement} />
			{:else if mode === 'disable' || mode === 'replace'}
				{#if mode === 'replace'}<Alert tone="warning">{t('secondFactor.regenerateHelp')}</Alert>{/if}
				<SecondFactorCode onverify={verify} oncancel={cancel} {busy} {error} submitLabel={t(mode === 'disable' ? 'secondFactor.disable' : 'secondFactor.regenerate')} />
			{:else if status}
				<SecondFactorStatus {status} />
				<div class="flex flex-wrap gap-2" bind:this={actionGroup}>
					{#if status.state === 'active'}
						<Button variant="secondary" onclick={() => { mode = 'replace'; }}>{t('secondFactor.regenerate')}</Button>
						{#if !status.required}<Button variant="danger-outline" disabled={status.operator_rules} onclick={() => { mode = 'disable'; }}>{t('secondFactor.disable')}</Button>{/if}
					{:else}
						<Button disabled={!status.ready || status.operator_rules} onclick={() => { mode = 'setup'; }}>{t('secondFactor.setup')}</Button>
					{/if}
				</div>
			{:else if error}
				<Alert tone="danger">{error}</Alert>
				<Button variant="secondary" onclick={load}>{t('common.retry')}</Button>
			{/if}
		</section>
	</Card>
{/if}

<style>
	.factor-section :global(.auth-flow) { display: grid; gap: 0.75rem; min-width: 0; }
	.factor-section :global(.auth-flow-actions) { display: flex; flex-wrap: wrap; gap: 0.5rem; }
</style>
