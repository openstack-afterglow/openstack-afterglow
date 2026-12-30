import { setContext, getContext, untrack } from 'svelte';
import { createTableView, type TableColumn } from '$lib/utils/tableView.svelte';
import { intlLocale } from '$lib/i18n/runtime.svelte';
import { SvelteSet, SvelteMap } from 'svelte/reactivity';
import { api, ApiError, fetchWithAuth, getBaseUrl } from '$lib/api/client';
import { downloadBlobAs } from '$lib/utils/downloadBlob';
import { uploadQueue } from '$lib/stores/uploadQueue';
import type { SwiftContainer } from '$lib/types/common';
import { THUMBNAILABLE_TYPES, THUMBNAIL_MAX_SOURCE_BYTES, type SwiftObject, type SwiftObjectMeta } from '$lib/types/objectStorage';
import { readObjectView, writeObjectView, type ObjectView } from '$lib/utils/objectViewPreference';
import { confirmDialog } from '$lib/stores/confirm.svelte';
import { pruneSelectionByIds } from '$lib/utils/selectionSet';
import { executeBulkMutations } from '$lib/utils/bulkActions';
import { toast } from '$lib/stores/toast';
import { t } from '$lib/i18n/ns/object-storage';
import source from '$lib/i18n/messages/ko/object-storage.json';
import { shortContentType } from '$lib/utils/format';
import { beginExperienceAction, beginExperienceLoad, experienceRequest, experienceState, experienceApplied, experienceDiscarded, type ExperienceAction, type ExperienceContext } from '$lib/utils/experience';

const moveRoot = source['dialogs.controller.move.rootToken'];

export type TreeRow = {
	obj: SwiftObject;
	depth: number;
	isDir: boolean;
	isExpanded: boolean;
	isLoading: boolean;
	fullPath: boolean;
	contextOnly: boolean;
};

interface ObjectBrowserOpts {
	mode: () => 'user' | 'admin';
	containerName: () => string;
	token: () => string | undefined;
	projectId: () => string | undefined;
	ownerKey: () => string;
}
interface ObjectObservationOptions {
	silent?: boolean;
	experience?: ExperienceContext;
}

const OBJECT_BROWSER_KEY = Symbol('object-browser');

export function createObjectBrowserStore(opts: ObjectBrowserOpts) {
	// ——— 공통 상태 ———
	let objects = $state<SwiftObject[]>([]);
	let loading = $state(true);
	let loadError = $state(false);
	let listErrorExperience = $state.raw<ExperienceContext | undefined>(undefined);
	let prefix = $state('');
	let deleting = $state<string | null>(null);
	let downloading = $state<string | null>(null);
	let selected = $state<Set<string>>(new Set());
	let bulkDeleting = $state(false);

	let filterText = $state('');


	let showUpload = $state(false);
	let dragActive = $state(false);

	let showNewDir = $state(false);
	let newDirName = $state('');
	let creatingDir = $state(false);
	let dirError = $state('');

	let showRename = $state(false);
	let renameTarget = $state('');
	let renameNew = $state('');
	let renameIsDir = $state(false);
	let renaming = $state(false);
	let renameError = $state('');

	let showMove = $state(false);
	let moveTarget = $state('');
	let moveDest = $state('');
	let moveDestContainer = $state('');
	let moveDestinationChosen = $state(false);
	let moving = $state(false);
	let moveError = $state('');
	let moveContainers = $state<SwiftContainer[]>([]);
	let moveDirectories = $state<string[]>([]);
	let moveLoadingDirs = $state(false);
	let moveSelectedDir = $state('');

	let showBulkMove = $state(false);
	let bulkMoving = $state(false);

	let showPreview = $state(false);
	let previewName = $state('');
	let previewContentType = $state('');
	let previewText = $state('');
	let loadingPreview = $state(false);
	let previewUrl = $state('');

	let selectedMeta = $state<SwiftObjectMeta | null>(null);
	let loadingMeta = $state(false);
	let containerMeta = $state<SwiftContainer | null>(null);

	let colWidths = $state({ name: 38, bytes: 12, type: 16, modified: 16, action: 12 });

	// ——— user 전용 상태 ———
	let searchScope = $state<'current' | 'expanded' | 'all'>('current');
	let expandedDirs = $state<SvelteSet<string>>(new SvelteSet());
	let dirCache = $state<SvelteMap<string, SwiftObject[]>>(new SvelteMap());
	let dirLoading = $state<SvelteSet<string>>(new SvelteSet());
	let allObjectsCache = $state<SwiftObject[] | null>(null);
	let allObjectsLoading = $state(false);
	let allObjectsError = $state(false);
	let allErrorExperience = $state.raw<ExperienceContext | undefined>(undefined);
	let viewMode = $state<ObjectView>(readObjectView());

	// ——— thumbnail (user 그리드 전용) ———
	// 값이 '' 이면 미지원/실패 — etag 가 바뀌기 전까지 다시 요청하지 않는다.
	const thumbUrls = new SvelteMap<string, string>();
	const thumbPending = new SvelteSet<string>();
	const thumbQueue: SwiftObject[] = [];
	const THUMB_CONCURRENCY = 4;
	let thumbInflight = 0;
	// 폴더 이동·컨테이너 전환·언마운트마다 증가한다. 이미 떠난 세대의 응답은
	// 현재 map 을 덮어쓰지 않고 자신이 만든 blob URL 만 회수한다.
	let thumbGeneration = 0;

	let observationGeneration = 0;
	const observations = new Map<string, object>();
	function observe(owner: 'list' | 'container' | 'directory' | 'all' | 'mutation' | 'metadata' | 'preview' | 'move-containers' | 'move-directories', action: ExperienceAction, parent?: ExperienceContext) {
		const component = owner === 'list' ? 'resource.list' : 'resource.detail';
		const ctx = parent ? experienceRequest(parent).context ?? parent : (action === 'load' || action === 'refresh' ? beginExperienceLoad('object_storage', component) : beginExperienceAction('object_storage', action, component));
		const generation = observationGeneration;
		const container = untrack(opts.containerName), project = untrack(opts.projectId), mode = untrack(opts.mode), currentPrefix = untrack(() => prefix), ownerKey = untrack(opts.ownerKey);
		const current = () => observationGeneration === generation && container === opts.containerName()
			&& project === opts.projectId() && mode === opts.mode() && currentPrefix === prefix && ownerKey === opts.ownerKey();
		return {
			ctx, client: api.withExperience(ctx), current,
			applied(state: 'ready' | 'empty' | 'error', stillAssigned?: () => boolean) {
				if (!ctx) return;
				const marker = {};
				observations.set(owner, marker);
				const isCurrent = () => (stillAssigned ? stillAssigned() : observations.get(owner) === marker) && current() && (owner !== 'preview' || showPreview);
				if (ctx.action !== 'create' || state === 'error') experienceState(ctx, state);
				void experienceApplied(ctx, {}, isCurrent);
			},
		};
	}

	function thumbKey(obj: SwiftObject) {
		return `${obj.name}@${obj.etag}`;
	}

	function isThumbnailable(obj: SwiftObject) {
		return THUMBNAILABLE_TYPES.has(obj.content_type) && obj.bytes > 0 && obj.bytes <= THUMBNAIL_MAX_SOURCE_BYTES;
	}

	function thumbnailUrl(obj: SwiftObject): string | undefined {
		return thumbUrls.get(thumbKey(obj));
	}

	function requestThumbnail(obj: SwiftObject) {
		const key = thumbKey(obj);
		if (isDirectory(obj) || thumbUrls.has(key) || thumbPending.has(key)) return;
		if (!isThumbnailable(obj)) { thumbUrls.set(key, ''); return; }
		thumbPending.add(key);
		thumbQueue.push(obj);
		pumpThumbnails();
	}

	function pumpThumbnails() {
		while (thumbInflight < THUMB_CONCURRENCY && thumbQueue.length) {
			const obj = thumbQueue.shift()!;
			const key = thumbKey(obj);
			thumbInflight++;
			const generation = thumbGeneration;
			void (async () => {
				let url = '';
				try {
					const res = await fetchWithAuth(
						`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(obj.name)}/thumbnail`,
						{}, opts.token(), opts.projectId()
					);
					if (res.ok) url = URL.createObjectURL(await res.blob());
				} catch { /* 아이콘으로 대체 */ }
				if (generation === thumbGeneration) {
					thumbUrls.set(key, url);
					thumbPending.delete(key);
				} else if (url) {
					URL.revokeObjectURL(url);
				}
				thumbInflight--;
				pumpThumbnails();
			})();
		}
	}

	function disposeThumbnails() {
		// The owning ObjectBrowser calls this existing cleanup on destruction.
		observationGeneration++;
		observations.clear();
		thumbGeneration++;
		for (const url of thumbUrls.values()) if (url) URL.revokeObjectURL(url);
		thumbUrls.clear();
		thumbPending.clear();
		thumbQueue.length = 0;
	}



	// ——— derived ———
	const breadcrumbs = $derived(
		prefix ? prefix.replace(/\/$/, '').split('/').filter(Boolean) : []
	);

	// ——— 헬퍼 ———
	function encObj(name: string) {
		return name.split('/').map(encodeURIComponent).join('/');
	}

	function isDirectory(obj: SwiftObject) {
		return obj.is_dir === true || obj.content_type === 'application/directory' || obj.name.endsWith('/');
	}

	function isPreviewable(contentType: string) {
		return contentType.startsWith('text/') || contentType.startsWith('image/') ||
			contentType === 'application/pdf' || contentType === 'application/json';
	}

	function displayName(fullName: string) {
		if (prefix && fullName.startsWith(prefix)) return fullName.slice(prefix.length);
		return fullName;
	}

	function baseName(fullName: string): string {
		const stripped = fullName.endsWith('/') ? fullName.slice(0, -1) : fullName;
		const idx = stripped.lastIndexOf('/');
		return idx >= 0 ? stripped.slice(idx + 1) : stripped;
	}


	function breadcrumbPrefix(idx: number) {
		return breadcrumbs.slice(0, idx + 1).join('/') + '/';
	}

	// ——— API ———
	let metaPending = $state.raw<ReturnType<typeof observe>>();
	async function loadContainerMeta(parent?: ExperienceContext) {
		if (!opts.token() || !opts.projectId() || !opts.containerName() || metaPending?.current()) return;
		const observation = observe('container', 'load', parent);
		metaPending = observation;
		try {
			const value = await observation.client.get<SwiftContainer>(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}`,
				opts.token(), opts.projectId()
			);
			if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
			containerMeta = value;
			observation.applied(containerMeta ? 'ready' : 'empty');
		} catch (error) {
			if (observation.current()) {
				if (error instanceof ApiError && [401, 403, 404].includes(error.status)) containerMeta = null;
				observation.applied('error');
			}
		} finally {
			if (metaPending === observation) metaPending = undefined;
		}
	}

	async function load(o: ObjectObservationOptions = {}) {
		const observation = observe('list', 'load', o.experience);
		if (!o.silent) experienceState(observation.ctx, 'loading');
		if (!o.silent) loading = true;
		try {
			const qs = new URLSearchParams({ delimiter: '/' });
			if (prefix) qs.set('prefix', prefix);
			const items = await observation.client.get<SwiftObject[]>(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects?${qs}`,
				opts.token(), opts.projectId()
			);
			if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
			objects = items;
			pruneSelected(objects.map((item) => item.name));
			if (observation.current()) { loadError = false; listErrorExperience = undefined; }
			observation.applied(objects.length ? 'ready' : 'empty');
		} catch {
			if (observation.current()) {
				loadError = true;
				listErrorExperience = observation.ctx;
				observation.applied('error', () => loadError);
			}
		}
		finally { if (!o.silent && observation.current()) loading = false; }
	}

	// user: prefix 단위 캐시 fetch
	async function fetchDir(p: string, parent?: ExperienceContext): Promise<SwiftObject[]> {
		// Cache slots have independent observation ownership; paths never enter events.
		const observation = observe('directory', 'load', parent);
		dirLoading.add(p);
		try {
			const qs = new URLSearchParams({ delimiter: '/' });
			if (p) qs.set('prefix', p);
			const items = await observation.client.get<SwiftObject[]>(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects?${qs}`,
				opts.token(), opts.projectId()
			);
			if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return items; }
			dirCache.set(p, items);
			if (observation.ctx) {
				const assignedItems = dirCache.get(p);
				observation.applied(items.length ? 'ready' : 'empty', () => dirCache.get(p) === assignedItems);
			}
			return items;
		} finally {
			if (observation.current()) dirLoading.delete(p);
		}
	}

	async function fetchAllObjects(o: ObjectObservationOptions = {}): Promise<void> {
		const observation = observe('all', 'load', o.experience);
		if (!o.silent) allObjectsLoading = true;
		try {
			const qs = new URLSearchParams({ delimiter: '' });
			const items = await observation.client.get<SwiftObject[]>(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects?${qs}`,
				opts.token(), opts.projectId()
			);
			if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
			allObjectsCache = items;
			allObjectsError = false;
			allErrorExperience = undefined;
			observation.applied(items.length ? 'ready' : 'empty');
		} catch {
			if (observation.current()) {
				allObjectsError = true;
				allErrorExperience = observation.ctx;
				observation.applied('error', () => allObjectsError);
			}
		}
		finally { if (!o.silent && observation.current()) allObjectsLoading = false; }
	}

	// user: 펼친 모든 prefix 병렬 재페치 (동시성 4)
	async function refreshAll(o: ObjectObservationOptions = {}): Promise<void> {
		const observation = observe('list', 'refresh', o.experience);
		if (!o.silent) experienceState(observation.ctx, 'loading');
		if (!o.silent) loading = true;
		let failed = false;
		try {
			const queue = [prefix, ...expandedDirs];
			while (queue.length) {
				const batch = queue.splice(0, 4);
				const results = await Promise.allSettled(batch.map(p => fetchDir(p, observation.ctx)));
				if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
				if (results.some((result) => result.status === 'rejected')) failed = true;
			}
			objects = dirCache.get(prefix) ?? objects;
			if (searchScope === 'all' && filterText.length > 0) {
				await fetchAllObjects({ silent: true, experience: observation.ctx });
				if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
				if (allObjectsError) failed = true;
			}
			const available = searchScope === 'all' && filterText.length > 0 && allObjectsCache
				? allObjectsCache
				: [...dirCache.values()].flat();
			pruneSelected(available.map((item) => item.name));
			if (observation.current()) {
				loadError = failed;
				listErrorExperience = failed ? observation.ctx : undefined;
				observation.applied(failed ? 'error' : objects.length ? 'ready' : 'empty', () => loadError === failed);
			}
		} catch {
			if (observation.current()) {
				loadError = true;
				listErrorExperience = observation.ctx;
				observation.applied('error', () => loadError);
			}
		}
		finally { if (!o.silent && observation.current()) loading = false; }
	}
	async function loadCurrent(o: ObjectObservationOptions = {}) {
		if (opts.mode() === 'user') {
			const observation = observe('list', 'load', o.experience);
			if (!o.silent) experienceState(observation.ctx, 'loading');
			if (!o.silent) loading = true;
			try {
				const items = await fetchDir(prefix, observation.ctx);
				if (!observation.current()) { experienceDiscarded(observation.ctx, 'scope_changed'); return; }
				objects = items;
				pruneSelected(items.map((item) => item.name));
				if (observation.current()) { loadError = false; listErrorExperience = undefined; }
				observation.applied(items.length ? 'ready' : 'empty');
			} catch {
				if (observation.current()) {
					loadError = true;
					listErrorExperience = observation.ctx;
					observation.applied('error', () => loadError);
				}
			}
			finally { if (!o.silent && observation.current()) loading = false; }
		} else {
			await load(o);
		}
	}

	async function doRefresh(o: ObjectObservationOptions = {}) {
		if (opts.mode() === 'user') await refreshAll(o);
		else await load(o);
	}

	async function toggleExpand(dirName: string): Promise<void> {
		if (expandedDirs.has(dirName)) { expandedDirs.delete(dirName); return; }
		expandedDirs.add(dirName);
		if (!dirCache.has(dirName)) {
			try { await fetchDir(dirName); }
			catch { expandedDirs.delete(dirName); }
		}
	}

	function findObject(name: string): SwiftObject | undefined {
		for (const items of dirCache.values()) {
			const found = items.find(o => o.name === name);
			if (found) return found;
		}
		if (allObjectsCache) return allObjectsCache.find(o => o.name === name);
		return objects.find(o => o.name === name);
	}

	function pruneSelected(ids: Iterable<string>) {
		selected = pruneSelectionByIds(selected, ids);
	}
	// ——— 네비게이션 ———
	function navigatePrefix(newPrefix: string) {
		const ctx = beginExperienceAction('object_storage', 'navigate', 'resource.list');
		observationGeneration++;
		observations.clear();
		prefix = newPrefix;
		objects = [];
		loadError = false;
		allObjectsError = false;
		listErrorExperience = undefined;
		allErrorExperience = undefined;
		selectedMeta = null;
		showPreview = false;
		filterText = '';
		selected = new Set();
		if (opts.mode() === 'user') {
			searchScope = 'current';
			expandedDirs.clear();
			dirCache.clear();
			dirLoading.clear();
			allObjectsLoading = false;
			disposeThumbnails();
			allObjectsCache = null;
		}
		loadCurrent({ experience: ctx });
	}

	// ——— 정렬/필터/선택 ———

	function toggleSelect(name: string) {
		if (bulkDeleting || bulkMoving) return;
		if (isContextOnly(name)) return;
		const next = new Set(selected);
		if (next.has(name)) next.delete(name);
		else next.add(name);
		selected = next;
	}

	const columns = $derived<TableColumn<SwiftObject>[]>([
		{ key: 'name', label: t('views.flatTable.nameSort', { icon: '' }).trim(), value: row => searchScope === 'all' && filterText.length > 0 ? row.name : baseName(row.name) },
		{ key: 'bytes', label: t('views.flatTable.sizeSort', { icon: '' }).trim(), value: row => isDirectory(row) ? null : row.bytes },
		{ key: 'type', label: t('views.flatTable.type'), value: row => isDirectory(row) ? 'application/directory' : row.content_type, format: value => value === 'application/directory' ? t('views.flatTable.folder') : shortContentType(String(value ?? '')) },
		{ key: 'last_modified', label: t('views.flatTable.modifiedSort', { icon: '' }).trim(), value: row => isDirectory(row) ? null : row.last_modified },
	]);
	// Column projection owns no navigation: tree order is rebuilt per sibling set below.
	const sourceObjects = $derived.by(() => {
		let source: SwiftObject[];
		if (opts.mode() !== 'user') source = directChildren(prefix, objects);
		else if (filterText.length > 0 && searchScope === 'all') source = (allObjectsCache ?? []).filter(row => !isDirectory(row));
		else if (viewMode === 'grid' || (filterText.length > 0 && searchScope === 'current')) source = directChildren(prefix, dirCache.get(prefix));
		else source = [...dirCache.values()].flat().filter(row => row.name !== prefix && row.name.startsWith(prefix));
		const unique = [...new Map(source.map(row => [row.name, row])).values()];
		return unique.sort(defaultObjectOrder);
	});
	const nameQuery = $derived(filterText.toLowerCase());
	const view = createTableView({
		rows: () => nameQuery ? sourceObjects.filter(row =>
			(searchScope === 'all' ? row.name : baseName(row.name)).toLowerCase().includes(nameQuery)) : sourceObjects,
		columns: () => columns, locale: intlLocale,
	});
	// Predicate actions clear targets synchronously; navigation and refresh keep their existing selection rules.
	const setColumnFilter = view.setFilter;
	view.setFilter = (key, values) => { selected = new Set(); setColumnFilter(key, values); };
	const clearColumnFilter = view.clearFilter;
	view.clearFilter = (key) => { if (Object.hasOwn(view.filters, key)) selected = new Set(); clearColumnFilter(key); };
	const resetColumnView = view.reset;
	view.reset = () => { if (Object.keys(view.filters).length > 0) selected = new Set(); resetColumnView(); };
	const filteredObjects = $derived(() => view.rows);
	function defaultObjectOrder(a: SwiftObject, b: SwiftObject): number {
		return Number(isDirectory(b)) - Number(isDirectory(a)) || baseName(a.name).localeCompare(baseName(b.name), intlLocale());
	}

	function directChildren(parentPrefix: string, items: SwiftObject[] | undefined): SwiftObject[] {
		if (!items) return [];
		return items.filter(o => {
			if (o.name === parentPrefix) return false;
			const rel = parentPrefix && o.name.startsWith(parentPrefix) ? o.name.slice(parentPrefix.length) : o.name;
			const check = rel.endsWith('/') ? rel.slice(0, -1) : rel;
			if (check.includes('/')) return false;
			return true;
		});
	}

	function buildTreeRows(
		p: string,
		depth: number,
		effectiveExpanded: Set<string> | SvelteSet<string>,
		matchSet: Set<string> | null
	): TreeRow[] {
		const items = view.orderRows(directChildren(p, dirCache.get(p)).sort(defaultObjectOrder));
		const rows: TreeRow[] = [];
		for (const obj of items) {
			const isDir = isDirectory(obj);
			let children: TreeRow[] = [];
			if (isDir && effectiveExpanded.has(obj.name)) {
				children = buildTreeRows(obj.name, depth + 1, effectiveExpanded, matchSet);
			}
			if (matchSet) {
				const selfMatch = matchSet.has(obj.name);
				if (!selfMatch && children.length === 0) continue;
			}
			const isLoading = isDir && effectiveExpanded.has(obj.name) && dirLoading.has(obj.name) && !dirCache.has(obj.name);
			rows.push({ obj, depth, isDir, isExpanded: isDir && effectiveExpanded.has(obj.name), isLoading, fullPath: false, contextOnly: matchSet !== null && !matchSet.has(obj.name) });
			rows.push(...children);
		}
		return rows;
	}

	function ancestorPrefixes(name: string): string[] {
		const stripped = name.endsWith('/') ? name.slice(0, -1) : name;
		const parts = stripped.split('/').filter(Boolean);
		const result: string[] = [];
		let acc = '';
		for (let i = 0; i < parts.length - 1; i++) {
			acc += parts[i] + '/';
			result.push(acc);
		}
		if (name.endsWith('/')) result.push(name);
		return result;
	}

	const treeRows = $derived(() => {
		const hasQuery = filterText.length > 0;
		const constrained = hasQuery || Object.keys(view.filters).length > 0;
		if (hasQuery && searchScope === 'all') return view.rows.map(obj => ({ obj, depth: 0, isDir: false, isExpanded: false, isLoading: false, fullPath: true, contextOnly: false }));
		if (hasQuery && searchScope === 'current') return view.rows.map(obj => ({ obj, depth: 0, isDir: isDirectory(obj), isExpanded: false, isLoading: false, fullPath: false, contextOnly: false }));
		if (!constrained) return buildTreeRows(prefix, 0, expandedDirs, null);
		const matchSet = new Set(view.rows.map(row => row.name));
		const effective = new Set(expandedDirs);
		if ((hasQuery && searchScope === 'expanded') || Object.keys(view.filters).length > 0) for (const row of view.rows) for (const ancestor of ancestorPrefixes(row.name)) effective.add(ancestor);
		return buildTreeRows(prefix, 0, effective, matchSet);
	});

	// 그리드는 현재 prefix 의 직속 자식만 보여준다 — expandedDirs 와 무관하다.
	const gridRows = $derived(() => view.rows.map(obj => ({
		obj, depth: 0, isDir: isDirectory(obj), isExpanded: false, isLoading: false,
		fullPath: searchScope === 'all' && filterText.length > 0,
		contextOnly: false,
	})));

	function isContextOnly(name: string): boolean {
		return opts.mode() === 'user' && viewMode === 'list' && treeRows().some(row => row.contextOnly && row.obj.name === name);
	}

	function visibleObjectNames(): string[] {
		if (opts.mode() !== 'user') return filteredObjects().map((object) => object.name);
		return (viewMode === 'grid' ? gridRows() : treeRows()).filter(row => !row.contextOnly).map((row) => row.obj.name);
	}


	function visibleSelectedCount(): number {
		return visibleObjectNames().filter((name) => selected.has(name)).length;
	}

	function toggleSelectAll() {
		if (bulkDeleting || bulkMoving) return;
		const visibleNames = visibleObjectNames();
		selected = visibleNames.length > 0 && visibleNames.every((name) => selected.has(name))
			? new Set()
			: new Set(visibleNames);
	}

	// ——— 액션 ———
	async function bulkDelete() {
		const submitted = [...selected].filter(name => !isContextOnly(name));
		if (submitted.length === 0) return;
		const requestContainer = opts.containerName();
		const requestToken = opts.token();
		const requestProject = opts.projectId();
		const dirs = submitted.filter(n => {
			const obj = findObject(n);
			return obj && isDirectory(obj);
		});
		const msg = dirs.length > 0
			? t('dialogs.controller.delete.bulkConfirmWithDirectories', { count: submitted.length, directoryCount: dirs.length })
			: t('dialogs.controller.delete.bulkConfirm', { count: submitted.length });
		if (!(await confirmDialog(msg))) return;
		const observation = observe('mutation', 'delete');
		bulkDeleting = true;
		try {
			const result = await observation.client.post<{ deleted?: string[]; failed?: { name: string; error?: string }[] }>(
				`/api/v1/object-storage/${encodeURIComponent(requestContainer)}/objects/bulk-delete`,
				{ objects: submitted, recursive: true },
				requestToken, requestProject
			);
			const deleted = result.deleted ?? [];
			const failedCount = result.failed?.length ?? Math.max(0, submitted.length - deleted.length);
			if (deleted.length) toast.success(t('dialogs.controller.delete.bulkSuccess', { count: deleted.length }));
			if (failedCount) toast.error(t('dialogs.controller.delete.bulkFailed', { count: failedCount }));
			if (opts.projectId() === requestProject && opts.containerName() === requestContainer) {
				selected = pruneSelectionByIds(selected, submitted.filter((name) => !deleted.includes(name)));
				observation.applied(failedCount ? 'error' : 'ready');
				await doRefresh({ experience: observation.ctx });
				loadContainerMeta(observation.ctx);
			}
			else experienceDiscarded(observation.ctx, 'stale');
		} catch {
			toast.error(t('dialogs.controller.delete.requestFailed'));
		} finally { bulkDeleting = false; }
	}

	async function downloadObject(name: string) {
		const ctx = beginExperienceAction('object_storage', 'export', 'resource.detail');
		const client = api.withExperience(ctx);
		let rejected = false;
		downloading = name;
		try {
			if (opts.mode() === 'user') {
				const { url } = await client.post<{ url: string; expires_in: number }>(
					`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(name)}/download-token`,
					{}, opts.token(), opts.projectId()
				);
				const absoluteUrl = url.startsWith('http') ? url : `${getBaseUrl()}${url}`;
				const a = document.createElement('a');
				a.href = absoluteUrl; a.rel = 'noopener';
				document.body.appendChild(a); a.click(); a.remove();
			} else {
				const { blob, filename } = await client.downloadBlob(
					`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(name)}/download`,
					opts.token(), opts.projectId()
				);
				downloadBlobAs(blob, filename);
			}
		} catch (e) {
			rejected = true;
			toast.error(t('dialogs.controller.download.failed', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally {
			downloading = null;
			// Observe the local download handoff only, not a completed browser save.
			if (ctx) {
				experienceState(ctx, rejected ? 'error' : 'ready');
				void experienceApplied(ctx);
			}
		}
	}

	async function deleteObject(name: string) {
		if (!(await confirmDialog(t('dialogs.controller.delete.confirm', { name: displayName(name) })))) return;
		deleting = name;
		const observation = observe('mutation', 'delete');
		try {
			await observation.client.delete(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(name)}`,
				opts.token(), opts.projectId()
			);
			await doRefresh({ experience: observation.ctx });
		} catch (e) {
			toast.error(t('dialogs.controller.delete.failed', { error: e instanceof ApiError ? e.message : String(e) }));
		} finally { deleting = null; }
	}

	async function showMeta(name: string) {
		showPreview = false; loadingMeta = true; selectedMeta = null;
		const observation = observe('metadata', 'inspect');
		try {
			selectedMeta = await observation.client.get<SwiftObjectMeta>(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(name)}/metadata`,
				opts.token(), opts.projectId()
			);
			observation.applied(selectedMeta ? 'ready' : 'empty');
		} catch { /* ignore */ }
		finally { loadingMeta = false; }
	}

	async function openPreview(obj: SwiftObject) {
		selectedMeta = null; showPreview = true;
		previewName = obj.name; previewContentType = obj.content_type;
		previewText = ''; previewUrl = ''; loadingPreview = true;
		const observation = observe('preview', 'open');
		const tok = opts.token(); const pid = opts.projectId();
		const encodedPath = `/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/${encObj(obj.name)}/preview`;
		try {
			const res = await fetchWithAuth(encodedPath, {}, tok, pid, { experience: observation.ctx });
			if (obj.content_type.startsWith('image/') || obj.content_type === 'application/pdf') {
				previewUrl = URL.createObjectURL(await res.blob());
			} else {
				previewText = await res.text();
			}
			observation.applied('ready');
		} catch { previewText = t('dialogs.controller.preview.failed'); observation.applied('error'); }
		finally { loadingPreview = false; }
	}

	function closePreview() {
		observations.delete('preview');
		showPreview = false;
		if (previewUrl) { URL.revokeObjectURL(previewUrl); previewUrl = ''; }
	}

	async function createDirectory() {
		if (!newDirName.trim()) { dirError = t('dialogs.controller.newDir.nameRequired'); return; }
		creatingDir = true; dirError = '';
		const observation = observe('mutation', 'create');
		try {
			await observation.client.post(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/directory`,
				{ path: prefix + newDirName.trim().replace(/\/$/, '') + '/' },
				opts.token(), opts.projectId()
			);
			showNewDir = false; newDirName = '';
			observation.applied('ready');
			await doRefresh({ experience: observation.ctx });
		} catch (e) {
			dirError = e instanceof ApiError ? e.message : t('dialogs.controller.newDir.failed');
			observation.applied('error');
		} finally { creatingDir = false; }
	}

	function openRename(name: string) {
		renameTarget = name;
		renameIsDir = isDirectory(findObject(name) ?? { name, bytes: 0, content_type: '', last_modified: '', etag: '' });
		renameNew = displayName(name).replace(/\/$/, '');
		renameError = ''; showRename = true;
	}

	async function doRename() {
		if (!renameNew.trim()) { renameError = t('dialogs.controller.rename.nameRequired'); return; }
		renaming = true; renameError = '';
		const observation = observe('mutation', 'update');
		try {
			let newFullName = prefix + renameNew.trim();
			if (renameIsDir) newFullName = newFullName.replace(/\/$/, '') + '/';
			await observation.client.post(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/rename`,
				{ source: renameTarget, new_name: newFullName }, opts.token(), opts.projectId()
			);
			showRename = false;
			observation.applied('ready');
			await doRefresh({ experience: observation.ctx });
		} catch (e) {
			renameError = e instanceof ApiError ? e.message : t('dialogs.controller.rename.failed');
			observation.applied('error');
		} finally { renaming = false; }
	}

	async function loadMoveContainers(parent?: ExperienceContext) {
		const observation = observe('move-containers', 'load', parent);
		try {
			moveContainers = await observation.client.get<SwiftContainer[]>('/api/v1/object-storage', opts.token(), opts.projectId());
			observation.applied(moveContainers.length ? 'ready' : 'empty');
		} catch { moveContainers = []; observation.applied('error'); }
	}

	async function loadMoveDirectories(targetContainer: string, parent?: ExperienceContext) {
		const observation = observe('move-directories', 'load', parent);
		moveLoadingDirs = true;
		try {
			const all = await observation.client.get<SwiftObject[]>(
				`/api/v1/object-storage/${encodeURIComponent(targetContainer)}/objects?delimiter=/`,
				opts.token(), opts.projectId()
			);
			moveDirectories = [moveRoot, ...all
				.filter(o => o.is_dir === true || o.content_type === 'application/directory' || o.name.endsWith('/'))
				.map(o => o.name)];
			observation.applied(all.length ? 'ready' : 'empty');
		} catch { moveDirectories = [moveRoot]; observation.applied('error'); }
		finally { moveLoadingDirs = false; }
	}

	async function openMove(name: string) {
		moveTarget = name; moveDest = ''; moveDestContainer = opts.containerName();
		moveDestinationChosen = false;
		moveSelectedDir = ''; moveError = ''; showMove = true;
		const ctx = beginExperienceAction('object_storage', 'open', 'shared.modal');
		await Promise.all([loadMoveContainers(ctx), loadMoveDirectories(opts.containerName(), ctx)]);
	}

	function selectMoveDir(dir: string) {
		const stripped = moveTarget.replace(/\/$/, '');
		const bname = stripped.split('/').pop() || stripped;
		const filename = moveTarget.endsWith('/') ? bname + '/' : bname;
		if (dir === moveRoot) { moveSelectedDir = ''; moveDest = filename; }
		else { moveSelectedDir = dir; moveDest = dir + filename; }
		moveDestinationChosen = true;
	}

	function selectBulkMoveDir(dir: string) {
		moveSelectedDir = dir === moveRoot ? '' : dir;
		moveDest = moveSelectedDir;
		moveDestinationChosen = true;
	}

	async function onMoveContainerChange(newContainer: string) {
		moveDestContainer = newContainer; moveSelectedDir = ''; moveDest = '';
		moveDestinationChosen = false;
		await loadMoveDirectories(newContainer);
	}

	async function doMove() {
		if (!moveDestinationChosen) { moveError = t('dialogs.controller.move.destinationRequired'); return; }
		moving = true; moveError = '';
		const observation = observe('mutation', 'update');
		try {
			await observation.client.post(
				`/api/v1/object-storage/${encodeURIComponent(opts.containerName())}/objects/move`,
				{ source: moveTarget, destination: moveDest.trim(), dest_container: moveDestContainer || null },
				opts.token(), opts.projectId()
			);
			showMove = false;
			observation.applied('ready');
			await doRefresh({ experience: observation.ctx });
		} catch (e) {
			moveError = e instanceof ApiError ? e.message : t('dialogs.controller.move.failed');
			observation.applied('error');
		} finally { moving = false; }
	}

	async function openBulkMove() {
		if (![...selected].some(name => !isContextOnly(name))) return;
		moveDest = ''; moveDestContainer = opts.containerName();
		moveDestinationChosen = false;
		moveSelectedDir = ''; moveError = ''; showBulkMove = true;
		const ctx = beginExperienceAction('object_storage', 'open', 'shared.modal');
		await Promise.all([loadMoveContainers(ctx), loadMoveDirectories(opts.containerName(), ctx)]);
	}

	async function doBulkMove() {
		if (selected.size === 0) return;
		if (!moveDestinationChosen) { moveError = t('dialogs.controller.move.destinationRequired'); return; }
		const requestDest = moveDest.trim();
		const submitted = [...selected].filter(name => !isContextOnly(name));
		if (submitted.length === 0) return;
		const requestContainer = opts.containerName();
		const requestToken = opts.token();
		const requestProject = opts.projectId();
		const requestDestContainer = moveDestContainer;
		bulkMoving = true; moveError = '';
		const observation = observe('mutation', 'update');
		try {
			const results = await executeBulkMutations(submitted, async (name) => {
				const isDir2 = isDirectory(findObject(name) ?? { name, bytes: 0, content_type: '', last_modified: '', etag: '' });
				const basename = isDir2
					? `${name.replace(/\/$/, '').split('/').pop() || name}/`
					: name.split('/').pop() || name;
				const destination = requestDest
					? `${requestDest.replace(/\/$/, '')}/${basename}`
					: basename;
				await observation.client.post(
					`/api/v1/object-storage/${encodeURIComponent(requestContainer)}/objects/move`,
					{ source: name, destination, dest_container: requestDestContainer || null },
					requestToken, requestProject
				);
			});
			const moved = results.filter((result) => result.ok).map((result) => result.id);
			const failedCount = results.length - moved.length;
			if (moved.length) toast.success(t('dialogs.controller.move.bulkSuccess', { count: moved.length }));
			if (failedCount) toast.error(t('dialogs.controller.move.bulkFailed', { count: failedCount }));
			if (opts.projectId() === requestProject && opts.containerName() === requestContainer) {
				showBulkMove = false;
				selected = pruneSelectionByIds(selected, submitted.filter((name) => !moved.includes(name)));
				observation.applied(failedCount ? 'error' : 'ready');
				await doRefresh({ experience: observation.ctx });
				loadContainerMeta(observation.ctx);
			}
			else experienceDiscarded(observation.ctx, 'stale');
		} finally { bulkMoving = false; }
	}

	function handleDrop(e: DragEvent) {
		const ctx = beginExperienceAction('object_storage', 'submit', 'resource.list');
		const refreshFn = opts.mode() === 'user'
			? () => refreshAll({ silent: true, experience: ctx })
			: () => load({ silent: true, experience: ctx });
		for (const f of Array.from(e.dataTransfer?.files ?? [])) {
			uploadQueue.enqueue(f, {
				containerName: opts.containerName(),
				prefix,
				token: opts.token(),
				projectId: opts.projectId(),
				onComplete: (job) => { if (job.status === 'success') refreshFn(); }
			});
		}
	}

	function onResizeStart(e: MouseEvent, col: keyof typeof colWidths, tableEl: HTMLTableElement | null) {
		e.preventDefault();
		const startX = e.clientX;
		const startW = colWidths[col];
		const tableW = tableEl?.offsetWidth ?? 800;
		const onMove = (ev: MouseEvent) => {
			const diff = ((ev.clientX - startX) / tableW) * 100;
			colWidths[col] = Math.max(5, startW + diff);
		};
		const onUp = () => {
			document.removeEventListener('mousemove', onMove);
			document.removeEventListener('mouseup', onUp);
		};
		document.addEventListener('mousemove', onMove);
		document.addEventListener('mouseup', onUp);
	}

	// ——— effects ———
	$effect(() => {
		if (opts.mode() === 'user' && searchScope === 'all' && filterText.length > 0 && allObjectsCache === null && !allObjectsLoading && !allObjectsError) {
			fetchAllObjects();
		}
	});

	// A prop-object republish is not an owner transition (for example verified token rotation).
	const readOwner = $derived(JSON.stringify([opts.containerName(), opts.projectId(), opts.mode(), opts.ownerKey()]));
	$effect(() => {
		void readOwner;
		untrack(() => {
			const cn = opts.containerName();
			const pid = opts.projectId();
			const mode = opts.mode();
			observationGeneration++;
			observations.clear();
			prefix = '';
			objects = [];
			loadError = false;
			allObjectsError = false;
			listErrorExperience = undefined;
			allErrorExperience = undefined;
			selected = new Set();
			filterText = '';
			view.reset();
			selectedMeta = null;
			showPreview = false;
			containerMeta = null;
			showMove = false;
			showBulkMove = false;
			moveDest = '';
			moveSelectedDir = '';
			moveDestinationChosen = false;
			moveError = '';
			moveContainers = [];
			moveDirectories = [];
			if (mode === 'user') searchScope = 'current';
			expandedDirs.clear();
			dirCache.clear();
			dirLoading.clear();
			allObjectsLoading = false;
			disposeThumbnails();
			allObjectsCache = null;
			if (!cn || !pid) return;
			loadCurrent();
			loadContainerMeta();
		});
	});

	// ——— 반환 ———
	return {
		get mode() { return opts.mode(); },
		get containerName() { return opts.containerName(); },
		get objects() { return objects; },
		get loading() { return loading; },
		get loadError() { return loadError || (searchScope === 'all' && filterText.length > 0 && allObjectsError); },
		get loadErrorExperience() {
			return searchScope === 'all' && filterText.length > 0 && allObjectsError
				? allErrorExperience : loadError ? listErrorExperience : undefined;
		},
		get prefix() { return prefix; },
		get deleting() { return deleting; },
		get downloading() { return downloading; },
		get selected() { return selected; },
		set selected(v: Set<string>) { selected = v; },
		get bulkDeleting() { return bulkDeleting; },
		get filterText() { return filterText; },
		set filterText(v: string) {
			if (filterText !== v) selected = new Set();
			filterText = v;
		},
		view,
		get showUpload() { return showUpload; },
		set showUpload(v: boolean) { showUpload = v; },
		get dragActive() { return dragActive; },
		set dragActive(v: boolean) { dragActive = v; },
		get showNewDir() { return showNewDir; },
		set showNewDir(v: boolean) { showNewDir = v; },
		get newDirName() { return newDirName; },
		set newDirName(v: string) { newDirName = v; },
		get creatingDir() { return creatingDir; },
		get dirError() { return dirError; },
		get showRename() { return showRename; },
		set showRename(v: boolean) { showRename = v; },
		get renameTarget() { return renameTarget; },
		get renameNew() { return renameNew; },
		set renameNew(v: string) { renameNew = v; },
		get renameIsDir() { return renameIsDir; },
		get renaming() { return renaming; },
		get renameError() { return renameError; },
		get showMove() { return showMove; },
		set showMove(v: boolean) { showMove = v; },
		get moveTarget() { return moveTarget; },
		get moveDest() { return moveDest; },
		get moveDestContainer() { return moveDestContainer; },
		get moveDestinationChosen() { return moveDestinationChosen; },
		set moveDestContainer(v: string) { moveDestContainer = v; },
		get moving() { return moving; },
		get moveError() { return moveError; },
		get moveContainers() { return moveContainers; },
		get moveDirectories() { return moveDirectories; },
		get moveLoadingDirs() { return moveLoadingDirs; },
		get moveSelectedDir() { return moveSelectedDir; },
		get showBulkMove() { return showBulkMove; },
		set showBulkMove(v: boolean) { showBulkMove = v; },
		get bulkMoving() { return bulkMoving; },
		get showPreview() { return showPreview; },
		set showPreview(v: boolean) { showPreview = v; },
		get previewName() { return previewName; },
		get previewContentType() { return previewContentType; },
		get previewText() { return previewText; },
		get loadingPreview() { return loadingPreview; },
		get previewUrl() { return previewUrl; },
		get selectedMeta() { return selectedMeta; },
		set selectedMeta(v: SwiftObjectMeta | null) { selectedMeta = v; },
		get loadingMeta() { return loadingMeta; },
		get containerMeta() { return containerMeta; },
		get containerMetaLoading() { return !!metaPending?.current(); },
		get colWidths() { return colWidths; },
		// user-only
		get searchScope() { return searchScope; },
		set searchScope(v: 'current' | 'expanded' | 'all') {
			if (searchScope !== v) selected = new Set();
			searchScope = v;
		},
		get expandedDirs() { return expandedDirs; },
		get dirCache() { return dirCache; },
		get dirLoading() { return dirLoading; },
		get allObjectsCache() { return allObjectsCache; },
		get allObjectsLoading() { return allObjectsLoading; },
		get viewMode() { return viewMode; },
		set viewMode(v: ObjectView) {
			if (viewMode === v) return;
			viewMode = v;
			writeObjectView(v);
			// 그리드에는 펼친 트리 검색 범위가 없다.
			if (v === 'grid' && searchScope === 'expanded') searchScope = 'current';
			selected = new Set();
		},
		// derived
		get breadcrumbs() { return breadcrumbs; },
		get filteredObjects() { return filteredObjects(); },
		get treeRows() { return treeRows(); },
		get gridRows() { return gridRows(); },
		get selectedCount() { return [...selected].filter(name => !isContextOnly(name)).length; },
		get visibleObjectCount() { return visibleObjectNames().length; },
		get visibleSelectedCount() { return visibleSelectedCount(); },
		// helpers
		isDirectory,
		isPreviewable,
		displayName,
		baseName,
		breadcrumbPrefix,
		encObj,
		isThumbnailable,
		thumbnailUrl,
		requestThumbnail,
		disposeThumbnails,
		// handlers
		load,
		refreshAll,
		doRefresh,
		fetchDir,
		fetchAllObjects,
		toggleExpand,
		navigatePrefix,
		toggleSelect,
		toggleSelectAll,
		bulkDelete,
		downloadObject,
		deleteObject,
		showMeta,
		openPreview,
		closePreview,
		createDirectory,
		openRename,
		doRename,
		openMove,
		selectMoveDir,
		selectBulkMoveDir,
		onMoveContainerChange,
		doMove,
		openBulkMove,
		doBulkMove,
		handleDrop,
		loadContainerMeta,
		onResizeStart,
	};
}

export type ObjectBrowserStore = ReturnType<typeof createObjectBrowserStore>;

export function provideObjectBrowser(store: ObjectBrowserStore) {
	setContext(OBJECT_BROWSER_KEY, store);
}

export function useObjectBrowser(): ObjectBrowserStore {
	return getContext<ObjectBrowserStore>(OBJECT_BROWSER_KEY);
}
