<script lang="ts">
	import { onMount } from 'svelte';
	import Alert from '$lib/components/ui/Alert.svelte';
	import Button from '$lib/components/ui/Button.svelte';
	import { t } from '$lib/i18n/ns/domain-auth';
	let { codes, onsaved, signInAgain = false }: { codes: string[]; onsaved: () => void; signInAgain?: boolean } = $props();
	let heading = $state<HTMLHeadingElement>();
	let copied = $state<boolean | null>(null);
	let active = false;
	onMount(() => { active = true; heading?.focus(); return () => { active = false; }; });
	const text = () => codes.join('\n') + '\n';
	async function copy() {
		try { await navigator.clipboard.writeText(text()); if (active) copied = true; }
		catch { if (active) copied = false; }
	}
	function download() {
		const url = URL.createObjectURL(new Blob([text()], { type: 'text/plain;charset=utf-8' }));
		const link = document.createElement('a');
		link.href = url; link.download = 'recovery-codes.txt'; link.click();
		setTimeout(() => URL.revokeObjectURL(url), 1000);
	}
</script>

<div class="auth-flow">
	<h2 bind:this={heading} tabindex="-1">{t('secondFactor.recoveryTitle')}</h2>
	<Alert tone="warning">{t('secondFactor.recoveryHelp')} {#if signInAgain}{t('secondFactor.signInAgain')}{/if}</Alert>
	<ul class="grid grid-cols-1 gap-1 sm:grid-cols-2" role="list">
		{#each codes as code (code)}<li class="break-all"><code>{code}</code></li>{/each}
	</ul>
	<div class="auth-flow-actions">
		<Button variant="secondary" onclick={copy}>{t('secondFactor.copy')}</Button>
		<Button variant="secondary" onclick={download}>{t('secondFactor.download')}</Button>
	</div>
	{#if copied !== null}<p role="status">{t(copied ? 'secondFactor.copied' : 'secondFactor.copyFailed')}</p>{/if}
	<Button onclick={onsaved}>{t('secondFactor.saved')}</Button>
</div>
