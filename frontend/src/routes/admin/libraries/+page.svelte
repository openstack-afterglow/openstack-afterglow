<script lang="ts">
  import { rowChanged, rowEnter, rowExit } from '$lib/utils/rowMotion';
  import ResponsiveTable from '$lib/components/ui/ResponsiveTable.svelte';
  import CompactResourceCard from '$lib/components/ui/CompactResourceCard.svelte';
  import PageShell from '$lib/components/ui/PageShell.svelte';
  import { t } from '$lib/i18n/ns/palimpsest-admin';
  import { intlLocale } from '$lib/i18n/runtime.svelte';
  import RichText from '$lib/i18n/RichText.svelte';
  import { onMount, untrack } from 'svelte';
  import { goto } from '$app/navigation';
  import { page } from '$app/stores';
  import Tabs from '$lib/components/ui/Tabs.svelte';
  import { auth } from '$lib/stores/auth';
  import { api, ApiError } from '$lib/api/client';
  import { createAutoRefresh } from '$lib/utils/autoRefresh.svelte';
  import type { Keypair } from '$lib/types/keypair';
  import LoadingState from '$lib/components/ui/LoadingState.svelte';
  import TablePlaceholderRow from '$lib/components/ui/TablePlaceholderRow.svelte';
  import PageHeader from '$lib/components/ui/PageHeader.svelte';
  import StatusChip from '$lib/components/ui/StatusChip.svelte';
  import Modal from '$lib/components/ui/Modal.svelte';
  import Alert from '$lib/components/ui/Alert.svelte';
  import Button from '$lib/components/ui/Button.svelte';
  import ProgressTrack, { type ProgressTone } from '$lib/components/ui/ProgressTrack.svelte';
  import ToggleGroup from '$lib/components/ui/ToggleGroup.svelte';
  import TutorialStartButton from '$lib/tutorial/TutorialStartButton.svelte';
  import DockerfileLintPanel, { type DockerfileLintResponse } from '$lib/components/admin/libraries/DockerfileLintPanel.svelte';
  import PalimpsestCatalogPanel from '$lib/components/admin/libraries/PalimpsestCatalogPanel.svelte';
  import UsageScheduleFields from '$lib/components/instance/UsageScheduleFields.svelte';
  import { t as usageText } from '$lib/i18n/ns/usage-schedule';
  import { defaultUsageDraft, requiresUsageSchedule, usageDraftError, usagePayload } from '$lib/utils/instanceUsage';
  import type { CloudFlavor } from '$lib/api/palimpsestAssets';
  import SearchSelect from '$lib/components/ui/SearchSelect.svelte';
  import { sessionScopeKey } from '$lib/utils/authSession';
  import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
  import RegexSearch from '$lib/components/ui/RegexSearch.svelte';
  import TableColumnHeader from '$lib/components/ui/TableColumnHeader.svelte';
  import TableViewControls from '$lib/components/ui/TableViewControls.svelte';
  import { t as commonText } from '$lib/i18n/ns/common';

  // ---------------------------------------------------------------------------
  // 타입
  // ---------------------------------------------------------------------------

  interface LayerBuild {
    id: number;
    layer_name: string;
    kind: string;
    python_version: string | null;
    share_id: string;
    server_id: string | null;
    port_id: string | null;
    build_token: string | null;
    cloud_init_status: string | null;
    status: string;
    progress_step: string;
    progress_pct: number;
    error_message: string | null;
    console_log_excerpt: string | null;
    started_at: string | null;
    completed_at: string | null;
    created_at: string | null;
    pip_packages?: string[];
    apt_packages?: string[];
    ubuntu_base: string;
    base_image_id?: string | null;
    base_image_name?: string | null;
    base_image_min_disk?: number | null;
    base_image_visibility?: string | null;
    parent_artifact_id?: number | null;
  }

  interface LayerBuildDetail extends LayerBuild {
    vm_status?: string | null;
    vm_ip?: string | null;
    live_console?: string | null;
  }


  interface LayerBaseImage {
    id: string;
    name: string;
    status: string;
    ubuntu_base: string;
    size: number;
    min_disk: number;
    min_ram: number;
    disk_format: string;
    visibility: string;
    owner: string;
    checksum: string | null;
    os_hash_algo: string | null;
    os_hash_value: string | null;
    created_at: string | null;
  }

  interface LayerImportJob {
    id: number;
    status: string;
    progress_step: string | null;
    progress_pct: number;
    error_message: string | null;
    github_url: string | null;
    commit_sha: string | null;
    dockerfile_path: string | null;
    layer_prefix: string;
    profile_name: string;
    ubuntu_base: string;
    base_image_id: string;
    base_image_name: string | null;
    planned_layers: { name: string; line: number; instruction: string }[];
    artifact_ids: number[];
    build_ids: number[];
    created_at: string | null;
    completed_at: string | null;
    source_type?: string;
    dockerfile_digest?: string | null;
    consume_id?: number | null;
    consumer_status?: string | null;
    consumer_spec?: { server_name?: string; flavor_id: string; network_id?: string; key_name?: string; ssh_public_key?: string; ssh_username?: string } | null;
  }

  interface LayerConsume {
    id: number;
    profile_name: string;
    server_id: string | null;
    port_id: string | null;
    server_name: string | null;
    share_id: string;
    status: string;
    error_message: string | null;
    created_at: string | null;
    completed_at: string | null;
    vm_status?: string | null;
    vm_ip?: string | null;
  }

  // ---------------------------------------------------------------------------
  // 상태
  // ---------------------------------------------------------------------------

  const TERMINAL = new Set(['complete', 'error', 'timeout', 'cancelled']);
  const CONSUME_BLOCKING_STATUSES = new Set(['creating', 'active', 'stopped', 'stop', 'shutoff', 'error']);

  /** Progress fill tone of a build/import job: in flight is accent, terminal outcomes take their state tone. */
  function jobProgressTone(status: string): ProgressTone {
    if (status === 'complete') return 'success';
    if (TERMINAL.has(status)) return 'danger';
    return 'accent';
  }

  const token = $derived($auth.token ?? undefined);
  const projectId = $derived($auth.projectId ?? undefined);
  const workspaceTabs = $derived([
    { value: 'catalog', label: t('workspace.catalog'), panelId: 'library-catalog' },
    { value: 'studio', label: t('workspace.studio'), panelId: 'library-studio' },
    { value: 'profiles', label: t('workspace.profiles'), panelId: 'library-profiles' },
    { value: 'artifacts', label: t('workspace.artifacts'), panelId: 'library-artifacts' },
    { value: 'builds', label: t('workspace.builds'), panelId: 'library-builds' },
    { value: 'instances', label: t('workspace.instances'), panelId: 'library-instances' },
  ]);
  const workspace = $derived(workspaceTabs.some(item => item.value === $page.url.searchParams.get('tab')) ? $page.url.searchParams.get('tab')! : 'catalog');
  function workspaceHref(tab: string, editor = false) {
    const url = new URL($page.url);
    url.searchParams.set('tab', tab);
    if (tab === 'studio' && editor) url.searchParams.set('step', 'editor');
    else url.searchParams.delete('step');
    url.hash = '';
    return `${url.pathname}${url.search}${url.hash}`;
  }
  function openWorkspace(tab: string, editor = false) {
    const href = workspaceHref(tab, editor);
    if (href === `${$page.url.pathname}${$page.url.search}${$page.url.hash}`) return;
    if (tab !== 'studio' || !editor) resetSourceChoice();
    void goto(href, { noScroll: true, keepFocus: true });
  }

  let builds = $state<LayerBuild[]>([]);
  let consumes = $state<LayerConsume[]>([]);
  let baseImages = $state<LayerBaseImage[]>([]);
  let importJobs = $state<LayerImportJob[]>([]);
  let loading = $state(true);
  let error = $state('');
  let message = $state('');

  const activeBuilds = $derived(builds.filter(b => !TERMINAL.has(b.status)));
  const activeImportJobs = $derived(importJobs.filter(job => !TERMINAL.has(job.status)));

  // 프로필 구성 폼
  interface ArtifactSummary {
    id: number;
    name: string;
    kind: string;
    python_version: string | null;
    parent_id: number | null;
    is_sealed: boolean;
    is_published: boolean;
    pip_packages: string[];
    apt_packages: string[];
    ubuntu_base: string;
    base_image_id?: string | null;
    base_image_name?: string | null;
    base_image_min_disk?: number | null;
    base_image_visibility?: string | null;
    requested_packages: string[];
    created_at: string | null;
  }
  interface DeleteBlocker {
    type: string;
    message: string;
    items: Record<string, unknown>[];
  }
  interface LayerDeletePreview {
    artifact: ArtifactSummary;
    lineage: ArtifactSummary[];
    direct_children: ArtifactSummary[];
    child_count: number;
    profile_references: { id: number; name: string; layers: string[] }[];
    active_consume_references: { id: number; profile_name: string; status: string; server_id?: string | null }[];
    active_build_references: { id: number; layer_name: string; status: string }[];
    delete_blockers: DeleteBlocker[];
    can_delete: boolean;
  }
  interface LayerArtifact {
    id: number;
    name: string;
    kind: string;
    python_version: string | null;
    sqsh_filename: string;
    parent_id: number | null;
    is_sealed: boolean;
    is_published: boolean;
    created_at: string | null;
    pip_packages: string[];
    apt_packages: string[];
    ubuntu_base: string;
    base_image_id?: string | null;
    base_image_name?: string | null;
    base_image_min_disk?: number | null;
    base_image_visibility?: string | null;
    requested_packages: string[];
    lineage: ArtifactSummary[];
    ancestors: ArtifactSummary[];
    direct_children: ArtifactSummary[];
    child_count: number;
    profile_references: { id: number; name: string; layers: string[] }[];
    active_consume_references: { id: number; profile_name: string; status: string; server_id?: string | null }[];
    active_build_references: { id: number; layer_name: string; status: string }[];
    delete_blockers: DeleteBlocker[];
    can_delete: boolean;
  }
  interface LayerProfile { id: number; name: string; layers: string[]; is_published: boolean; created_at: string | null; updated_at: string | null; }
  let artifacts = $state<LayerArtifact[]>([]);
  let profiles = $state<LayerProfile[]>([]);
  let selectedProfileId = $state<number | null>(null);
  const selectedHistoricalProfile = $derived(profiles.find(profile => profile.id === selectedProfileId));
  let publicationUpdating = $state('');
  let profileMessage = $state('');
  let profileDeletingName = $state('');
  let profileDeleteError = $state('');


  let importForm = $state({ github_url: '', ref: '', dockerfile_path: 'Dockerfile', layer_prefix: '', profile_name: '' });
  let importSubmitting = $state(false);
  const pinnedCommitValid = $derived(/^[a-f0-9]{40}$/i.test(importForm.ref.trim()));
  type DockerfileExecutionTarget = 'build' | 'instance';
  const dockerfileTargetOptions = [
    { value: 'build', get label() { return t('execution.layersOnly'); } },
    { value: 'instance', get label() { return t('execution.createInstance'); } },
  ];
  let dockerfileTarget = $state<DockerfileExecutionTarget>('build');
  let dockerfileConsumer = $state({ server_name: '', flavor_id: '', network_id: '', key_name: '', ssh_public_key: '', ssh_username: '' });
  let consumerFlavors = $state<CloudFlavor[]>([]);
  let consumerFlavorError = $state('');
  let consumerFlavorsLoading = $state(false);
  let consumerScopeGeneration = 0;
  let consumerFlavorRequest = 0;
  let dockerfileUsage = $state(defaultUsageDraft());
  const dockerfileFlavor = $derived(consumerFlavors.find(item => item.id === dockerfileConsumer.flavor_id.trim()));
  const dockerfileScheduleRequired = $derived(requiresUsageSchedule(dockerfileFlavor));
  const dockerfileScheduleReady = $derived(!dockerfileScheduleRequired || !usageDraftError(dockerfileUsage));
  const dockerfileConsumerReady = $derived(
    dockerfileTarget === 'build' || (
      !!dockerfileFlavor && !consumerFlavorsLoading && !consumerFlavorError && dockerfileScheduleReady &&
      (!!dockerfileConsumer.key_name.trim() || !!dockerfileConsumer.ssh_public_key.trim())
    )
  );
  function buildDockerfileConsumer() {
    if (dockerfileTarget !== 'instance') return undefined;
    const consumer: Record<string, unknown> = { flavor_id: dockerfileConsumer.flavor_id.trim() };
    if (dockerfileConsumer.server_name.trim()) consumer.server_name = dockerfileConsumer.server_name.trim();
    if (dockerfileConsumer.network_id.trim()) consumer.network_id = dockerfileConsumer.network_id.trim();
    if (dockerfileConsumer.key_name) consumer.key_name = dockerfileConsumer.key_name;
    if (dockerfileConsumer.ssh_public_key.trim()) consumer.ssh_public_key = dockerfileConsumer.ssh_public_key.trim();
    if (dockerfileConsumer.ssh_username.trim()) consumer.ssh_username = dockerfileConsumer.ssh_username.trim();
    if (dockerfileScheduleRequired) consumer.usage_schedule = usagePayload(dockerfileUsage);
    return consumer;
  }
  let selectedImportId = $state<number | null>(null);
  const selectedImport = $derived(importJobs.find(job => job.id === selectedImportId));
  let importLoadError = $state('');
  let historyConsumeTargetId = $state<number | null>(null);
  let historyConsumer = $state({ server_name: '', flavor_id: '', network_id: '', key_name: '', ssh_public_key: '', ssh_username: '' });
  let historyConsumeSubmitting = $state(false);
  let historyConsumeError = $state('');
  let historyUsage = $state(defaultUsageDraft());
  const historyFlavor = $derived(consumerFlavors.find(item => item.id === historyConsumer.flavor_id.trim()));
  const historyScheduleRequired = $derived(requiresUsageSchedule(historyFlavor));
  const historyScheduleReady = $derived(!historyScheduleRequired || !usageDraftError(historyUsage));
  $effect(() => {
    dockerfileConsumer.flavor_id; dockerfileTarget;
    untrack(() => { dockerfileUsage = defaultUsageDraft(); });
  });
  $effect(() => {
    historyConsumer.flavor_id; historyConsumeTargetId; selectedImportId;
    untrack(() => { historyUsage = defaultUsageDraft(); });
  });
  onMount(() => {
    let owner: string | null = null;
    const stop = auth.subscribe(state => {
      const next = sessionScopeKey(state);
      if (owner !== next) {
        profileSearch = ''; artifactSearch = ''; importSearch = ''; buildSearch = ''; consumeSearch = '';
        profileView.reset(); artifactView.reset(); importView.reset(); buildView.reset(); consumeView.reset();
        ++consumerScopeGeneration; ++consumerFlavorRequest;
        consumerFlavors = []; consumerFlavorError = ''; consumerFlavorsLoading = false;
        dockerfileUsage = defaultUsageDraft(); historyUsage = defaultUsageDraft();
        dockerfileConsumer = { server_name: '', flavor_id: '', network_id: '', key_name: '', ssh_public_key: '', ssh_username: '' };
        historyConsumer = { server_name: '', flavor_id: '', network_id: '', key_name: '', ssh_public_key: '', ssh_username: '' };
        historyConsumeTargetId = null; selectedImportId = null; historyConsumeError = '';
        importSubmitting = false; historyConsumeSubmitting = false;
        ++dockerfileAuthoringRevision;
        dockerfileFetching = false; dockerfileFetchError = ''; uploadedFileName = '';
        resetSourceChoice();
        sourceImageId = ''; sourceProfileId = ''; editorReady = false; dockerfileText = '';
      }
      owner = next;
    });
    return () => { ++consumerScopeGeneration; ++consumerFlavorRequest; ++sourceSeq; ++dockerfileAuthoringRevision; sourceAbort?.abort(); stop(); };
  });
  async function loadConsumerFlavors() {
    const generation = consumerScopeGeneration, request = ++consumerFlavorRequest;
    consumerFlavorsLoading = true; consumerFlavorError = '';
    try {
      const result = await api.get<CloudFlavor[]>('/api/v1/flavors', token, projectId, { cache: 'no-store' });
      if (generation === consumerScopeGeneration && request === consumerFlavorRequest) consumerFlavors = result;
    } catch (cause) {
      if (generation === consumerScopeGeneration && request === consumerFlavorRequest) {
        consumerFlavors = []; consumerFlavorError = cause instanceof ApiError ? cause.message : t('error.network');
      }
    } finally {
      if (generation === consumerScopeGeneration && request === consumerFlavorRequest) consumerFlavorsLoading = false;
    }
  }
  $effect(() => {
    token; projectId; $auth.userId; $auth.sessionId; $auth.identityDomainId; $auth.domainId;
    if (token) untrack(() => { void loadConsumerFlavors(); });
  });
  const historyConsumerReady = $derived(
    !!historyFlavor && !consumerFlavorsLoading && !consumerFlavorError && historyScheduleReady && (!!historyConsumer.key_name.trim() || !!historyConsumer.ssh_public_key.trim())
  );

  async function consumeCompletedImport(job: LayerImportJob) {
    if (historyConsumeSubmitting || job.status !== 'complete' || !job.dockerfile_digest || !historyConsumerReady || !job.artifact_ids?.length) return;
    const scheduleError = historyScheduleRequired ? usageDraftError(historyUsage) : null;
    if (scheduleError) { historyConsumeError = usageText(scheduleError); return; }
    const generation = consumerScopeGeneration, target = historyConsumeTargetId;
    historyConsumeSubmitting = true;
    historyConsumeError = '';
    try {
      const body: Record<string, unknown> = { import_id: job.id, flavor_id: historyConsumer.flavor_id.trim() };
      if (historyConsumer.server_name.trim()) body.server_name = historyConsumer.server_name.trim();
      if (historyConsumer.network_id.trim()) body.network_id = historyConsumer.network_id.trim();
      if (historyConsumer.key_name.trim()) body.key_name = historyConsumer.key_name.trim();
      if (historyConsumer.ssh_public_key.trim()) body.ssh_public_key = historyConsumer.ssh_public_key.trim();
      if (historyConsumer.ssh_username.trim()) body.ssh_username = historyConsumer.ssh_username.trim();
      if (historyScheduleRequired) body.usage_schedule = usagePayload(historyUsage);
      const result = await api.post<{ consume_id: number; server_id: string }>('/api/v1/admin/libraries/consume', body, token, projectId);
      if (generation !== consumerScopeGeneration || target !== historyConsumeTargetId) return;
      message = t('toast.consumeCreated', { jobId: job.id, serverId: result.server_id });
      historyConsumeTargetId = null;
      await loadConsumes(true);
    } catch (e) {
      if (generation === consumerScopeGeneration && target === historyConsumeTargetId) historyConsumeError = e instanceof ApiError ? e.message : t('error.createVm');
    } finally {
      if (generation === consumerScopeGeneration) historyConsumeSubmitting = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Palimpsest Dockerfile 스튜디오 상태
  // ---------------------------------------------------------------------------
  type DockerfileInputMode = 'editor' | 'url' | 'upload' | 'github';
  const dockerfileModeOptions = [
    { value: 'editor', get label() { return t('mode.editor'); } },
    { value: 'url', get label() { return t('mode.url'); } },
    { value: 'upload', get label() { return t('mode.upload'); } },
    { value: 'github', get label() { return t('mode.github'); } },
  ];
  let dockerfileMode = $state<DockerfileInputMode>('editor');
  let dockerfileAuthoringRevision = 0;

  let dockerfileText = $state('');
  let dockerfileUrl = $state('');
  let dockerfileFetching = $state(false);
  let dockerfileFetchError = $state('');
  let uploadedFileName = $state('');
  let dockerfileLint = $state<DockerfileLintResponse | null>(null);
  let lintLoading = $state(false);
  let lintError = $state('');
  let lintSeq = 0;
  let sourceKind = $state<'image' | 'profile' | 'dockerfile'>('image');
  interface SourceArtifact {
    id: number; name: string; parent_id: number | null; is_sealed: boolean;
    blob_digest: string | null; digest_state: string; created_at: string | null;
  }
  let sourceImageId = $state('');
  let sourceProfileId = $state('');
  let sourceLoading = $state(false);
  let sourceError = $state('');
  let sourceLint = $state<DockerfileLintResponse | null>(null);
  let sourceSeq = 0;
  let sourceAbort: AbortController | null = null;
  let editorReady = $state(false);
  let baseImagesError = $state('');
  const editorVisible = $derived(editorReady && $page.url.searchParams.get('step') === 'editor');
  function resetSourceChoice() {
    ++sourceSeq;
    sourceAbort?.abort(); sourceAbort = null;
    sourceLoading = false;
    sourceError = '';
    sourceLint = null;
  }
  $effect(() => {
    $page.url.pathname; $page.url.search;
    untrack(resetSourceChoice);
  });
  async function chooseBuildSource() {
    if (sourceLoading || importSubmitting) return;
    const seq = ++sourceSeq, generation = consumerScopeGeneration;
    sourceAbort?.abort();
    const abort = new AbortController(); sourceAbort = abort;
    sourceLoading = true;
    sourceError = '';
    sourceLint = null;
    try {
      if (sourceKind === 'dockerfile') {
        editorReady = true;
        openWorkspace('studio', true);
        return;
      }
      let ref = '';
      let parentId: number | null = null;
      if (sourceKind === 'image') {
        const image = baseImages.find(item => item.id === sourceImageId && item.status.toLowerCase() === 'active');
        if (!image) throw new Error(t('source.chooseImage'));
        ref = image.id;
      } else {
        const selected = profiles.find(item => String(item.id) === sourceProfileId);
        if (!selected) throw new Error(t('source.profileUnavailable'));
        const [profile, inventory] = await Promise.all([
          api.get<LayerProfile>(`/api/v1/admin/libraries/profiles/${encodeURIComponent(selected.name)}`, token, projectId, { cache: 'no-store', signal: abort.signal }),
          api.get<SourceArtifact[]>('/api/v1/admin/palimpsest/artifacts', token, projectId, { cache: 'no-store', signal: abort.signal }),
        ]);
        if (seq !== sourceSeq || generation !== consumerScopeGeneration) return;
        if (profile.id !== selected.id || profile.name !== selected.name || !profile.layers?.length) throw new Error(t('source.profileUnavailable'));
        // Profiles name current sealed versions, not the bounded recent-artifact page.
        // Native consumption resolves newest created_at; catalog uses id to break ties.
        const latest = new Map<string, SourceArtifact>();
        for (const item of inventory) {
          if (!item.is_sealed) continue;
          const previous = latest.get(item.name);
          const date = item.created_at ? Date.parse(item.created_at) : -Infinity;
          const previousDate = previous?.created_at ? Date.parse(previous.created_at) : -Infinity;
          if (!previous || date > previousDate || (date === previousDate && item.id > previous.id)) latest.set(item.name, item);
        }
        const selectedArtifacts = profile.layers.map(name => latest.get(name));
        if (selectedArtifacts.some(item => !item)) throw new Error(t('source.profileUnavailable'));
        const selectedIds = selectedArtifacts.map(item => item!.id);
        if (new Set(selectedIds).size !== selectedIds.length) throw new Error(t('source.profileUnavailable'));
        const byId = new Map(inventory.map(item => [item.id, item]));
        const chain: SourceArtifact[] = [];
        const seen = new Set<number>();
        let current: SourceArtifact | undefined = selectedArtifacts[0];
        while (current) {
          if (seen.has(current.id) || !current.is_sealed) throw new Error(t('source.profileUnavailable'));
          seen.add(current.id); chain.push(current);
          if (current.parent_id === null) break;
          current = byId.get(current.parent_id);
          if (!current) throw new Error(t('source.profileUnavailable'));
        }
        const projected = chain.filter(item => selectedIds.includes(item.id)).map(item => item.id);
        if (projected.length !== selectedIds.length || projected.some((id, index) => id !== selectedIds[index])) throw new Error(t('source.profileUnavailable'));
        const leaf = chain[0];
        if (!leaf || leaf.digest_state !== 'ready' || !/^sha256:[a-f0-9]{64}$/.test(leaf.blob_digest ?? '')) throw new Error(t('source.profileUnavailable'));
        parentId = leaf.id;
        ref = `palimpsest/${leaf.name}@${leaf.blob_digest}`;
      }
      const fromLine = `FROM ${ref}`;
      const text = dockerfileText.trim()
        ? (/^\s*FROM\b[^\r\n]*/im.test(dockerfileText)
          ? dockerfileText.replace(/^\s*FROM\b[^\r\n]*/im, fromLine)
          : `${fromLine}\n${dockerfileText}`)
        : `${fromLine}\n`;
      const result = await api.post<DockerfileLintResponse>('/api/v1/palimpsest/builds/dockerfile/lint', { dockerfile: text }, token, projectId, { signal: abort.signal });
      if (seq !== sourceSeq || generation !== consumerScopeGeneration) return;
      sourceLint = result;
      if (result.from.error || (parentId !== null ? result.from.parent?.id !== parentId : result.from.image?.id !== sourceImageId)) {
        sourceError = t('source.invalid');
        return;
      }
      ++dockerfileAuthoringRevision;
      dockerfileText = text;
      dockerfileMode = 'editor';
      uploadedFileName = '';
      editorReady = true;
      openWorkspace('studio', true);
    } catch (cause) {
      if (seq === sourceSeq && generation === consumerScopeGeneration) sourceError = cause instanceof Error ? cause.message : t('error.network');
    } finally {
      if (seq === sourceSeq && generation === consumerScopeGeneration) sourceLoading = false;
    }
  }

  async function runDockerfileLint(text: string, prefix: string, seq: number, requestToken: string, requestProjectId: string | undefined) {
    try {
      const body: Record<string, string> = { dockerfile: text };
      if (prefix) body.layer_prefix = prefix;
      const result = await api.post<DockerfileLintResponse>(
        '/api/v1/palimpsest/builds/dockerfile/lint', body, requestToken, requestProjectId,
      );
      if (seq === lintSeq) dockerfileLint = result;
    } catch (e) {
      if (seq === lintSeq) {
        dockerfileLint = null;
        lintError = e instanceof ApiError ? e.message : t('error.network');
      }
    } finally {
      if (seq === lintSeq) lintLoading = false;
    }
  }

  $effect(() => {
    const text = dockerfileText;
    const prefix = importForm.layer_prefix.trim();
    const mode = dockerfileMode;
    const requestToken = token;
    const requestProjectId = projectId;
    const seq = ++lintSeq;
    dockerfileLint = null;
    lintError = '';
    const shouldLint = editorReady && mode !== 'github' && !!text.trim() && !!requestToken;
    lintLoading = shouldLint;
    if (!shouldLint || !requestToken) return;
    const timer = setTimeout(() => { void runDockerfileLint(text, prefix, seq, requestToken, requestProjectId); }, 600);
    return () => clearTimeout(timer);
  });

  interface DockerfilePlanStep {
    name: string;
    instruction: string;
    args: string;
    step_digest?: string | null;
  }
  interface DockerfilePlanResponse {
    source_type: string;
    dockerfile_digest: string;
    parent_digest: string | null;
    ubuntu_base: string;
    cached_artifact_ids: number[];
    steps: DockerfilePlanStep[];
  }
  let dockerfilePlan = $state<DockerfilePlanResponse | null>(null);
  let planLoading = $state(false);
  let planError = $state('');
  let planSeq = 0;
  $effect(() => {
    // A plan belongs to this exact authoring input, never to a later edit.
    dockerfileText; importForm.layer_prefix; importForm.profile_name; dockerfileMode; token; projectId;
    ++planSeq;
    dockerfilePlan = null;
    planError = '';
    planLoading = false;
  });

  let keypairs = $state<Keypair[]>([]);


  // ---------------------------------------------------------------------------
  // 빌드 상세 모달
  // ---------------------------------------------------------------------------

  let detailOpen = $state(false);
  let selectedBuildId = $state<number | null>(null);
  let buildDetail = $state<LayerBuildDetail | null>(null);
  let detailLoading = $state(false);
  let detailCancelling = $state(false);
  let detailCancelError = $state('');

  const detailIsActive = $derived(buildDetail ? !TERMINAL.has(buildDetail.status) : false);

  // ---------------------------------------------------------------------------
  // 소비 상세 모달
  // ---------------------------------------------------------------------------

  let consumeDetailOpen = $state(false);
  let selectedConsumeId = $state<number | null>(null);
  let consumeDetail = $state<LayerConsume | null>(null);
  let consumeDetailLoading = $state(false);


  // ---------------------------------------------------------------------------
  // 아티팩트 삭제 모달
  // ---------------------------------------------------------------------------

  let deleteModalOpen = $state(false);
  let deletePreview = $state<LayerDeletePreview | null>(null);
  let deleteLoading = $state(false);
  let deleteSubmitting = $state(false);
  let deleteError = $state('');
  // ---------------------------------------------------------------------------
  // API 호출
  // ---------------------------------------------------------------------------

  async function loadBuilds(refresh = false) {
    try {
      builds = await api.get<LayerBuild[]>('/api/v1/admin/libraries/builds', token, projectId, { refresh });
    } catch { /* 무시 */ }
  }

  async function loadConsumes(refresh = false) {
    try {
      consumes = await api.get<LayerConsume[]>('/api/v1/admin/libraries/consumes', token, projectId, { refresh });
    } catch { /* 무시 */ }
  }

  async function loadArtifacts(refresh = false) {
    try {
      artifacts = await api.get<LayerArtifact[]>('/api/v1/admin/libraries/artifacts', token, projectId, { refresh });
    } catch { /* 무시 */ }
  }

  async function loadProfiles(refresh = false) {
    try {
      profiles = await api.get<LayerProfile[]>('/api/v1/admin/libraries/profiles', token, projectId, { refresh });
    } catch { /* 무시 */ }
  }

  async function loadBaseImages(refresh = false) {
    try {
      baseImages = await api.get<LayerBaseImage[]>('/api/v1/admin/libraries/base-images', token, projectId, { refresh });
      baseImagesError = '';

    } catch (cause) {
      baseImages = [];
      baseImagesError = cause instanceof ApiError ? cause.message : t('error.network');
    }
  }

  async function loadImportJobs(refresh = true) {
    try {
      importJobs = await api.get<LayerImportJob[]>('/api/v1/admin/libraries/imports', token, projectId, { refresh });
      importLoadError = '';
    } catch {
      importLoadError = t('error.historyRefresh');
    }
  }

  async function loadKeypairs(refresh = false) {
    try {
      keypairs = await api.get<Keypair[]>('/api/v1/keypairs', token, projectId, { refresh });
    } catch {
      keypairs = [];
    }
  }

  async function loadAll(refresh = false) {
    if (builds.length === 0 && consumes.length === 0) loading = true;
    error = '';
    await Promise.allSettled([loadBuilds(refresh), loadConsumes(refresh), loadArtifacts(refresh), loadProfiles(refresh), loadKeypairs(refresh), loadBaseImages(refresh), loadImportJobs(refresh)]);
    loading = false;
  }

  // Reuse the completion/visibility/offline-aware scheduler. Automatic reads
  // use the normal cache family; only explicit actions force provider reloads.
  const jobsRefresh = createAutoRefresh(async () => {
    if (!token) return;
    const active = activeImportJobs.length > 0 || activeBuilds.length > 0;
    await Promise.allSettled([
      loadBuilds(), loadImportJobs(false),
      ...(active ? [loadArtifacts(), loadProfiles(), loadConsumes()] : []),
    ]);
  }, { storageKey: 'admin-library-jobs', defaultInterval: 30, invokeOnMount: false });
  $effect(() => {
    jobsRefresh.setBoost(activeBuilds.length > 0 || activeImportJobs.length > 0 ? 10 : null);
  });

  $effect(() => {
    if (!token) return;
    untrack(() => loadAll());
  });



  function blockingConsumesForProfile(profileName: string): LayerConsume[] {
    return consumes.filter(
      consume => consume.profile_name === profileName
        && CONSUME_BLOCKING_STATUSES.has((consume.status || '').toLowerCase()),
    );
  }

  async function deleteProfile(profile: LayerProfile) {
    if (profileDeletingName) return;
    if (!window.confirm(t('profiles.confirmDelete', { name: profile.name }))) return;

    profileDeletingName = profile.name;
    profileDeleteError = '';
    profileMessage = '';
    try {
      await api.delete<{ deleted: boolean }>(
        `/api/v1/admin/libraries/profiles/${encodeURIComponent(profile.name)}`,
        token,
        projectId,
      );
      profileMessage = t('toast.profileDeleted', { name: profile.name });
      await Promise.allSettled([loadProfiles(true), loadConsumes(true), loadArtifacts(true)]);
    } catch (e) {
      if (e instanceof ApiError) {
        let detailMessage = e.message;
        if (e.status === 409) {
          try {
            const parsed = JSON.parse(e.message) as { message?: unknown };
            if (typeof parsed.message === 'string') detailMessage = parsed.message;
          } catch {
            // JSON payload이 아니면 ApiError.message 그대로 표시한다.
          }
        }
        profileDeleteError = t('error.profileDelete', { detail: detailMessage });
      } else {
        profileDeleteError = t('error.network');
      }
    } finally {
      profileDeletingName = '';
    }
  }

  async function setProfilePublication(profile: LayerProfile, is_published: boolean) {
    const key = `profile:${profile.name}`;
    if (publicationUpdating) return;
    publicationUpdating = key;
    profileMessage = '';
    profileDeleteError = '';
    try {
      await api.patch<LayerProfile>(
        `/api/v1/admin/libraries/profiles/${encodeURIComponent(profile.name)}/publication`,
        { is_published },
        token,
        projectId,
      );
      profileMessage = t('toast.profilePublication', { name: profile.name, published: is_published ? 'public' : 'private' });
      await loadProfiles(true);
    } catch (e) {
      profileDeleteError = e instanceof ApiError ? t('error.publication', { detail: e.message }) : t('error.network');
    } finally {
      publicationUpdating = '';
    }
  }

  async function setArtifactPublication(artifact: LayerArtifact, is_published: boolean) {
    const key = `artifact:${artifact.id}`;
    if (publicationUpdating) return;
    publicationUpdating = key;
    error = '';
    message = '';
    try {
      await api.patch<LayerArtifact>(
        `/api/v1/admin/libraries/artifacts/${artifact.id}/publication`,
        { is_published },
        token,
        projectId,
      );
      message = t('toast.artifactPublication', { id: artifact.id, published: is_published ? 'public' : 'private' });
      await loadArtifacts(true);
    } catch (e) {
      error = e instanceof ApiError ? t('error.publication', { detail: e.message }) : t('error.network');
    } finally {
      publicationUpdating = '';
    }
  }


  async function submitDockerfileImport() {
    if (importSubmitting || !pinnedCommitValid || !importForm.github_url.trim() || !importForm.layer_prefix.trim() || !dockerfileConsumerReady) return;
    const scheduleError = dockerfileTarget === 'instance' && dockerfileScheduleRequired ? usageDraftError(dockerfileUsage) : null;
    if (scheduleError) { error = usageText(scheduleError); return; }
    const generation = consumerScopeGeneration, draft = dockerfileUsage;
    importSubmitting = true;
    error = '';
    message = '';
    try {
      const body: Record<string, unknown> = {
        github_url: importForm.github_url.trim(),
        dockerfile_path: importForm.dockerfile_path.trim() || 'Dockerfile',
        layer_prefix: importForm.layer_prefix.trim(),
      };
      if (importForm.ref.trim()) body.ref = importForm.ref.trim();
      if (importForm.profile_name.trim()) body.profile_name = importForm.profile_name.trim();
      const consumer = buildDockerfileConsumer();
      if (consumer) body.consumer = consumer;
      const result = await api.post<LayerImportJob>('/api/v1/admin/libraries/imports/dockerfile', body, token, projectId);
      if (generation !== consumerScopeGeneration) return;
      if (draft === dockerfileUsage) dockerfileUsage = defaultUsageDraft();
      importJobs = [result, ...importJobs.filter(job => job.id !== result.id)];
      selectedImportId = result.id;
      message = t('toast.importStarted', { id: result.id, profile: result.profile_name });
      await Promise.allSettled([loadImportJobs(true), loadBuilds(true), loadConsumes(true), loadArtifacts(true), loadProfiles(true)]);
    } catch (e) {
      if (generation === consumerScopeGeneration) error = e instanceof ApiError ? t('error.import', { detail: e.message }) : t('error.network');
    } finally {
      if (generation === consumerScopeGeneration) importSubmitting = false;
    }
  }


  async function fetchDockerfileFromUrl() {
    const targetUrl = dockerfileUrl.trim();
    if (!targetUrl || dockerfileFetching) return;
    const revision = ++dockerfileAuthoringRevision;
    dockerfileFetching = true;
    dockerfileFetchError = '';
    try {
      const res = await api.post<{ dockerfile: string; url: string; filename: string; size_bytes: number }>(
        '/api/v1/palimpsest/builds/dockerfile/fetch-url',
        { url: targetUrl },
        token,
        projectId,
      );
      if (revision !== dockerfileAuthoringRevision || dockerfileMode !== 'url' || dockerfileUrl.trim() !== targetUrl) return;
      dockerfileText = res.dockerfile;
      uploadedFileName = res.filename;
      dockerfileMode = 'editor';
      dockerfilePlan = null;
      planError = '';
      if (!importForm.layer_prefix) {
        const cleanName = res.filename.replace(/^Dockerfile\.?/i, '').replace(/[^a-z0-9]/gi, '').toLowerCase();
        importForm.layer_prefix = cleanName ? `${cleanName}-layer` : 'custom-layer';
      }
      message = t('toast.urlLoaded', { filename: res.filename, size: res.size_bytes });
    } catch (e) {
      if (revision === dockerfileAuthoringRevision && dockerfileMode === 'url') {
        dockerfileFetchError = e instanceof ApiError ? e.message : t('error.fetchUrl');
      }
    } finally {
      if (revision === dockerfileAuthoringRevision) dockerfileFetching = false;
    }
  }

  function handleDockerFileUpload(event: Event) {
    const input = event.target as HTMLInputElement;
    if (!input.files || input.files.length === 0) return;
    const file = input.files[0];
    const revision = ++dockerfileAuthoringRevision;
    dockerfileFetchError = '';
    const reader = new FileReader();
    reader.onload = (e) => {
      if (revision !== dockerfileAuthoringRevision || dockerfileMode !== 'upload') return;
      const text = e.target?.result;
      if (typeof text === 'string') {
        dockerfileText = text;
        uploadedFileName = file.name;
        dockerfileMode = 'editor';
        dockerfilePlan = null;
        planError = '';
        if (!importForm.layer_prefix) {
          const cleanName = file.name.replace(/^Dockerfile\.?/i, '').replace(/[^a-z0-9]/gi, '').toLowerCase();
          importForm.layer_prefix = cleanName ? `${cleanName}-layer` : 'custom-layer';
        }
        message = t('toast.fileLoaded', { filename: file.name });
      }
    };
    reader.onerror = () => {
      if (revision === dockerfileAuthoringRevision && dockerfileMode === 'upload') {
        dockerfileFetchError = t('error.readFile');
      }
    };
    reader.readAsText(file);
  }

  async function previewDockerfilePlan() {
    if (planLoading || lintLoading || dockerfileLint?.valid === false) return;
    const seq = ++planSeq;
    planLoading = true;
    planError = '';
    dockerfilePlan = null;
    try {
      const body: Record<string, string> = {
        dockerfile: dockerfileText,
        layer_prefix: importForm.layer_prefix.trim() || 'demo',
      };
      if (importForm.profile_name.trim()) body.profile_name = importForm.profile_name.trim();

      const res = await api.post<DockerfilePlanResponse>(
        '/api/v1/palimpsest/builds/dockerfile/plan',
        body,
        token,
        projectId,
      );
      if (seq === planSeq) dockerfilePlan = res;
    } catch (e) {
      if (seq === planSeq) planError = e instanceof ApiError ? e.message : t('error.plan');
    } finally {
      if (seq === planSeq) planLoading = false;
    }
  }

  async function submitInlineDockerfileBuild() {
    if (importSubmitting || lintLoading || dockerfileLint?.valid === false || !dockerfileConsumerReady) return;
    const scheduleError = dockerfileTarget === 'instance' && dockerfileScheduleRequired ? usageDraftError(dockerfileUsage) : null;
    if (scheduleError) { error = usageText(scheduleError); return; }
    if (!dockerfileText.trim()) {
      error = t('validation.emptyDockerfile');
      return;
    }
    if (!importForm.layer_prefix.trim()) {
      error = t('validation.prefix');
      return;
    }
    const generation = consumerScopeGeneration, draft = dockerfileUsage;
    importSubmitting = true;
    error = '';
    message = '';
    try {
      const body: Record<string, unknown> = {
        dockerfile: dockerfileText,
        layer_prefix: importForm.layer_prefix.trim(),
      };
      if (importForm.profile_name.trim()) body.profile_name = importForm.profile_name.trim();
      const consumer = buildDockerfileConsumer();
      if (consumer) body.consumer = consumer;

      const result = await api.post<LayerImportJob>(
        '/api/v1/palimpsest/builds/dockerfile',
        body,
        token,
        projectId,
      );
      if (generation !== consumerScopeGeneration) return;
      if (draft === dockerfileUsage) dockerfileUsage = defaultUsageDraft();
      importJobs = [result, ...importJobs.filter(job => job.id !== result.id)];
      selectedImportId = result.id;
      message = t('toast.buildStarted', { id: result.id, profile: result.profile_name });
      dockerfilePlan = null;
      await Promise.allSettled([loadImportJobs(true), loadBuilds(true), loadConsumes(true), loadArtifacts(true), loadProfiles(true)]);
    } catch (e) {
      if (generation === consumerScopeGeneration) error = e instanceof ApiError ? t('error.buildStart', { detail: e.message }) : t('error.network');
    } finally {
      if (generation === consumerScopeGeneration) importSubmitting = false;
    }
  }


  // ---------------------------------------------------------------------------
  // 빌드 상세 모달
  // ---------------------------------------------------------------------------

  async function openBuildDetail(build: LayerBuild) {
    selectedBuildId = build.id;
    detailOpen = true;
    buildDetail = null;
    detailCancelError = '';
  }

  async function loadBuildDetail(refresh = true) {
    if (!selectedBuildId) return;
    detailLoading = true;
    try {
      buildDetail = await api.get<LayerBuildDetail>(
        `/api/v1/admin/libraries/builds/${selectedBuildId}`,
        token,
        projectId,
        { refresh },
      );
    } catch { /* 이전 값 유지 */ } finally {
      detailLoading = false;
    }
  }

  async function cancelBuild() {
    if (!selectedBuildId || detailCancelling) return;
    detailCancelling = true;
    detailCancelError = '';
    try {
      await api.post(`/api/v1/admin/libraries/builds/${selectedBuildId}/cancel`, {}, token, projectId);
      await Promise.allSettled([loadBuildDetail(), loadBuilds(true)]);
    } catch (e) {
      detailCancelError = e instanceof ApiError ? e.message : t('error.cancel');
    } finally {
      detailCancelling = false;
    }
  }

  $effect(() => {
    if (detailOpen && selectedBuildId) {
      loadBuildDetail();
    } else {
      buildDetail = null;
    }
  });

  createAutoRefresh(async () => {
    if (detailOpen && selectedBuildId && detailIsActive) await loadBuildDetail(false);
  }, { storageKey: 'admin-library-build-detail', defaultInterval: 10, invokeOnMount: false });

  // ---------------------------------------------------------------------------
  // 소비 상세 모달
  // ---------------------------------------------------------------------------

  async function openConsumeDetail(c: LayerConsume) {
    selectedConsumeId = c.id;
    consumeDetailOpen = true;
    consumeDetail = null;
  }

  async function loadConsumeDetail() {
    if (!selectedConsumeId) return;
    consumeDetailLoading = true;
    try {
      consumeDetail = await api.get<LayerConsume>(
        `/api/v1/admin/libraries/consumes/${selectedConsumeId}`,
        token,
        projectId,
        { refresh: true },
      );
    } catch { /* 무시 */ } finally {
      consumeDetailLoading = false;
    }
  }

  $effect(() => {
    if (consumeDetailOpen && selectedConsumeId) {
      loadConsumeDetail();
    } else {
      consumeDetail = null;
    }
  });

  // ---------------------------------------------------------------------------
  // 아티팩트 삭제
  // ---------------------------------------------------------------------------

  async function openDeletePreview(artifact: LayerArtifact) {
    deleteModalOpen = true;
    deletePreview = null;
    deleteError = '';
    deleteLoading = true;
    try {
      deletePreview = await api.get<LayerDeletePreview>(
        `/api/v1/admin/libraries/artifacts/${artifact.id}/delete-preview`,
        token,
        projectId,
        { refresh: true },
      );
    } catch (e) {
      deleteError = e instanceof ApiError ? e.message : t('error.deletePreview');
    } finally {
      deleteLoading = false;
    }
  }

  async function executeDeleteArtifact() {
    if (!deletePreview?.can_delete || deleteSubmitting) return;
    deleteSubmitting = true;
    deleteError = '';
    try {
      await api.delete(`/api/v1/admin/libraries/artifacts/${deletePreview.artifact.id}`, token, projectId);
      message = t('toast.artifactDeleted', { id: deletePreview.artifact.id, name: deletePreview.artifact.name });
      deleteModalOpen = false;
      deletePreview = null;
      await Promise.allSettled([loadArtifacts(true), loadProfiles(true)]);
    } catch (e) {
      deleteError = e instanceof ApiError ? e.message : t('error.delete');
    } finally {
      deleteSubmitting = false;
    }
  }

  // ---------------------------------------------------------------------------
  // 유틸
  // ---------------------------------------------------------------------------

  function fmtRelative(iso: string | null | undefined): string {
    if (!iso) return '—';
    const utcIso = iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z';
    const ms = Date.now() - new Date(utcIso).getTime();
    const s = Math.floor(ms / 1000);
    if (s < 60) return t('time.secondsAgo', { count: s });
    const m = Math.floor(s / 60);
    if (m < 60) return t('time.minutesAgo', { count: m });
    const h = Math.floor(m / 60);
    if (h < 24) return t('time.hoursAgo', { count: h });
    return t('time.daysAgo', { count: Math.floor(h / 24) });
  }

  // timezone 없는 ISO 문자열을 UTC로 강제 해석 (서버가 naive datetime을 반환할 경우 대비)
  function parseISO(iso: string): Date {
    const hasZone = iso.endsWith('Z') || iso.includes('+') || /[+-]\d{2}:\d{2}$/.test(iso);
    return new Date(hasZone ? iso : iso + 'Z');
  }

  function normalizeUbuntuBase(value: string | null | undefined): string {
    if (!value || value === 'ubuntu-24.04-server-2026-04-15') return 'ubuntu-24.04';
    return value;
  }

  function fmtDate(iso: string | null | undefined): string {
    if (!iso) return '—';
    return parseISO(iso).toLocaleString(intlLocale());
  }

  function elapsed(started: string | null | undefined): string {
    if (!started) return '—';
    const ms = Date.now() - parseISO(started).getTime();
    const s = Math.floor(ms / 1000);
    if (s < 60) return t('time.seconds', { count: s });
    const m = Math.floor(s / 60);
    if (m < 60) return t('time.minutesSeconds', { minutes: m, seconds: s % 60 });
    return t('time.hoursMinutes', { hours: Math.floor(m / 60), minutes: m % 60 });
  }


  function artifactChainLabel(artifact: LayerArtifact | ArtifactSummary): string {
    const chain = 'lineage' in artifact && artifact.lineage?.length
      ? artifact.lineage
      : [artifact as ArtifactSummary];
    return chain.map(a => `${a.name}#${a.id}`).join(' → ');
  }

  function ubuntuBaseText(base: string | null | undefined): string {
    const normalized = normalizeUbuntuBase(base);
    if (normalized === 'ubuntu-18.04') return 'Ubuntu 18.04';
    if (normalized === 'ubuntu-20.04') return 'Ubuntu 20.04';
    if (normalized === 'ubuntu-22.04') return 'Ubuntu 22.04';
    if (normalized === 'ubuntu-24.04') return 'Ubuntu 24.04';
    return normalized;
  }

  function baseImageForId(id: string | null | undefined): LayerBaseImage | null {
    return baseImages.find(image => image.id === id) ?? null;
  }

  function shortId(id: string | null | undefined): string {
    return id ? `${id.slice(0, 8)}…` : '—';
  }

  function baseImageLabel(image: LayerBaseImage): string {
    return t('image.metadata', { name: image.name, base: ubuntuBaseText(image.ubuntu_base), id: shortId(image.id), disk: image.min_disk || 0, visibility: image.visibility });
  }

  function artifactBaseImageLabel(item: { ubuntu_base?: string | null; base_image_id?: string | null; base_image_name?: string | null; base_image_min_disk?: number | null; base_image_visibility?: string | null }): string {
    const image = baseImageForId(item.base_image_id ?? null);
    if (image) return baseImageLabel(image);
    if (item.base_image_id) return t('image.artifactMetadata', { name: item.base_image_name || shortId(item.base_image_id), base: ubuntuBaseText(item.ubuntu_base), id: shortId(item.base_image_id), hasDisk: item.base_image_min_disk ? 'yes' : 'no', disk: item.base_image_min_disk ?? 0, hasVisibility: item.base_image_visibility ? 'yes' : 'no', visibility: item.base_image_visibility ?? '' });
    return ubuntuBaseText(item.ubuntu_base);
  }

  function ubuntuBaseLabel(item: { ubuntu_base?: string | null }): string {
    return ubuntuBaseText(item.ubuntu_base);
  }
  function packageLabel(artifact: LayerArtifact | ArtifactSummary): string {
    if (artifact.kind === 'system' || artifact.kind === 'nvidia') {
      const prefix = artifact.kind === 'nvidia' ? 'nvidia' : 'apt';
      return artifact.apt_packages?.length ? `${prefix}: ${artifact.apt_packages.join(', ')}` : '—';
    }
    const packages = artifact.requested_packages?.length ? artifact.requested_packages : artifact.pip_packages;
    return packages?.length ? `pip: ${packages.join(', ')}` : '—';
  }

  function buildPackageLabel(build: LayerBuild): string {
    if (build.kind === 'system') {
      return build.apt_packages?.length ? `apt: ${build.apt_packages.join(', ')}` : '—';
    }
    if (build.kind === 'nvidia') {
      return build.apt_packages?.length ? `nvidia: ${build.apt_packages.join(', ')}` : t('labels.nvidiaHook');
    }
    return build.pip_packages?.length ? `pip: ${build.pip_packages.join(', ')}` : '—';
  }
  let profileSearch = $state(''), artifactSearch = $state(''), importSearch = $state(''), buildSearch = $state(''), consumeSearch = $state('');
  const profileColumns = $derived<TableColumn<LayerProfile>[]>([
    { key: 'name', label: t('columns.name'), value: row => row.name },
    { key: 'chain', label: t('columns.layerChain'), value: row => row.layers.join(' → ') },
    { key: 'active', label: t('columns.activeConsumes'), value: row => blockingConsumesForProfile(row.name).length },
    { key: 'published', label: t('publication.public'), value: row => row.is_published, format: value => t(value ? 'publication.public' : 'publication.private') },
  ]);
  const profileView = createTableView({ rows: () => profiles, columns: () => profileColumns, search: () => profileSearch, locale: intlLocale });
  const artifactColumns = $derived<TableColumn<LayerArtifact>[]>([
    { key: 'name', label: t('columns.artifact'), value: row => row.name },
    { key: 'lineage', label: t('columns.lineage'), value: row => artifactChainLabel(row) },
    { key: 'packages', label: t('columns.packages'), value: row => packageLabel(row) },
    { key: 'deletion', label: t('columns.deletion'), value: row => row.can_delete, format: (_value, row) => row.can_delete ? t('artifacts.deletable') : t('artifacts.blocked', { count: row.delete_blockers.length }) },
  ]);
  const artifactView = createTableView({ rows: () => artifacts, columns: () => artifactColumns, search: () => artifactSearch,
    searchable: row => [String(row.id), row.name, row.kind, row.python_version ?? '', ubuntuBaseLabel(row), artifactChainLabel(row), packageLabel(row)], locale: intlLocale });
  const importColumns = $derived<TableColumn<LayerImportJob>[]>([
    { key: 'id', label: 'ID', value: row => row.id },
    { key: 'profile', label: t('columns.profileEnglish'), value: row => row.profile_name },
    { key: 'base', label: t('columns.baseImage'), value: row => row.base_image_name || row.base_image_id },
    { key: 'status', label: t('columns.statusEnglish'), value: row => row.status },
  ]);
  const importView = createTableView({ rows: () => importJobs, columns: () => importColumns, search: () => importSearch, locale: intlLocale });
  const buildColumns = $derived<TableColumn<LayerBuild>[]>([
    { key: 'name', label: t('columns.layerName'), value: row => row.layer_name },
    { key: 'kind', label: t('columns.kindPython'), value: row => [row.kind, row.python_version, ubuntuBaseLabel(row)].filter(Boolean).join(' · '),
      filterValues: row => [[row.kind, row.python_version ?? '', row.ubuntu_base].join('\n')],
      format: (_value, row) => [row.kind, row.python_version, ubuntuBaseLabel(row)].filter(Boolean).join(' · ') },
    { key: 'status', label: t('columns.status'), value: row => row.status },
    { key: 'step', label: t('columns.step'), value: row => row.progress_step },
    { key: 'progress', label: t('columns.progress'), value: row => row.progress_pct },
    { key: 'vm', label: t('labels.vm'), value: row => row.server_id },
    { key: 'started', label: t('columns.started'), value: row => row.started_at ? Date.parse(row.started_at) : null, format: (_value, row) => fmtDate(row.started_at) },
  ]);
  const buildView = createTableView({ rows: () => builds, columns: () => buildColumns, search: () => buildSearch,
    searchable: row => [row.layer_name, row.status, row.kind, row.python_version ?? '', row.progress_step, row.server_id ?? '', buildPackageLabel(row), ubuntuBaseLabel(row)], locale: intlLocale });
  const consumeColumns = $derived<TableColumn<LayerConsume>[]>([
    { key: 'name', label: t('columns.serverName'), value: row => row.server_name },
    { key: 'profile', label: t('columns.profile'), value: row => row.profile_name },
    { key: 'status', label: t('columns.status'), value: row => row.status },
    { key: 'server', label: t('columns.serverId'), value: row => row.server_id },
    { key: 'created', label: t('columns.created'), value: row => row.created_at ? Date.parse(row.created_at) : null, format: (_value, row) => fmtDate(row.created_at) },
  ]);
  const consumeView = createTableView({ rows: () => consumes, columns: () => consumeColumns, search: () => consumeSearch, locale: intlLocale });

</script>

{#snippet libraryTableState(count: number, empty?: string, failure?: string)}
  {#if failure}<Alert tone="danger">{failure}</Alert>
  {:else if loading && !count}<LoadingState variant="surface" />
  {:else}<p class="p-4 text-sm text-ink-2">{count ? commonText('table.noMatches') : empty ?? commonText('table.noMatches')}</p>
  {/if}
{/snippet}


<PageShell class="flex flex-col h-full min-h-0 overflow-auto bg-surface-base text-ink-1">
  <div data-tour="admin-library-header">
    <PageHeader title={t('page.title')} breadcrumb="Palimpsest" subtitle={t('page.subtitle')}>
      {#snippet actions()}
        <TutorialStartButton tour="admin-library" compactOnMobile />
        {#if workspace !== 'studio'}<Button variant="primary" onclick={() => openWorkspace('studio')}>{t('workspace.createBuild')}</Button>{/if}
        <Button variant="secondary" href="/palimpsest/packages">{t('actions.projectPackages')}</Button>
        <Button variant="secondary" onclick={() => loadAll(true)}>{t('actions.refresh')}</Button>
      {/snippet}
    </PageHeader>
  </div>
  <div data-tour="admin-library-ready"><Tabs id="library-workspace-tabs" value={workspace} items={workspaceTabs} ariaLabel={t('workspace.label')} onchange={(value) => openWorkspace(value)} class="mb-5" /></div>
    <div id="library-catalog" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-catalog" hidden={workspace !== 'catalog'}>
      <PalimpsestCatalogPanel onbundle={(name) => { selectedProfileId = profiles.find(profile => profile.name === name)?.id ?? null; openWorkspace('profiles'); }} />
    </div>

  {#if error}
    <Alert tone="danger" class="mb-4">{error}</Alert>
  {/if}
  {#if message}
    <Alert tone="success" class="mb-4">{message}</Alert>
  {/if}

  {#if workspace === 'studio'}
    {#if loading}<LoadingState variant="surface" />
    {:else}
    <div id="library-studio" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-studio" class="mb-8">
      <section class="min-w-0 bg-surface-raised border border-line rounded-lg p-5" data-tour="admin-library-import">
        <div class="flex items-center justify-between mb-1">
          <h2 class="text-sm font-semibold text-ink-0">{t('studio.title')}</h2>
          <span class="text-xs px-2 py-0.5 rounded bg-surface-base border border-line-2 text-ink-2 font-mono">{t('studio.adminOnly')}</span>
        </div>
        <p class="text-xs text-ink-2 mb-3">
          {t('studio.description')}
        </p>
        {#if !editorVisible}
          <div class="max-w-2xl space-y-4" data-testid="palimpsest-build-source">
            <h3 class="text-sm font-semibold">{t('source.title')}</h3>
            <p class="text-sm text-ink-2">{t('source.help')}</p>
            <ToggleGroup value={sourceKind} options={[
              { value: 'image', label: t('source.image') },
              { value: 'profile', label: t('source.profile') },
              { value: 'dockerfile', label: t('source.document') },
            ]} ariaLabel={t('source.title')} onchange={(value) => { resetSourceChoice(); sourceKind = value as typeof sourceKind; }} />
            {#if sourceKind === 'image'}
              <label class="block text-sm text-ink-2" for="palimpsest-base-image">{t('source.chooseImage')}</label>
              <SearchSelect id="palimpsest-base-image" value={sourceImageId} options={baseImages.filter(image => image.status.toLowerCase() === 'active').map(image => ({ value: image.id, label: image.name, description: `${image.id} · ${image.ubuntu_base} · ${image.min_disk} GiB` }))} onchange={(value) => { resetSourceChoice(); sourceImageId = value; }} disabled={sourceLoading} />
              {#if baseImagesError}<Alert tone="danger">{baseImagesError}</Alert>{:else if baseImages.length === 0}<Alert tone="info">{t('source.imagesEmpty')}</Alert>{/if}
              <Button variant="secondary" size="sm" onclick={() => loadBaseImages(true)} disabled={sourceLoading}>{t('actions.refresh')}</Button>
            {:else if sourceKind === 'profile'}
              <label class="block text-sm text-ink-2" for="palimpsest-base-profile">{t('source.profile')}</label>
              <SearchSelect id="palimpsest-base-profile" value={sourceProfileId} options={profiles.map(profile => ({ value: String(profile.id), label: profile.name, description: profile.layers.join(' → ') }))} onchange={(value) => { resetSourceChoice(); sourceProfileId = value; }} disabled={sourceLoading} />
              <p class="text-sm text-ink-2">{t('source.profileHelp')}</p>
            {:else}
              <p class="text-sm text-ink-2">{t('source.documentHelp')}</p>
            {/if}
            {#if sourceError}<Alert tone="danger">{sourceError}</Alert>{/if}
            {#if sourceLint && !sourceLint.valid}<DockerfileLintPanel lint={sourceLint} loading={false} requestError="" />{/if}
            <div class="flex flex-wrap gap-2">
              <Button variant="primary" onclick={chooseBuildSource} disabled={sourceLoading || !token || (sourceKind === 'image' && !sourceImageId) || (sourceKind === 'profile' && !sourceProfileId)}>{#if sourceLoading}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{sourceLoading ? t('source.checking') : t('source.continue')}</Button>
              {#if editorReady}<Button variant="secondary" onclick={() => openWorkspace('studio', true)}>{t('source.resume')}</Button>{/if}
              <Button variant="secondary" href={workspaceHref('builds')}>{t('workspace.builds')}</Button>
            </div>
          </div>
        {:else}
          <Button variant="secondary" size="sm" class="mb-4" onclick={() => openWorkspace('studio')}>{t('source.change')}</Button>

        <!-- 모드 선택 탭 -->
        <ToggleGroup
          value={dockerfileMode}
          options={dockerfileModeOptions}
          onchange={(value) => {
            ++dockerfileAuthoringRevision;
            dockerfileFetching = false;
            dockerfileMode = value as DockerfileInputMode;
          }}
          size="sm"
          fullWidth
          ariaLabel={t('studio.inputMode')}
          class="mb-4"
        />

        <div class="space-y-3">
          {#if dockerfileMode === 'url'}
            <div>
              <label class="block text-xs text-ink-2 mb-1" for="dockerfile-fetch-url">{t('url.label')}</label>
              <div class="flex gap-2">
                <input
                  id="dockerfile-fetch-url"
                  type="url"
                  placeholder={t('url.placeholder')}
                  bind:value={dockerfileUrl}
                  oninput={() => { ++dockerfileAuthoringRevision; dockerfileFetching = false; }}
                  class="flex-1 bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
                />
                <button
                  type="button"
                  onclick={fetchDockerfileFromUrl}
                  disabled={dockerfileFetching || !dockerfileUrl.trim()}
                  class="px-3 py-2 bg-action-warm hover:bg-action-warm-hover disabled:bg-surface-selected disabled:text-ink-3 disabled:cursor-not-allowed text-action-on-warm text-xs font-medium rounded-lg transition-colors whitespace-nowrap"
                >
                  {#if dockerfileFetching}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{dockerfileFetching ? t('url.fetching') : t('url.fetch')}
                </button>
              </div>
              {#if dockerfileFetchError}
                <Alert tone="danger" class="mt-2">{dockerfileFetchError}</Alert>
              {:else}
                <p class="mt-1 text-xs text-ink-2">{t('url.help')}</p>
              {/if}
            </div>
          {/if}

          {#if dockerfileMode === 'upload'}
            <div>
              <label class="block text-xs text-ink-2 mb-1" for="dockerfile-file-upload">{t('upload.label')}</label>
              <div class="border-2 border-dashed border-line-2 hover:border-action-warm rounded-lg p-4 text-center bg-surface-base transition-colors">
                <input
                  id="dockerfile-file-upload"
                  type="file"
                  accept=".dockerfile,Dockerfile,text/*"
                  onchange={handleDockerFileUpload}
                  class="block w-full text-xs text-ink-2 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-medium file:bg-surface-selected file:text-ink-0 hover:file:bg-surface-selected/80 cursor-pointer"
                />
                {#if uploadedFileName}
                  <p class="mt-2 text-xs text-warm-text font-mono">{t('upload.selected', { filename: uploadedFileName })}</p>
                {:else}
                  <p class="mt-2 text-xs text-ink-2">{t('upload.help')}</p>
                {/if}
              </div>
            </div>
          {/if}

          {#if dockerfileMode === 'editor' || (dockerfileMode !== 'github' && dockerfileText)}
            <div>
              <div class="flex items-center justify-between mb-1">
                <label class="block text-xs text-ink-2" for="dockerfile-editor-text">
                  {t('studio.body', { filename: uploadedFileName ? `(${uploadedFileName})` : '' })}
                </label>
              </div>
              <textarea
                id="dockerfile-editor-text"
                rows="6"
                bind:value={dockerfileText}
                oninput={() => ++dockerfileAuthoringRevision}
                placeholder="FROM ubuntu:24.04&#10;RUN apt-get update && apt-get install -y curl&#10;ENV APP_ENV=production&#10;WORKDIR /app"
                class="w-full bg-surface-base border border-line-2 rounded-lg p-2.5 text-xs text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm font-mono resize-y"
              ></textarea>
              <p class="mt-0.5 text-xs text-ink-2">{t('studio.syntaxHelp', { ubuntuTags: 'ubuntu:18.04|20.04|22.04|24.04', layerRef: 'palimpsest/<name>@sha256:…' })}</p>
            </div>
          {/if}
          {#if dockerfileMode === 'upload' && dockerfileFetchError}<Alert tone="danger">{dockerfileFetchError}</Alert>{/if}

          {#if dockerfileMode === 'github'}
            <div>
              <label class="block text-xs text-ink-2 mb-1" for="dockerfile-github-url">{t('github.url')}</label>
              <input
                id="dockerfile-github-url"
                type="url"
                placeholder="https://github.com/org/repo"
                bind:value={importForm.github_url}
                class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
              />
            </div>
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label class="block text-xs text-ink-2 mb-1" for="dockerfile-ref">{t('github.commit')}</label>
                <input
                  id="dockerfile-ref"
                  type="text"
                  placeholder={t('github.commitPlaceholder')}
                  bind:value={importForm.ref}
                  class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
                />
              </div>
              <div>
                <label class="block text-xs text-ink-2 mb-1" for="dockerfile-path">{t('github.path')}</label>
                <input
                  id="dockerfile-path"
                  type="text"
                  bind:value={importForm.dockerfile_path}
                  class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
                />
              </div>
            </div>
            <p class="text-xs text-ink-2">{t('github.help')}</p>
            {#if importForm.ref && !pinnedCommitValid}
              <p class="text-xs text-red-300">{t('github.invalidCommit')}</p>
            {/if}
          {/if}

          <!-- 공통 레이어 빌드 옵션 -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label class="block text-xs text-ink-2 mb-1" for="dockerfile-layer-prefix">{t('form.prefix')}</label>
              <input
                id="dockerfile-layer-prefix"
                type="text"
                placeholder={t('form.prefixPlaceholder')}
                bind:value={importForm.layer_prefix}
                class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
              />
            </div>
            <div>
              <label class="block text-xs text-ink-2 mb-1" for="dockerfile-profile-name">{t('form.profile')}</label>
              <input
                id="dockerfile-profile-name"
                type="text"
                placeholder={t('form.profilePlaceholder')}
                bind:value={importForm.profile_name}
                class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 placeholder-ink-3 focus:outline-none focus:border-action-warm"
              />
            </div>
          </div>
          <ToggleGroup value={dockerfileTarget} options={dockerfileTargetOptions} onchange={(value) => dockerfileTarget = value as DockerfileExecutionTarget} size="sm" fullWidth ariaLabel={t('execution.label')} />
          {#if dockerfileTarget === 'instance'}
            <div class="grid grid-cols-1 md:grid-cols-2 gap-3 p-3 bg-surface-base border border-line-2 rounded-lg" aria-label={t('consumer.settings')}>
              <p class="md:col-span-2 text-xs text-ink-2">{t('consumer.help')}</p>
              {#if consumerFlavorsLoading}<div class="md:col-span-2"><LoadingState variant="inline" /></div>{/if}
              {#if consumerFlavorError}<div class="md:col-span-2"><Alert tone="danger">{consumerFlavorError}</Alert><Button variant="secondary" size="sm" onclick={loadConsumerFlavors}>{t('actions.refresh')}</Button></div>{/if}
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-flavor">{t('consumer.flavor')}</label><SearchSelect id="dockerfile-consumer-flavor" value={dockerfileConsumer.flavor_id} options={consumerFlavors.map(item => ({ value: item.id, label: item.name, description: `${item.id} · ${item.vcpus} vCPU · ${item.ram} MiB` }))} onchange={(value) => { dockerfileConsumer.flavor_id = value; }} disabled={importSubmitting || consumerFlavorsLoading} /></div>
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-server">{t('consumer.server')}</label><input id="dockerfile-consumer-server" type="text" bind:value={dockerfileConsumer.server_name} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-network">{t('consumer.network')}</label><input id="dockerfile-consumer-network" type="text" bind:value={dockerfileConsumer.network_id} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-keypair">{t('consumer.keypair')}</label><select id="dockerfile-consumer-keypair" bind:value={dockerfileConsumer.key_name} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0"><option value="">{t('form.noSelection')}</option>{#each keypairs as kp}<option value={kp.name}>{kp.name}</option>{/each}</select></div>
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-user">{t('consumer.user')}</label><input id="dockerfile-consumer-user" type="text" bind:value={dockerfileConsumer.ssh_username} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
              <div><label class="block text-xs text-ink-2 mb-1" for="dockerfile-consumer-pubkey">{t('consumer.publicKey')}</label><textarea id="dockerfile-consumer-pubkey" rows="2" bind:value={dockerfileConsumer.ssh_public_key} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 font-mono"></textarea></div>
              {#if dockerfileScheduleRequired}
                <section class="min-w-0 space-y-3 md:col-span-2" aria-label={usageText('title')}>
                  <h3 class="text-sm font-semibold">{usageText('title')}</h3>
                  <p class="text-sm text-ink-2">{usageText('required')}</p>
                  <UsageScheduleFields admin value={dockerfileUsage} onchange={(value) => dockerfileUsage = value} disabled={importSubmitting} idPrefix="dockerfile-usage" />
                </section>
              {/if}
            </div>
          {/if}
          {#if dockerfileMode !== 'github'}
            <DockerfileLintPanel lint={dockerfileLint} loading={lintLoading} requestError={lintError} />
          {/if}

          <!-- 빌드 계획 미리보기 결과 표시 -->
          {#if planError}
            <Alert tone="danger">
              <RichText segments={t.rich('plan.error', { detail: planError })} classes={{ strong: 'font-semibold' }} />
            </Alert>
          {/if}

          {#if dockerfilePlan}
            <div class="p-3 bg-surface-base border border-line-2 rounded-lg space-y-2 text-xs">
              <div class="flex items-center justify-between">
                <span class="font-semibold text-ink-0">{t('plan.title')}</span>
                <span class="text-ink-2 font-mono">{dockerfilePlan.ubuntu_base}</span>
              </div>
              <div class="text-ink-2 font-mono truncate" title={dockerfilePlan.dockerfile_digest}>
                {t('plan.digest', { digest: dockerfilePlan.dockerfile_digest.slice(0, 20) })}
              </div>
              <p class="text-state-success">{t('plan.cached', { artifacts: dockerfilePlan.cached_artifact_ids.map(id => `#${id}`).join(', ') || t('labels.none') })}</p>
              <div class="space-y-1 max-h-36 overflow-y-auto">
                {#each dockerfilePlan.steps as step, idx}
                  <div class="flex items-center justify-between gap-2 p-1.5 rounded bg-surface-sunken border border-line-2">
                    <div class="flex items-center gap-1.5 min-w-0">
                      <span class="font-semibold text-ink-1">#{idx + 1}</span>
                      <span class="px-1.5 py-0.5 rounded font-mono text-xs bg-surface-selected text-ink-0">{step.instruction}</span>
                      <span class="font-mono text-ink-2 truncate max-w-xs">{step.args}</span>
                    </div>
                      <span class="text-xs text-warm-text font-mono whitespace-nowrap">{t('plan.newBuild')}</span>
                  </div>
                {/each}
              </div>
            </div>
          {/if}

          <!-- 액션 버튼 -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
            {#if dockerfileMode !== 'github'}
              <Button
                variant="secondary"
                size="sm"
                onclick={previewDockerfilePlan}
                disabled={planLoading || lintLoading || dockerfileFetching || !dockerfileText.trim() || !importForm.layer_prefix.trim() || (dockerfileLint !== null && !dockerfileLint.valid)}
                class="w-full"
              >
                {#if planLoading}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{planLoading ? t('plan.calculating') : t('plan.preview')}
              </Button>
              <Button
                variant="primary"
                size="sm"
                onclick={submitInlineDockerfileBuild}
                disabled={importSubmitting || lintLoading || dockerfileFetching || !dockerfileConsumerReady || !dockerfileText.trim() || !importForm.layer_prefix.trim() || (dockerfileLint !== null && !dockerfileLint.valid)}
                class="w-full"
              >
                {#if importSubmitting}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{importSubmitting ? t('build.starting') : t('build.start')}
              </Button>
            {:else}
              <Button
                variant="accent"
                size="sm"
                onclick={submitDockerfileImport}
                disabled={importSubmitting || !dockerfileConsumerReady || !pinnedCommitValid || !importForm.github_url.trim() || !importForm.layer_prefix.trim()}
                class="w-full sm:col-span-2"
              >
                {#if importSubmitting}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{importSubmitting ? t('import.starting') : t('import.start')}
              </Button>
            {/if}
          </div>

        </div>
        <Button variant="secondary" class="mt-4" href={workspaceHref('builds')}>{t('workspace.builds')}</Button>
        {/if}
      </section>

    </div>
    {/if}
    {/if}

    <!-- ---------------------------------------------------------------------- -->
    <!-- 프로필 구성 카드                                                        -->
    <!-- ---------------------------------------------------------------------- -->
    {#if workspace === 'profiles'}
    <div id="library-profiles" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-profiles" class="mb-8">
      <section id="palimpsest-managed-profiles" class="bg-surface-sunken border border-line-2 rounded-xl p-5" data-tour="admin-library-profile">
        <h2 class="text-sm font-semibold text-ink-0 mb-1">{t('profiles.title')}</h2>
        <p class="text-xs text-ink-2 mb-4">
          {t('profiles.help')}
        </p>
        {#if profileDeleteError}
          <Alert tone="danger" class="mb-3">{profileDeleteError}</Alert>
        {/if}
        {#if profileMessage}
          <Alert tone="success" class="mb-3">{profileMessage}</Alert>
        {/if}
        {#if selectedHistoricalProfile}
          <div class="mb-3 p-3 border border-line-2 rounded text-xs" aria-label={t('profiles.selected')}>
            <p class="font-mono">#{selectedHistoricalProfile.id} {selectedHistoricalProfile.name}</p>
            <p>{selectedHistoricalProfile.layers.join(' → ')}</p>
            <p>{t('profiles.timestamps', { created: fmtDate(selectedHistoricalProfile.created_at), updated: fmtDate(selectedHistoricalProfile.updated_at) })}</p>
          </div>
        {/if}
        <RegexSearch id="library-profile-regex" bind:value={profileSearch} />
        <TableViewControls view={profileView} class={profiles.length ? 'lg:hidden' : ''} />
        <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
              <div class="pt-3 border-t border-line-2">
                <p class="text-xs text-ink-2 mb-2">{t('summary.profiles')}</p>
                <ResponsiveTable>{#snippet cards()}{#if !profileView.rows.length}{@render libraryTableState(profiles.length)}{/if}{#each profileView.rows as profile (profile.id)}{@const blockers = blockingConsumesForProfile(profile.name)}<CompactResourceCard>
                  <div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">{profile.name}</h3><span class="text-xs">{profile.is_published ? t('publication.public') : t('publication.private')}</span></div><p class="text-xs">{t('columns.activeConsumes')}: {blockers.length}</p>
                  {#snippet details()}<p class="text-xs">{t('columns.layerChain')}: {profile.layers.join(' → ')}</p>{/snippet}
                  {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => selectedProfileId = profile.id}>{t('actions.details')}</Button><Button variant="secondary" size="sm" onclick={() => setProfilePublication(profile, !profile.is_published)} disabled={publicationUpdating === `profile:${profile.name}`}>{#if publicationUpdating === `profile:${profile.name}`}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{publicationUpdating === `profile:${profile.name}` ? t('publication.changing') : (profile.is_published ? t('publication.private') : t('publication.public'))}</Button><Button variant="danger-outline" size="sm" onclick={() => deleteProfile(profile)} disabled={blockers.length > 0 || profileDeletingName === profile.name} title={blockers.length > 0 ? t('profiles.deleteBlocked') : t('profiles.delete')}>{#if profileDeletingName === profile.name}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{profileDeletingName === profile.name ? t('actions.deleting') : t('actions.delete')}</Button>{/snippet}
                </CompactResourceCard>{/each}{/snippet}
                <div class="overflow-x-auto border border-line-2 rounded-lg">
                  <table class="w-full text-xs">
                    <thead>
                      <tr class="text-ink-2 bg-surface-base/80">
                        {#each profileView.columns as column (column.key)}<TableColumnHeader view={profileView} columnKey={column.key} />{/each}
                        <th class="px-3 py-2"></th>
                      </tr>
                    </thead>
                    <tbody class="divide-y divide-line/50">
                      {#if !profileView.rows.length}<TablePlaceholderRow colspan={profileView.columns.length + 1}>{@render libraryTableState(profiles.length)}</TablePlaceholderRow>{/if}
                      {#each profileView.rows as profile (profile.id)}
                        {@const blockers = blockingConsumesForProfile(profile.name)}
                        <tr in:rowEnter out:rowExit use:rowChanged={profile}>
                          <td class="px-3 py-2 font-mono text-ink-1">{profile.name}</td>
                          <td class="px-3 py-2 text-ink-2">{profile.layers.join(' → ')}</td>
                          <td class="px-3 py-2 text-ink-2">{blockers.length}</td>
                          <td class="px-3 py-2">
                            <span class="{profile.is_published ? 'text-warm-text' : 'text-ink-2'}">{profile.is_published ? t('publication.public') : t('publication.private')}</span>
                          </td>
                          <td class="px-3 py-2">
                            <div class="flex justify-end gap-2">
                              <button
                                onclick={() => selectedProfileId = profile.id}
                                class="px-2 py-1 rounded border border-line-2 text-ink-2 hover:border-gray-400 transition-colors"
                              >
                                {t('actions.details')}
                              </button>
                              <button
                                type="button"
                                onclick={() => setProfilePublication(profile, !profile.is_published)}
                                disabled={publicationUpdating === `profile:${profile.name}`}
                                class="px-2 py-1 rounded border border-action-warm text-warm-text hover:border-action-warm disabled:border-line-2 disabled:text-ink-3 disabled:cursor-not-allowed transition-colors"
                              >
                                {#if publicationUpdating === `profile:${profile.name}`}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{publicationUpdating === `profile:${profile.name}` ? t('publication.changing') : (profile.is_published ? t('publication.private') : t('publication.public'))}
                              </button>
                              <button
                                type="button"
                                onclick={() => deleteProfile(profile)}
                                disabled={blockers.length > 0 || profileDeletingName === profile.name}
                                title={blockers.length > 0 ? t('profiles.deleteBlocked') : t('profiles.delete')}
                                class="px-2 py-1 rounded border border-red-800 text-red-300 hover:border-red-500 disabled:border-line-2 disabled:text-ink-3 disabled:cursor-not-allowed transition-colors"
                              >
                                {#if profileDeletingName === profile.name}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{profileDeletingName === profile.name ? t('actions.deleting') : t('actions.delete')}
                              </button>
                            </div>
                          </td>
                        </tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
                </ResponsiveTable>
              </div>
      </section>
    </div>
    {/if}

    <!-- ---------------------------------------------------------------------- -->
    <!-- 아티팩트 현황 / 삭제                                                    -->
    <!-- ---------------------------------------------------------------------- -->
    {#if workspace === 'artifacts'}
    <div id="library-artifacts" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-artifacts" class="mb-6" data-tour="admin-library-artifacts">
      <h3 class="text-xs font-semibold text-ink-2 uppercase tracking-wide mb-2">{t('artifacts.title')}</h3>
      <RegexSearch id="library-artifact-regex" bind:value={artifactSearch} />
      <TableViewControls view={artifactView} class={artifacts.length ? 'lg:hidden' : ''} />
      <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
        <ResponsiveTable>{#snippet cards()}{#if !artifactView.rows.length}{@render libraryTableState(artifacts.length, t('artifacts.empty'))}{/if}{#each artifactView.rows as a (a.id)}<CompactResourceCard>
          <div class="flex flex-wrap justify-between gap-2"><h4 class="text-sm font-medium">#{a.id} {a.name}</h4><span class="text-xs">{a.is_sealed ? t('artifacts.sealed') : t('artifacts.unsealed')}</span></div><p class="text-xs">{a.kind}{#if a.python_version} · py{a.python_version}{/if} · {a.can_delete ? t('artifacts.deletable') : t('artifacts.blocked', { count: a.delete_blockers.length })}</p>
          {#snippet details()}<p class="text-xs">{t('labels.ubuntu', { base: ubuntuBaseLabel(a) })}</p><p class="text-xs">{t('columns.lineage')}: {artifactChainLabel(a)}</p><p class="text-xs">{t('columns.packages')}: {packageLabel(a)}</p>{/snippet}
          {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => setArtifactPublication(a, !a.is_published)} disabled={!a.is_sealed || publicationUpdating === `artifact:${a.id}`} title={!a.is_sealed ? t('publication.sealedOnly') : (a.is_published ? t('publication.hide') : t('publication.show'))}>{#if publicationUpdating === `artifact:${a.id}`}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{publicationUpdating === `artifact:${a.id}` ? t('publication.changing') : (a.is_published ? t('publication.published') : t('publication.private'))}</Button><Button variant="danger-outline" size="sm" onclick={() => openDeletePreview(a)}>{t('artifacts.reviewDeletion')}</Button>{/snippet}
        </CompactResourceCard>{/each}{/snippet}
        <div class="bg-surface-sunken border border-line-2 rounded-xl overflow-hidden">
          <div class="max-h-80 overflow-y-auto">
            <table class="w-full text-sm">
              <thead>
                <tr class="text-xs text-ink-2 uppercase tracking-wide sticky top-0 z-10 bg-surface-sunken [box-shadow:inset_0_-1px_0_#374151]">
                  {#each artifactView.columns as column (column.key)}<TableColumnHeader view={artifactView} columnKey={column.key} />{/each}
                  <th class="px-4 py-2.5"></th>
                </tr>
              </thead>
              <tbody class="divide-y divide-line/50">
                {#if !artifactView.rows.length}<TablePlaceholderRow colspan={artifactView.columns.length + 1}>{@render libraryTableState(artifacts.length, t('artifacts.empty'))}</TablePlaceholderRow>{/if}
                {#each artifactView.rows as a (a.id)}
                  <tr class="hover:bg-surface-selected/30 transition-colors" in:rowEnter out:rowExit use:rowChanged={a}>
                    <td class="px-4 py-2.5">
                      <div class="font-mono text-ink-0">#{a.id} {a.name}</div>
                      <div class="mt-1 flex items-center gap-1.5 text-xs text-ink-2">
                        <span class="px-1.5 py-0.5 rounded {a.kind === 'uv' ? 'bg-surface-selected/60 text-warm-text' : 'bg-indigo-900/60 text-indigo-300'}">{a.kind}</span>
                        {#if a.python_version}<span>py{a.python_version}</span>{/if}
                        <span>{a.is_sealed ? t('artifacts.sealed') : t('artifacts.unsealed')}</span>
                      </div>
                      <div class="mt-0.5 text-xs text-ink-2 truncate" title={ubuntuBaseLabel(a)}>{t('labels.ubuntu', { base: ubuntuBaseLabel(a) })}</div>
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs font-mono hidden md:table-cell max-w-md truncate" title={artifactChainLabel(a)}>
                      {artifactChainLabel(a)}
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs hidden lg:table-cell max-w-xs truncate" title={packageLabel(a)}>
                      {packageLabel(a)}
                    </td>
                    <td class="px-4 py-2.5 text-xs">
                      {#if a.can_delete}
                        <span class="text-green-400">{t('artifacts.deletable')}</span>
                      {:else}
                        <span class="text-yellow-400">{t('artifacts.blocked', { count: a.delete_blockers.length })}</span>
                      {/if}
                    </td>
                    <td class="px-4 py-2.5 text-right">
                      <button
                        type="button"
                        onclick={() => setArtifactPublication(a, !a.is_published)}
                        disabled={!a.is_sealed || publicationUpdating === `artifact:${a.id}`}
                        class="mr-3 text-xs {a.is_published ? 'text-warm-text hover:text-warm-text-hover' : 'text-ink-2 hover:text-ink-0'} disabled:text-ink-3 disabled:cursor-not-allowed transition-colors"
                        title={!a.is_sealed ? t('publication.sealedOnly') : (a.is_published ? t('publication.hide') : t('publication.show'))}
                      >{#if publicationUpdating === `artifact:${a.id}`}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{publicationUpdating === `artifact:${a.id}` ? t('publication.changing') : (a.is_published ? t('publication.published') : t('publication.private'))}</button>
                      <button
                        type="button"
                        onclick={() => openDeletePreview(a)}
                        class="text-xs {a.can_delete ? 'text-red-400 hover:text-red-300' : 'text-yellow-400 hover:text-yellow-300'} transition-colors"
                      >{t('artifacts.reviewDeletion')}</button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        </div>
        </ResponsiveTable>
    </div>
    {/if}

    <!-- ---------------------------------------------------------------------- -->
    <!-- 빌드 현황 테이블                                                        -->
    <!-- ---------------------------------------------------------------------- -->
    {#if workspace === 'builds'}
    <div id="library-builds" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-builds" class="space-y-6">
          <!-- importJobs 테이블 -->
          <h3 class="text-sm font-semibold text-ink-0">{t('history.title')}</h3>
          {#if importLoadError && importView.rows.length}<Alert tone="danger">{importLoadError}</Alert>{/if}
          {#if selectedImport}
            {@const importRunning = !TERMINAL.has(selectedImport.status)}
            <section aria-label={t('history.selected')} class="p-3 border border-line-2 rounded-lg space-y-2 text-xs">
              <p class="font-mono">#{selectedImport.id} · {selectedImport.profile_name} · {selectedImport.source_type || 'github'}</p>
              <StatusChip status={selectedImport.status} />
              <p class="flex items-center gap-1.5">
                {#if importRunning}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
                <span>{selectedImport.progress_step || selectedImport.status} · {selectedImport.progress_pct}%</span>
              </p>
              <ProgressTrack
                value={selectedImport.progress_pct}
                label={t('history.progress')}
                tone={jobProgressTone(selectedImport.status)}
                active={importRunning}
              />
              {#if selectedImport.error_message}<Alert tone="danger">{selectedImport.error_message}</Alert>{/if}
              <p>{t('history.base', { image: selectedImport.base_image_name || selectedImport.base_image_id || selectedImport.ubuntu_base })}</p>
              {#if selectedImport.github_url}<p class="break-all">{selectedImport.github_url} · {selectedImport.commit_sha} · {selectedImport.dockerfile_path}</p>{/if}
              {#if selectedImport.dockerfile_digest}<p class="break-all">{t('history.digest', { digest: selectedImport.dockerfile_digest })}</p>{/if}
              <p>{t('history.artifactIds', { ids: selectedImport.artifact_ids?.map(id => `#${id}`).join(', ') || '—' })}</p>
              <p>{t('history.buildIds', { ids: selectedImport.build_ids?.map(id => `#${id}`).join(', ') || '—' })}</p>
              {#if selectedImport.consume_id || selectedImport.consumer_status || selectedImport.consumer_spec}
                <p>{t(selectedImport.consumer_spec ? 'history.consumeWithSpec' : 'history.consumeSummary', { id: selectedImport.consume_id ? `#${selectedImport.consume_id}` : t('history.reserved'), status: selectedImport.consumer_status || t('history.waiting'), name: selectedImport.consumer_spec?.server_name || t('history.autoName'), flavor: selectedImport.consumer_spec?.flavor_id ?? '' })}</p>
                {#if selectedImport.consume_id}
                  <button type="button" class="underline" onclick={() => { selectedConsumeId = selectedImport.consume_id!; consumeDetailOpen = true; }}>{t('history.consumeDetails', { id: selectedImport.consume_id })}</button>
                {/if}
              {/if}
              {#if selectedImport.status === 'complete' && selectedImport.dockerfile_digest && selectedImport.artifact_ids?.length}
                <Button variant="secondary" size="sm" onclick={() => { historyConsumeTargetId = historyConsumeTargetId === selectedImport.id ? null : selectedImport.id; historyConsumeError = ''; }} disabled={historyConsumeSubmitting}>
                  {historyConsumeTargetId === selectedImport.id ? t('history.closeSettings') : t('history.createVm')}
                </Button>
                {#if historyConsumeTargetId === selectedImport.id}
                  <div class="grid grid-cols-1 md:grid-cols-2 gap-3 p-3 bg-surface-base border border-line-2 rounded-lg" aria-label={t('history.settings')}>
                    <p class="md:col-span-2 text-ink-2">{t('history.artifactsHelp', { id: selectedImport.id, artifacts: selectedImport.artifact_ids.join(', #') })}</p>
                    {#if consumerFlavorsLoading}<div class="md:col-span-2"><LoadingState variant="inline" /></div>{/if}
                    {#if consumerFlavorError}<div class="md:col-span-2"><Alert tone="danger">{consumerFlavorError}</Alert><Button variant="secondary" size="sm" onclick={loadConsumerFlavors}>{t('actions.refresh')}</Button></div>{/if}
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-flavor">{t('history.flavor')}</label><SearchSelect id="history-consumer-flavor" value={historyConsumer.flavor_id} options={consumerFlavors.map(item => ({ value: item.id, label: item.name, description: `${item.id} · ${item.vcpus} vCPU · ${item.ram} MiB` }))} onchange={(value) => { historyConsumer.flavor_id = value; }} disabled={historyConsumeSubmitting || consumerFlavorsLoading} /></div>
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-server">{t('history.server')}</label><input id="history-consumer-server" type="text" bind:value={historyConsumer.server_name} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-network">{t('history.network')}</label><input id="history-consumer-network" type="text" bind:value={historyConsumer.network_id} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-keypair">{t('history.keypair')}</label><select id="history-consumer-keypair" bind:value={historyConsumer.key_name} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0"><option value="">{t('form.noSelection')}</option>{#each keypairs as kp}<option value={kp.name}>{kp.name}</option>{/each}</select></div>
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-user">{t('history.user')}</label><input id="history-consumer-user" type="text" bind:value={historyConsumer.ssh_username} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0" /></div>
                    <div><label class="block text-ink-2 mb-1" for="history-consumer-pubkey">{t('history.publicKey')}</label><textarea id="history-consumer-pubkey" rows="2" bind:value={historyConsumer.ssh_public_key} class="w-full bg-surface-base border border-line-2 rounded-lg px-3 py-2 text-sm text-ink-0 font-mono"></textarea></div>
                    {#if historyScheduleRequired}
                      <section class="min-w-0 space-y-3 md:col-span-2" aria-label={usageText('title')}>
                        <h3 class="text-sm font-semibold">{usageText('title')}</h3>
                        <p class="text-sm text-ink-2">{usageText('required')}</p>
                        <UsageScheduleFields admin value={historyUsage} onchange={(value) => historyUsage = value} disabled={historyConsumeSubmitting} idPrefix="history-usage" />
                      </section>
                    {/if}
                    {#if historyConsumeError}<div class="md:col-span-2"><Alert tone="danger">{historyConsumeError}</Alert></div>{/if}
                    <div class="md:col-span-2"><Button variant="primary" size="sm" onclick={() => consumeCompletedImport(selectedImport)} disabled={!historyConsumerReady || historyConsumeSubmitting}>{#if historyConsumeSubmitting}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{historyConsumeSubmitting ? t('history.creating') : t('history.createSelected')}</Button></div>
                  </div>
                {/if}
              {/if}
              <p>{t('history.timestamps', { created: fmtDate(selectedImport.created_at), completed: fmtDate(selectedImport.completed_at) })}</p>
              {#each selectedImport.planned_layers ?? [] as step}
                <p class="font-mono">L{step.line} · {step.name} · {step.instruction}</p>
              {/each}
            </section>
          {/if}
          <RegexSearch id="library-import-regex" bind:value={importSearch} />
          <TableViewControls view={importView} class={importJobs.length ? 'lg:hidden' : ''} />
          <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
            <ResponsiveTable class="mt-3">{#snippet cards()}{#if !importView.rows.length}{@render libraryTableState(importJobs.length, undefined, importLoadError)}{/if}{#each importView.rows as job (job.id)}<CompactResourceCard>
              <div class="flex flex-wrap justify-between gap-2"><h3 class="text-sm font-medium">#{job.id} {job.profile_name}</h3><StatusChip status={job.status} /></div><p class="text-xs">{job.progress_step || job.status} · {job.progress_pct}%</p>
              {#snippet details()}<p class="text-xs">{t('columns.baseImage')}: {job.base_image_name || shortId(job.base_image_id)}</p>{#if job.consumer_status || job.consume_id}<p class="text-xs">VM {job.consume_id ? `#${job.consume_id}` : ''} {job.consumer_status || ''}</p>{/if}{#if job.error_message}<p class="text-xs text-state-danger-text">{job.error_message}</p>{/if}{/snippet}
              {#snippet actions()}<Button variant="secondary" size="sm" ariaLabel={t('history.jobDetails', { id: job.id })} onclick={() => selectedImportId = job.id}>{t('actions.details')}</Button>{/snippet}
            </CompactResourceCard>{/each}{/snippet}
            <div class="border border-line-2 rounded-lg overflow-x-auto mt-3">
              <table class="min-w-full text-xs">
                <thead class="bg-surface-base text-ink-2">
                  <tr>
                    {#each importView.columns as column (column.key)}<TableColumnHeader view={importView} columnKey={column.key} />{/each}
                  </tr>
                </thead>
                <tbody class="divide-y divide-line">
                  {#if !importView.rows.length}<TablePlaceholderRow colspan={importView.columns.length}>{@render libraryTableState(importJobs.length, undefined, importLoadError)}</TablePlaceholderRow>{/if}
                  {#each importView.rows as job (job.id)}
                    <tr in:rowEnter out:rowExit use:rowChanged={job}>
                      <td class="px-3 py-2 text-ink-2"><button type="button" class="underline" aria-label={t('history.jobDetails', { id: job.id })} onclick={() => selectedImportId = job.id}>#{job.id}</button></td>
                      <td class="px-3 py-2 font-mono">{job.profile_name}</td>
                      <td class="px-3 py-2 text-ink-2">{job.base_image_name || shortId(job.base_image_id)}</td>
                      <td class="px-3 py-2"><StatusChip status={job.status} /><p class="mt-1 flex items-center gap-1.5">{#if !TERMINAL.has(job.status)}<LoadingState variant="control" label="" aria-hidden="true" />{/if}<span>{job.progress_step || job.status} · {job.progress_pct}%</span></p>{#if job.consumer_status || job.consume_id}<p>VM {job.consume_id ? `#${job.consume_id}` : ''} {job.consumer_status || ''}</p>{/if}{#if job.error_message}<p class="text-[var(--color-state-danger-text)]">{job.error_message}</p>{/if}</td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
            </ResponsiveTable>
    <div class="mb-6" data-tour="admin-library-builds">
      <h3 class="text-xs font-semibold text-ink-2 uppercase tracking-wide mb-2">
        {t('builds.title')}
        {#if activeBuilds.length > 0}
          <span class="ml-2 text-warm-text normal-case">{t('builds.autoRefresh')}</span>
        {/if}
      </h3>
      <RegexSearch id="library-build-regex" bind:value={buildSearch} />
      <TableViewControls view={buildView} class={builds.length ? 'lg:hidden' : ''} />
      <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
        <ResponsiveTable>{#snippet cards()}{#if !buildView.rows.length}{@render libraryTableState(builds.length, t('builds.empty'))}{/if}{#each buildView.rows as build (build.id)}{@const isDone = TERMINAL.has(build.status)}<CompactResourceCard>
          <div class="flex flex-wrap justify-between gap-2"><h4 class="text-sm font-medium">{build.layer_name}</h4><StatusChip status={build.status} /></div><p class="text-xs">{build.progress_step || '—'} · {build.progress_pct}%</p>
          {#snippet details()}<p class="text-xs">{buildPackageLabel(build)}</p><p class="text-xs">{build.kind ?? 'python'} · {build.python_version ?? ''}</p><p class="text-xs">{t('labels.ubuntu', { base: ubuntuBaseLabel(build) })}</p><p class="text-xs">{t('labels.vm')}: {build.server_id || '—'}</p><p class="text-xs">{t('columns.started')}: {fmtRelative(build.started_at)}</p><ProgressTrack value={build.progress_pct} label={t('builds.progressLabel', { name: build.layer_name })} tone={jobProgressTone(build.status)} active={!isDone} size="xs" />{/snippet}
          {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => openBuildDetail(build)}>{t('actions.details')}</Button>{/snippet}
        </CompactResourceCard>{/each}{/snippet}
        <div class="bg-surface-sunken border border-line-2 rounded-xl overflow-hidden">
          <div class="max-h-72 overflow-y-auto">
            <table class="w-full text-sm">
              <thead>
                <tr class="text-xs text-ink-2 uppercase tracking-wide sticky top-0 z-10 bg-surface-sunken [box-shadow:inset_0_-1px_0_#374151]">
                  {#each buildView.columns as column (column.key)}<TableColumnHeader view={buildView} columnKey={column.key} />{/each}
                  <th class="px-4 py-2.5"></th>
                </tr>
              </thead>
              <tbody class="divide-y divide-line/50">
                {#if !buildView.rows.length}<TablePlaceholderRow colspan={buildView.columns.length + 1}>{@render libraryTableState(builds.length, t('builds.empty'))}</TablePlaceholderRow>{/if}
                {#each buildView.rows as build (build.id)}
                  {@const isDone = TERMINAL.has(build.status)}
                  <tr
                    in:rowEnter out:rowExit use:rowChanged={build}
                    class="hover:bg-surface-selected/30 transition-colors cursor-pointer {isDone ? 'opacity-50' : ''}"
                    onclick={() => openBuildDetail(build)}
                  >
                    <td class="px-4 py-2.5 font-medium text-ink-0 max-w-28 truncate">
                      <div class="truncate">{build.layer_name}</div>
                      {#if buildPackageLabel(build) !== '—'}
                        <div class="mt-0.5 text-xs text-ink-2 truncate" title={buildPackageLabel(build)}>{buildPackageLabel(build)}</div>
                      {/if}
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs font-mono hidden sm:table-cell">
                      <span class="text-xs px-1.5 py-0.5 rounded mr-1 {build.kind === 'uv' ? 'bg-surface-selected/60 text-warm-text' : 'bg-indigo-900/60 text-indigo-300'}">{build.kind ?? 'python'}</span>
                      {build.python_version ?? ''}
                      <div class="mt-0.5 text-xs text-ink-2 truncate" title={ubuntuBaseLabel(build)}>{t('labels.ubuntu', { base: ubuntuBaseLabel(build) })}</div>
                    </td>
                    <td class="px-4 py-2.5">
                      <StatusChip status={build.status} />
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs hidden md:table-cell max-w-40">
                      <span class="flex min-w-0 items-center gap-1.5">
                        {#if !isDone}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
                        <span class="truncate">{build.progress_step || '—'}</span>
                      </span>
                    </td>
                    <td class="px-4 py-2.5 hidden lg:table-cell">
                      <div class="flex items-center gap-2">
                        <ProgressTrack
                          value={build.progress_pct}
                          label={t('builds.progressLabel', { name: build.layer_name })}
                          tone={jobProgressTone(build.status)}
                          active={!isDone}
                          size="xs"
                          class="flex-1"
                        />
                        <span class="text-xs text-ink-2 w-8 text-right">{build.progress_pct}%</span>
                      </div>
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs font-mono">
                      {build.server_id ? build.server_id.slice(0, 8) + '…' : '—'}
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs hidden lg:table-cell">
                      {fmtRelative(build.started_at)}
                    </td>
                    <td class="px-4 py-2.5 text-right">
                      <button
                        onclick={(e) => { e.stopPropagation(); openBuildDetail(build); }}
                        class="text-xs text-warm-text hover:text-warm-text-hover transition-colors"
                      >{t('actions.details')}</button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        </div>
        </ResponsiveTable>
    </div>
    </div>
    {/if}

    <!-- ---------------------------------------------------------------------- -->
    <!-- 소비 인스턴스 테이블                                                    -->
    <!-- ---------------------------------------------------------------------- -->
    {#if workspace === 'instances'}
    <div id="library-instances" role="tabpanel" tabindex="0" aria-labelledby="library-workspace-tabs-instances" data-tour="admin-library-consumes">
      <h3 class="text-xs font-semibold text-ink-2 uppercase tracking-wide mb-2">{t('consumes.title')}</h3>
      <RegexSearch id="library-consume-regex" bind:value={consumeSearch} />
      <TableViewControls view={consumeView} class={consumes.length ? 'lg:hidden' : ''} />
      <p class="text-xs text-ink-2">{commonText('table.loadedScope')}</p>
        <ResponsiveTable>{#snippet cards()}{#if !consumeView.rows.length}{@render libraryTableState(consumes.length, t('consumes.empty'))}{/if}{#each consumeView.rows as c (c.id)}<CompactResourceCard>
          <div class="flex flex-wrap justify-between gap-2"><h4 class="text-sm font-medium">{c.server_name ?? '—'}</h4><StatusChip status={c.status} /></div><p class="text-xs">{c.profile_name}</p>
          {#snippet details()}<p class="text-xs">{t('columns.serverId')}: <code>{c.server_id || '—'}</code></p><p class="text-xs">{t('columns.created')}: {fmtRelative(c.created_at)}</p>{/snippet}
          {#snippet actions()}<Button variant="secondary" size="sm" onclick={() => openConsumeDetail(c)}>{t('actions.details')}</Button>{/snippet}
        </CompactResourceCard>{/each}{/snippet}
        <div class="bg-surface-sunken border border-line-2 rounded-xl overflow-hidden">
          <div class="max-h-72 overflow-y-auto">
            <table class="w-full text-sm">
              <thead>
                <tr class="text-xs text-ink-2 uppercase tracking-wide sticky top-0 z-10 bg-surface-sunken [box-shadow:inset_0_-1px_0_#374151]">
                  {#each consumeView.columns as column (column.key)}<TableColumnHeader view={consumeView} columnKey={column.key} />{/each}
                  <th class="px-4 py-2.5"></th>
                </tr>
              </thead>
              <tbody class="divide-y divide-line/50">
                {#if !consumeView.rows.length}<TablePlaceholderRow colspan={consumeView.columns.length + 1}>{@render libraryTableState(consumes.length, t('consumes.empty'))}</TablePlaceholderRow>{/if}
                {#each consumeView.rows as c (c.id)}
                  <tr
                    in:rowEnter out:rowExit use:rowChanged={c}
                    class="hover:bg-surface-selected/30 transition-colors cursor-pointer"
                    onclick={() => openConsumeDetail(c)}
                  >
                    <td class="px-4 py-2.5 font-medium text-ink-0 max-w-28 truncate">{c.server_name ?? '—'}</td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs hidden sm:table-cell">{c.profile_name}</td>
                    <td class="px-4 py-2.5">
                      <StatusChip status={c.status} />
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs font-mono">
                      {c.server_id ? c.server_id.slice(0, 8) + '…' : '—'}
                    </td>
                    <td class="px-4 py-2.5 text-ink-2 text-xs hidden lg:table-cell">
                      {fmtRelative(c.created_at)}
                    </td>
                    <td class="px-4 py-2.5 text-right">
                      <button
                        onclick={(e) => { e.stopPropagation(); openConsumeDetail(c); }}
                        class="text-xs text-purple-400 hover:text-purple-300 transition-colors"
                      >{t('actions.details')}</button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        </div>
        </ResponsiveTable>
    </div>
    {/if}
</PageShell>

<!-- -------------------------------------------------------------------------- -->
<!-- 빌드 상세 모달                                                              -->
<!-- -------------------------------------------------------------------------- -->
<Modal bind:open={detailOpen} ariaLabel={t('buildDetail.title')}>
  {#if detailOpen}
    <div class="bg-surface-base rounded-xl border border-line-2 w-full max-w-2xl mx-auto p-6 space-y-5">
      <div class="flex items-start justify-between gap-3">
        <div>
          <p class="text-xs text-ink-2 mb-1">{t('buildDetail.title')}</p>
          <h2 class="text-base font-semibold text-ink-0">{buildDetail?.layer_name ?? '—'}</h2>
          {#if buildDetail}
            <p class="text-xs text-ink-2 mt-0.5">{t('labels.ubuntu', { base: ubuntuBaseLabel(buildDetail) })}</p>
          {/if}
          <p class="text-xs text-ink-2 mt-0.5">{t('buildDetail.kind', { kind: buildDetail?.kind ?? '—', hasPython: buildDetail?.python_version ? 'yes' : 'no', python: buildDetail?.python_version ?? '' })}</p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          {#if buildDetail?.status}
            <StatusChip status={buildDetail.status} />
          {/if}
          <button
            onclick={() => (detailOpen = false)}
            class="text-ink-2 hover:text-ink-0 transition-colors ml-2"
            aria-label={t('actions.close')}
          >
            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>

      {#if detailLoading && !buildDetail}
        <LoadingState variant="section" />
      {:else if buildDetail}
        <!-- 진행률 바 -->
        <div>
          <div class="flex justify-between text-xs text-ink-2 mb-1">
            <span class="flex items-center gap-1.5">
              {#if detailIsActive}<LoadingState variant="control" label="" aria-hidden="true" />{/if}
              {buildDetail.progress_step || t('buildDetail.waiting')}
            </span>
            <span>{buildDetail.progress_pct}%</span>
          </div>
          <ProgressTrack
            value={buildDetail.progress_pct}
            label={t('buildDetail.progress')}
            tone={jobProgressTone(buildDetail.status)}
            active={detailIsActive}
          />
        </div>

        <!-- 정보 그리드 -->
        <div class="grid grid-cols-2 gap-3 text-xs">
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.vm')}</p>
            <p class="text-ink-0 font-mono truncate">{buildDetail.server_id ? buildDetail.server_id.slice(0, 18) + '…' : '—'}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.vmStatus')}</p>
            {#if buildDetail.vm_status}
              <StatusChip kind="server" status={buildDetail.vm_status.toLowerCase()} />
            {:else}
              <p class="text-ink-2">—</p>
            {/if}
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('labels.vmIp')}</p>
            <p class="text-ink-0 font-mono">{buildDetail.vm_ip ?? '—'}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.elapsed')}</p>
            <p class="text-ink-0">{elapsed(buildDetail.started_at)}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.startedAt')}</p>
            <p class="text-ink-0">{fmtDate(buildDetail.started_at)}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.completedAt')}</p>
            <p class="text-ink-0">{fmtDate(buildDetail.completed_at)}</p>
          </div>
          {#if buildDetail.share_id}
            <div class="col-span-2 bg-surface-sunken/60 rounded-lg px-3 py-2.5">
              <p class="text-ink-2 mb-0.5">{t('buildDetail.shareId')}</p>
              <p class="text-ink-0 font-mono text-xs truncate">{buildDetail.share_id}</p>
            </div>
          {/if}
        </div>

        {#if buildDetail.error_message}
          <div class="bg-red-900/30 border border-red-700/50 rounded-lg px-3 py-2.5">
            <p class="text-xs text-red-400 font-medium mb-1">{t('labels.error')}</p>
            <p class="text-xs text-red-300 font-mono whitespace-pre-wrap break-all">{buildDetail.error_message}</p>
          </div>
        {/if}

        <!-- 콘솔 로그 -->
        <div>
          <div class="flex items-center justify-between mb-1.5">
            <p class="text-xs text-ink-2">
              {#if buildDetail.live_console}
                {t('buildDetail.liveLog', { active: detailIsActive ? 'yes' : 'no' })}
              {:else if buildDetail.console_log_excerpt}
                {t('buildDetail.savedLog')}
              {:else}
                {t('buildDetail.consoleLog')}
              {/if}
            </p>
            {#if detailIsActive}
              <button
                onclick={() => loadBuildDetail()}
                class="text-xs text-warm-text hover:text-warm-text-hover transition-colors"
              >{t('actions.refresh')}</button>
            {/if}
          </div>
          {#if buildDetail.live_console || buildDetail.console_log_excerpt}
            <pre class="bg-surface-canvas text-xs text-ink-2 font-mono whitespace-pre-wrap break-all overflow-auto max-h-56 rounded-lg p-3 border border-line">{buildDetail.live_console || buildDetail.console_log_excerpt}</pre>
          {:else}
            <div class="bg-surface-canvas rounded-lg p-3 border border-line text-xs text-ink-2 font-mono">
              {t('buildDetail.noLogs')}
            </div>
          {/if}
        </div>

        <!-- 하단 액션 -->
        <div class="flex items-center justify-between pt-1 border-t border-line">
          {#if detailCancelError}
            <p class="text-xs text-red-400">{detailCancelError}</p>
          {:else}
            <div></div>
          {/if}
          <div class="flex gap-2">
            {#if detailIsActive}
              <button
                onclick={cancelBuild}
                disabled={detailCancelling}
                class="px-3 py-1.5 text-xs text-red-400 border border-red-700/50 hover:bg-red-900/30 disabled:opacity-50 rounded-lg transition-colors"
              >
                {detailCancelling ? t('buildDetail.cancelling') : t('buildDetail.cancel')}
              </button>
            {/if}
            <button
              onclick={() => (detailOpen = false)}
              class="px-3 py-1.5 text-xs text-ink-2 border border-line-2 hover:bg-surface-sunken rounded-lg transition-colors"
            >{t('actions.close')}</button>
          </div>
        </div>
      {/if}
    </div>
  {/if}
</Modal>

<!-- -------------------------------------------------------------------------- -->
<!-- 소비 상세 모달                                                              -->
<!-- -------------------------------------------------------------------------- -->
<Modal bind:open={consumeDetailOpen} ariaLabel={t('consumeDetail.label')}>
  {#if consumeDetailOpen}
    <div class="bg-surface-base rounded-xl border border-line-2 w-full max-w-xl mx-auto p-6 space-y-4">
      <div class="flex items-start justify-between gap-3">
        <div>
          <p class="text-xs text-ink-2 mb-1">{t('consumeDetail.title')}</p>
          <h2 class="text-base font-semibold text-ink-0">{consumeDetail?.server_name ?? '—'}</h2>
          <p class="text-xs text-ink-2 mt-0.5">{t('consumeDetail.profile', { name: consumeDetail?.profile_name ?? '—' })}</p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          {#if consumeDetail?.status}
            <StatusChip status={consumeDetail.status} />
          {/if}
          <button
            onclick={() => (consumeDetailOpen = false)}
            class="text-ink-2 hover:text-ink-0 transition-colors ml-2"
            aria-label={t('actions.close')}
          >
            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>

      {#if consumeDetailLoading && !consumeDetail}
        <LoadingState variant="section" />
      {:else if consumeDetail}
        <div class="grid grid-cols-2 gap-3 text-xs">
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('columns.serverId')}</p>
            <p class="text-ink-0 font-mono truncate">{consumeDetail.server_id ? consumeDetail.server_id.slice(0, 18) + '…' : '—'}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('buildDetail.vmStatus')}</p>
            {#if consumeDetail.vm_status}
              <StatusChip kind="server" status={consumeDetail.vm_status.toLowerCase()} />
            {:else}
              <p class="text-ink-2">—</p>
            {/if}
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('labels.vmIp')}</p>
            <p class="text-ink-0 font-mono">{consumeDetail.vm_ip ?? '—'}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-0.5">{t('consumeDetail.createdAt')}</p>
            <p class="text-ink-0">{fmtDate(consumeDetail.created_at)}</p>
          </div>
          {#if consumeDetail.share_id}
            <div class="col-span-2 bg-surface-sunken/60 rounded-lg px-3 py-2.5">
              <p class="text-ink-2 mb-0.5">{t('consumeDetail.shareId')}</p>
              <p class="text-ink-0 font-mono text-xs truncate">{consumeDetail.share_id}</p>
            </div>
          {/if}
        </div>

        {#if consumeDetail.error_message}
          <div class="bg-red-900/30 border border-red-700/50 rounded-lg px-3 py-2.5">
            <p class="text-xs text-red-400 font-medium mb-1">{t('labels.error')}</p>
            <p class="text-xs text-red-300 font-mono whitespace-pre-wrap break-all">{consumeDetail.error_message}</p>
          </div>
        {/if}

        <div class="flex justify-end pt-1 border-t border-line">
          <button
            onclick={() => (consumeDetailOpen = false)}
            class="px-3 py-1.5 text-xs text-ink-2 border border-line-2 hover:bg-surface-sunken rounded-lg transition-colors"
          >{t('actions.close')}</button>
        </div>
      {/if}
    </div>
  {/if}
</Modal>

<!-- -------------------------------------------------------------------------- -->
<!-- 아티팩트 삭제 미리보기 모달                                                  -->
<!-- -------------------------------------------------------------------------- -->
<Modal bind:open={deleteModalOpen} ariaLabel={t('delete.label')}>
  {#if deleteModalOpen}
    <div class="bg-surface-base rounded-xl border border-line-2 w-full max-w-2xl mx-auto p-6 space-y-5">
      <div class="flex items-start justify-between gap-3">
        <div>
          <p class="text-xs text-ink-2 mb-1">{t('delete.title')}</p>
          <h2 class="text-base font-semibold text-ink-0">
            {deletePreview ? `#${deletePreview.artifact.id} ${deletePreview.artifact.name}` : t('delete.loading')}
          </h2>
          <p class="text-xs text-ink-2 mt-0.5">{t('delete.help')}</p>
        </div>
        <button
          onclick={() => (deleteModalOpen = false)}
          class="text-ink-2 hover:text-ink-0 transition-colors"
          aria-label={t('actions.close')}
        >
          <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
          </svg>
        </button>
      </div>

      {#if deleteLoading}
        <LoadingState variant="section" label={t('delete.loading')} />
      {:else if deletePreview}
        <div class="space-y-3 text-xs">
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-1">{t('columns.lineage')}</p>
            <p class="text-ink-0 font-mono break-all">{deletePreview.lineage.map(a => `${a.name}#${a.id}`).join(' → ')}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-1">{t('delete.ubuntuBase')}</p>
            <p class="text-ink-0 break-all">{ubuntuBaseLabel(deletePreview.artifact)}</p>
          </div>
          <div class="bg-surface-sunken/60 rounded-lg px-3 py-2.5">
            <p class="text-ink-2 mb-1">{t('columns.packages')}</p>
            <p class="text-ink-0 break-all">{packageLabel(deletePreview.artifact)}</p>
          </div>

          {#if deletePreview.can_delete}
            <div class="bg-green-900/20 border border-green-700/40 rounded-lg px-3 py-2.5 text-green-300">
              {t('delete.allowed')}
            </div>
          {:else}
            <div class="bg-yellow-900/20 border border-yellow-700/40 rounded-lg px-3 py-2.5">
              <p class="text-yellow-300 font-medium mb-2">{t('delete.blockers')}</p>
              <div class="space-y-2">
                {#each deletePreview.delete_blockers as blocker}
                  <div class="rounded border border-yellow-700/30 bg-surface-canvas/40 p-2">
                    <p class="text-yellow-200">{blocker.message}</p>
                    <p class="mt-1 text-xs text-ink-2 font-mono break-all">{JSON.stringify(blocker.items)}</p>
                  </div>
                {/each}
              </div>
            </div>
          {/if}

          <div class="bg-surface-canvas/60 border border-line rounded-lg px-3 py-2.5 text-ink-2">
            {t('delete.profileReferences')}
          </div>
        </div>
      {/if}

      {#if deleteError}
        <div class="p-2 bg-red-900/40 border border-red-700 rounded text-red-300 text-xs">{deleteError}</div>
      {/if}

      <div class="flex justify-end gap-2 pt-1 border-t border-line">
        <button
          onclick={() => (deleteModalOpen = false)}
          class="px-3 py-1.5 text-xs text-ink-2 border border-line-2 hover:bg-surface-sunken rounded-lg transition-colors"
        >{t('actions.close')}</button>
        <button
          onclick={executeDeleteArtifact}
          disabled={!deletePreview?.can_delete || deleteSubmitting}
          class="px-3 py-1.5 text-xs text-red-300 border border-red-700/60 hover:bg-red-900/30 disabled:opacity-40 disabled:cursor-not-allowed rounded-lg transition-colors"
        >
          {#if deleteSubmitting}<LoadingState variant="control" label="" aria-hidden="true" />{/if}{deleteSubmitting ? t('actions.deleting') : t('delete.execute')}
        </button>
      </div>
    </div>
  {/if}
</Modal>
