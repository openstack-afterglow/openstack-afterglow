<script lang="ts">
	import { Field, SelectInput, TextInput } from '$lib/components/ui';
	import { t } from '$lib/i18n/ns/gpu-package-requests';
	import type { KnownSource, RepositoryPlace } from '$lib/utils/gpuPackageRequests';

	/** Which repository: none, a known one by name, or an address. Nothing is fetched here. */
	let { place, known = [], disabled = false, onchange }: {
		place: RepositoryPlace;
		known?: KnownSource[];
		disabled?: boolean;
		onchange: (place: RepositoryPlace) => void;
	} = $props();
	const id = $props.id();
	let other = $state(false);
	const listed = $derived(known.find(item => item.id === place.address));
	const choice = $derived(listed ? listed.id : other || place.address ? 'other' : '');
	/** A PPA has its suite and key from Launchpad. */
	const plainAddress = $derived(/^https:/i.test(place.address.trim()));

	function choose(value: string): void {
		other = value === 'other';
		onchange({ address: other ? '' : value, suite: '', parts: [], key_url: '' });
	}
	const set = (change: Partial<RepositoryPlace>) => onchange({ ...place, ...change });
	const text = (event: Event) => (event.currentTarget as HTMLInputElement).value;
</script>

<div class="space-y-4">
	<Field label={t('place.known')} for={`${id}-known`} help={listed ? `${listed.owner} · ${listed.uri}` : undefined}>
		<SelectInput id={`${id}-known`} value={choice} {disabled} onchange={(event) => choose((event.currentTarget as HTMLSelectElement).value)}>
			<option value="">{t('place.none')}</option>
			{#each known as item (item.id)}<option value={item.id}>{item.title}</option>{/each}
			<option value="other">{t('place.other')}</option>
		</SelectInput>
	</Field>
	{#if choice === 'other'}
		<Field label={t('place.address')} for={`${id}-address`} help={t('place.help')}>
			<TextInput id={`${id}-address`} value={place.address} maxlength={500} autocomplete="off" spellcheck={false} {disabled}
				oninput={(event) => set({ address: text(event) })} />
		</Field>
		{#if plainAddress}
			<div class="grid gap-4 sm:grid-cols-2">
				<Field label={t('source.suite')} for={`${id}-suite`} help={t('place.suiteHelp')}>
					<TextInput id={`${id}-suite`} value={place.suite} maxlength={100} autocomplete="off" spellcheck={false} {disabled}
						oninput={(event) => set({ suite: text(event) })} />
				</Field>
				<Field label={t('source.parts')} for={`${id}-parts`}>
					<TextInput id={`${id}-parts`} value={place.parts.join(' ')} maxlength={300} autocomplete="off" spellcheck={false} {disabled}
						oninput={(event) => set({ parts: text(event).split(/[\s,]+/).filter(Boolean) })} />
				</Field>
			</div>
			<Field label={t('place.keyUrl')} for={`${id}-key`} help={t('place.keyHelp')}>
				<TextInput id={`${id}-key`} value={place.key_url} maxlength={500} autocomplete="off" spellcheck={false} {disabled}
					oninput={(event) => set({ key_url: text(event) })} />
			</Field>
		{/if}
	{/if}
</div>
