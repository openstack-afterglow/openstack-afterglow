<script lang="ts">
	import ResourceQuantityInput from '$lib/components/ui/ResourceQuantityInput.svelte';
	import { t } from '$lib/i18n/ns/vm-wizard';

	/** The vCPU and memory controls of the flavor composer. Memory is shown in GiB and reported in MiB. */
	interface Props {
		id: string;
		vcpus: number;
		ramMb: number;
		choices: { vcpus: number[]; ram_mb: number[] } | null;
		/** The size in use: kept and accepted even when it could not be composed. */
		current?: { vcpus: number; ram_mb: number };
		disabled?: boolean;
		cpuInvalid?: boolean;
		ramInvalid?: boolean;
		cpuReason?: string;
		ramReason?: string;
		stepReason?: string;
		cpuPending?: boolean;
		ramPending?: boolean;
		resetKey: unknown;
		onvcpus: (value: number) => void;
		onram: (value: number) => void;
	}
	let {
		id, vcpus, ramMb, choices, current, disabled = false, cpuInvalid = false, ramInvalid = false, cpuReason, ramReason, stepReason,
		cpuPending = $bindable(false), ramPending = $bindable(false), resetKey, onvcpus, onram,
	}: Props = $props();
	const unavailable = $derived(t('composer.unavailable'));
</script>

<ResourceQuantityInput id={`${id}-cores`} label={t('composer.cores')} unit="vCPU" value={vcpus} values={choices?.vcpus} current={current?.vcpus}
	min={2} max={128} step={2} {disabled} invalid={cpuInvalid} unavailable={cpuReason ?? unavailable} malformedText={stepReason} {resetKey}
	bind:pending={cpuPending} onvalue={onvcpus} />
<ResourceQuantityInput id={`${id}-ram`} label={t('composer.ram')} unit="GiB" value={ramMb / 1024} values={choices?.ram_mb.map(value => value / 1024)}
	current={current && current.ram_mb / 1024} min={1} max={2048} {disabled} invalid={ramInvalid} unavailable={ramReason ?? unavailable}
	malformedText={stepReason} {resetKey} bind:pending={ramPending} onvalue={value => onram(value * 1024)} />
