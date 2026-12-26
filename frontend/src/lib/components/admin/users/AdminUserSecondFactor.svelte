<script lang="ts">
	import { onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { api } from '$lib/api/client';
	import { secondFactorCode, secondFactorMessage, secondFactorRequest, type SecondFactorStatus as Status } from '$lib/api/secondFactor';
	import { domainPath } from '$lib/api/domains';
	import { auth } from '$lib/stores/auth';
	import { confirmDialog } from '$lib/stores/confirm.svelte';
	import { t } from '$lib/i18n/ns/domain-auth';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import SecondFactorStatus from '$lib/components/auth/SecondFactorStatus.svelte';

	let { userId, domainId, owns, disabled = false }: { userId: string; domainId: string; owns: () => boolean; disabled?: boolean } = $props();
	let mounted = false;
	let status = $state.raw<Status>();
	let error = $state('');
	let success = $state(false);
	let busy = $state(false);
	const id = $props.id();
	const path = $derived(`/api/v1/admin/users/${encodeURIComponent(userId)}/second-factor`);
	const current = () => mounted && owns() && get(auth).isSystemAdmin;
	onMount(() => { mounted = true; void load(); return () => { mounted = false; }; });
	async function load() {
		if (!current()) return;
		error = '';
		try {
			const result = await api.get<Status>(path, get(auth).token ?? undefined, undefined, { ...secondFactorRequest, refresh: true });
			if (current()) status = result;
		} catch (cause) {
			if (current()) {
				status = undefined;
				if (secondFactorCode(cause) !== 'second_factor_disabled') error = secondFactorMessage(cause);
			}
		}
	}
	async function reset() {
		if (!current() || disabled || busy || userId === get(auth).userId) return;
		busy = true;
		try {
			if (!await confirmDialog(t('secondFactor.resetConfirm'), { confirmLabel: t('secondFactor.reset') })) return;
			if (!current() || disabled || userId === get(auth).userId) return;
			error = ''; success = false;
			await api.post(domainPath(`${path}/reset`, domainId), {}, get(auth).token ?? undefined, undefined, secondFactorRequest);
			if (!current()) return;
			success = true;
			await load();
		} catch (cause) {
			if (current()) {
				if (secondFactorCode(cause) === 'second_factor_disabled') status = undefined;
				else error = secondFactorMessage(cause);
			}
		} finally { if (mounted) busy = false; }
	}
</script>

{#if status || error || success}
	<section class="mt-5 pt-4 border-t border-line space-y-3" aria-labelledby={id} aria-busy={busy}>
		<h3 {id} class="text-sm font-medium text-ink-0">{t('secondFactor.title')}</h3>
		{#if success}<Alert tone="success">{t('secondFactor.resetDone')}</Alert>{/if}
		{#if error}<Alert tone="danger">{error}</Alert>{/if}
		{#if status}
			<SecondFactorStatus {status} />
			{#if userId !== $auth.userId && (status.state !== 'none' || status.stray_credentials > 0)}
				<Button variant="danger-outline" onclick={reset} disabled={disabled || busy || status.operator_rules}>{t('secondFactor.reset')}</Button>
			{/if}
		{:else if error}<Button variant="secondary" size="sm" onclick={load}>{t('common.retry')}</Button>{/if}
	</section>
{/if}
