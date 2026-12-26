<script lang="ts">
	import { onDestroy } from 'svelte';
	import { createVmCreateStore, provideVmCreate } from '../vmCreateStore.svelte';
	import AdminProjectSelector from '$lib/components/wizard/AdminProjectSelector.svelte';

	let { adminMode = false, showAdminProjectSelector = false }: { adminMode?: boolean; showAdminProjectSelector?: boolean } = $props();
	const store = createVmCreateStore({ adminMode: () => adminMode });
	provideVmCreate(store);
	onDestroy(() => store.destroy());
</script>

<button data-testid="init" onclick={() => store.init()}>init</button>
<button data-testid="destroy" onclick={() => store.destroy()}>destroy</button>
<button data-testid="step-two" onclick={() => store.goTo(2)}>step two</button>
<button data-testid="step-five" onclick={() => store.goTo(5)}>step five</button>
<button data-testid="step-six" onclick={() => store.goTo(6)}>step six</button>
<button data-testid="select-image" onclick={() => store.selectImage('image-1', 'Ubuntu 24.04')}>select image</button>
<button data-testid="previous" onclick={() => store.prevStep()}>previous</button>
<button data-testid="project-a" onclick={() => store.selectAdminProject('project-a', 'Project A')}>project a</button>
<button data-testid="project-b" onclick={() => store.selectAdminProject('project-b', 'Project B')}>project b</button>
<button data-testid="select-first-flavor" onclick={() => store.flavors[0] && store.selectFlavor(store.flavors[0].id, store.flavors[0].name)}>select flavor</button>
<button data-testid="refresh-manual" onclick={() => store.refreshFlavorOptions('manual')}>refresh</button>
<button data-testid="refresh-periodic" onclick={() => store.refreshFlavorOptions('periodic')}>periodic</button>
<button data-testid="give-reason" onclick={() => (store.reservationReason = 'Runs the licence server')}>reason</button>
<button data-testid="reserve" onclick={() => store.reserveInstead()}>reserve</button>
<button data-testid="deploy" onclick={() => store.deploy()}>deploy</button>
<button data-testid="next" onclick={() => store.canNext && store.nextStep()}>next</button>
<button data-testid="reset" onclick={() => store.handleReset()}>reset</button>
<span data-testid="loading">{store.loading ? 'loading' : 'ready'}</span>
{#if store.hasCurrentStepError}<p role="alert">Configuration lookup failed</p>{/if}
<span data-testid="step-errors">{JSON.stringify(store.currentStepErrors)}</span>
<button data-testid="retry" onclick={() => store.retryCurrentStep()}>retry</button>
<span data-testid="flavor">{store.flavors[0]?.name ?? 'none'}</span>
<span data-testid="network">{store.wizardState.networkName ?? 'none'}</span>
<span data-testid="quota">{store.flavorQuota?.cores?.limit ?? 'none'}</span>
<span data-testid="quota-summary">{JSON.stringify(store.flavorQuota)}</span>
<span data-testid="step">{store.wizardState.step}</span>
<span data-testid="selected-flavor">{store.wizardState.flavorId ?? 'none'}</span>
<span data-testid="flavor-block">{store.selectedFlavorBlock ?? 'none'}</span>
<span data-testid="can-next">{store.canNext ? 'yes' : 'no'}</span>
<span data-testid="refreshing">{store.flavorRefreshing ? 'refreshing' : 'idle'}</span>
<span data-testid="refresh-error">{store.flavorRefreshError ?? 'none'}</span>
<span data-testid="background-refreshing">{store.flavorBackgroundRefreshing ? 'refreshing' : 'idle'}</span>
<span data-testid="background-refresh-error">{store.flavorBackgroundRefreshError ?? 'none'}</span>
<span data-testid="deploying">{store.deploying ? 'deploying' : 'idle'}</span>
<span data-testid="deploy-step">{store.currentStep}</span>
<span data-testid="elapsed">{store.elapsedSeconds ?? 'none'}</span>
<span data-testid="step-elapsed">{JSON.stringify(store.stepElapsedSeconds)}</span>
<span data-testid="admin-quota-loading">{store.adminProjectQuotasLoading ? 'loading' : 'idle'}</span>
<span data-testid="admin-quota-projects">{[...store.adminProjectQuotas.keys()].join(',')}</span>
{#if showAdminProjectSelector}
	<AdminProjectSelector />
	<button data-testid="refresh-projects" onclick={() => store.loadAdminProjects()}>refresh projects</button>
	<span data-testid="selected-project">{store.adminSelectedProjectId ?? 'none'}</span>
{/if}
