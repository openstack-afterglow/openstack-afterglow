<script lang="ts">
	import { Button, Card, Modal } from '$lib/components/ui';
	import { auth, authReady, projectSwitching } from '$lib/stores/auth';
	import { t } from '$lib/i18n/ns/tutorial';
	import { isPracticeSession, practiceRefusal, realRefusal, type ModeRefusal } from './access';
	import { startTour, type TourMode } from './engine';
	import { lastMode, practiceHref, realHref, rememberMode, tourChoice } from './launch';
	import { TOUR_POLICY } from './policy';
	import { recordTutorialStatus } from './status';
	import { tours, type TourId } from './tours';

	const uid = $props.id();
	const tour = $derived($tourChoice);
	const refusals = $derived.by((): Record<TourMode, ModeRefusal | null> => {
		void [$auth, $authReady, $projectSwitching];
		return tour ? { real: realRefusal(tour), practice: practiceRefusal(tour) } : { real: null, practice: null };
	});
	const practiceTab = $derived.by(() => { void $auth; return isPracticeSession(); });
	let picked = $state<TourMode | null>(null);
	$effect(() => { if (!tour) picked = null; });
	const mode = $derived.by((): TourMode => {
		const wanted = picked ?? lastMode();
		if (!refusals[wanted]) return wanted;
		return wanted === 'real' ? 'practice' : 'real';
	});
	const label = $derived(tours.find((entry) => entry.id === tour)?.label ?? '');
	// Practice of a signed-in person opens its own tab; leaving practice needs a full page load of the real session.
	const href = $derived(!tour || refusals[mode] ? undefined
		: mode === 'practice' && !practiceTab ? practiceHref(tour) ?? undefined
		: mode === 'real' && practiceTab ? realHref(tour) : undefined);

	const options: TourMode[] = ['real', 'practice'];
	function describe(option: TourMode, id: TourId): string {
		if (option === 'practice') return t(practiceTab ? 'choice.practiceHere' : 'choice.practiceNote');
		return t(TOUR_POLICY[id].kind ? 'choice.realNote' : 'choice.realLooks');
	}

	function close() { tourChoice.set(null); }

	function start() {
		if (!tour || refusals[mode]) return;
		// Closing clears the tour these values derive from, so they are read first: practice must never start a real run.
		const [id, chosen, elsewhere] = [tour, mode, href !== undefined];
		rememberMode(chosen);
		// The browser still follows the link after this handler: keep it in the page until then.
		if (elsewhere) setTimeout(close);
		else close();
		if (!elsewhere) void startTour(id);
		// The real account has no record of a practice run in another tab; the invitation has done its job here.
		else if (chosen === 'practice') void recordTutorialStatus(id, 'dismissed');
	}
</script>

{#if tour}
	<Modal open onClose={close} labelledBy={`${uid}-title`}>
		<div class="w-[min(32rem,calc(100vw-2rem))]" data-tour-ui>
			<Card surface="modal" padding="lg">
				<form class="space-y-4" data-testid="tour-mode-dialog" onsubmit={(event) => event.preventDefault()}>
					<div>
						<p class="text-sm text-ink-2">{label}</p>
						<h2 id={`${uid}-title`} class="text-lg font-semibold text-ink-0">{t('choice.title')}</h2>
					</div>
					<fieldset class="space-y-3">
						<legend class="sr-only">{t('choice.title')}</legend>
						{#each options as option (option)}
							{@const refusal = refusals[option]}
							<label class="option" class:option--on={mode === option && !refusal} class:option--off={!!refusal}>
								<input type="radio" name={`${uid}-mode`} value={option} checked={mode === option && !refusal} disabled={!!refusal}
									aria-describedby={`${uid}-${option}`} onchange={() => { picked = option; }} />
								<span class="min-w-0">
									<span class="block text-sm font-semibold text-ink-0">{t(`choice.${option}`)}</span>
									<span id={`${uid}-${option}`} class="mt-1 block text-sm leading-relaxed text-ink-1">
										{refusal ? t(`choice.why.${refusal}`) : describe(option, tour)}
										{#if !refusal && option === 'real'}
											<span class="mt-1 block font-medium text-ink-0">
												{practiceTab ? t('choice.realFromPractice') : $auth.projectName ? t('choice.realScope', { project: $auth.projectName }) : ''}
											</span>
										{/if}
									</span>
								</span>
							</label>
						{/each}
					</fieldset>
					<div class="flex flex-wrap justify-end gap-2">
						<Button variant="secondary" onclick={close}>{t('choice.cancel')}</Button>
						{#if href}
							<Button variant="primary" {href} target={mode === 'practice' ? '_blank' : '_self'} rel={mode === 'practice' ? 'noopener' : 'external'} onclick={start}>{t('choice.start')}</Button>
						{:else}
							<Button variant="primary" disabled={!!refusals[mode]} onclick={start}>{t('choice.start')}</Button>
						{/if}
					</div>
				</form>
			</Card>
		</div>
	</Modal>
{/if}

<style>
	.option {
		display: flex;
		align-items: flex-start;
		gap: 0.75rem;
		padding: 0.875rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-lg);
		background: var(--color-surface-base);
		cursor: pointer;
	}
	.option input { margin-top: 0.25rem; flex: none; accent-color: var(--color-accent); }
	.option--on { border-color: var(--color-ink-1); box-shadow: inset 0 0 0 1px var(--color-ink-1); }
	.option--off { cursor: not-allowed; background: var(--color-surface-sunken); }
	.option:focus-within:has(:focus-visible) { box-shadow: var(--focus-ring); }
</style>
