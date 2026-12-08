<script module lang="ts">
	export type SourcesTab = 'search' | 'web' | 'documents';
</script>

<script lang="ts">
	import SlidePanel from '$lib/components/SlidePanel.svelte';
	import Tabs from '$lib/components/ui/Tabs.svelte';
	import SourceMonogram from '$lib/components/ui/SourceMonogram.svelte';
	import { citationDomain, citationHref, citationLabel, citationLocation, citationSourceLabel } from '$lib/api/chatCitations';
	import { documentIdentity, domainMonogram, sourceTone, type MessageSources } from '$lib/api/chatSourceIndex';
	import { taskLabelForTool } from '$lib/api/chatTaskLabels';
	import { t } from '$lib/i18n/ns/chat-panel';

	interface Props {
		open: boolean;
		sources: MessageSources;
		/** message: 특정 답변의 근거, conversation: 대화 전체 근거. */
		scope?: 'message' | 'conversation';
		tab?: SourcesTab;
		onTabChange?: (tab: SourcesTab) => void;
		onShowConversation?: () => void;
		onClose: () => void;
	}
	let {
		open,
		sources,
		scope = 'conversation',
		tab = 'web',
		onTabChange,
		onShowConversation,
		onClose
	}: Props = $props();

	let localTab = $state<SourcesTab | null>(null);
	$effect(() => {
		// 바깥에서 탭(또는 범위)을 바꾸면 그 값을 따른다.
		void tab;
		void scope;
		localTab = null;
	});
	const activeTab = $derived<SourcesTab>(localTab ?? tab);

	function selectTab(value: string) {
		const next = value as SourcesTab;
		localTab = next;
		onTabChange?.(next);
	}

	const tabItems = $derived([
		{ value: 'search', label: `${t('sources.tabSearch')} ${sources.searches.length}`, panelId: 'chat-sources-tabpanel' },
		{ value: 'web', label: `${t('sources.tabWeb')} ${sources.web.length}`, panelId: 'chat-sources-tabpanel' },
		{ value: 'documents', label: `${t('sources.tabDocuments')} ${sources.documents.length}`, panelId: 'chat-sources-tabpanel' }
	]);
</script>

{#if open}
	<SlidePanel {onClose} width="w-full md:w-[26rem] max-w-full" resizable={false} ariaLabel={t('sources.ariaLabel')}>
		<section id="chat-sources-panel" class="sources-panel" aria-labelledby="chat-sources-heading">
			<header class="panel-head">
				<div>
					<h2 id="chat-sources-heading">
						{scope === 'message' ? t('sources.messageTitle') : t('sources.conversationTitle')}
					</h2>
					<p class="panel-desc">{scope === 'message' ? t('sources.messageDescription') : t('sources.description')}</p>
				</div>
				{#if scope === 'message' && onShowConversation}
					<button type="button" class="scope-btn" onclick={onShowConversation}>{t('sources.showConversation')}</button>
				{/if}
			</header>

			<Tabs id="chat-sources-tabs" value={activeTab} items={tabItems} onchange={selectTab} ariaLabel={t('sources.tabs')} class="sources-tabs" />

			<div id="chat-sources-tabpanel" role="tabpanel" aria-labelledby={`chat-sources-tabs-${activeTab}`} class="tabpanel">
				{#if activeTab === 'search'}
					{#if sources.searches.length === 0}
						<p class="empty">{t('sources.emptySearch')}</p>
					{:else}
						<ol class="list">
							{#each sources.searches as search (search.key)}
								<li class="search-item">
									<div class="row-head">
										<SourceMonogram kind="search" size="md" />
										<div class="min-w-0">
											<p class="query">“{search.query}”</p>
											<p class="meta">
												{t('sources.searchTool', { tool: taskLabelForTool(search.tool) })}
												{#if search.status === 'running'}<span class="state running">{t('sources.statusRunning')}</span>{/if}
												{#if search.status === 'failed'}<span class="state failed">{t('sources.statusFailed')}</span>{/if}
												{#if search.resultUrls.length}<span>· {t('sources.searchResults', { count: search.resultUrls.length })}</span>{/if}
											</p>
										</div>
									</div>
									{#if search.resultUrls.length}
										<ul class="result-chips">
											{#each search.resultUrls as url (url)}
												{@const domain = citationDomain(url)}
												{@const resultHref = citationHref({ source_kind: 'web', url })}
												{#if resultHref}
													<li>
														<a href={resultHref} target="_blank" rel="noopener noreferrer nofollow" title={url}>
															<SourceMonogram kind="web" monogram={domainMonogram(domain)} tone={sourceTone(domain)} />
															<span>{domain}</span>
														</a>
													</li>
												{/if}
											{/each}
										</ul>
									{/if}
								</li>
							{/each}
						</ol>
					{/if}
				{:else if activeTab === 'web'}
					{#if sources.web.length === 0}
						<p class="empty">{t('sources.emptyWeb')}</p>
					{:else}
						<ol class="list">
							{#each sources.web as entry, index (entry.key)}
								{@const webHref = citationHref({ source_kind: 'web', url: entry.url })}
								<li class="web-item">
									<div class="row-head">
										<SourceMonogram kind="web" size="md" monogram={domainMonogram(entry.domain)} tone={sourceTone(entry.domain)} />
										<div class="min-w-0 grow">
											<p class="meta">
												<span class="num">{index + 1}</span>
												<span>{entry.domain}</span>
												{#if entry.cited}<span class="tag">{t('sources.cited')}</span>{/if}
												{#if entry.fetched}<span class="tag subtle">{t('sources.fetched')}</span>{/if}
												{#if entry.status === 'running'}<span class="state running">{t('sources.statusRunning')}</span>{/if}
												{#if entry.status === 'failed'}<span class="state failed">{t('sources.statusFailed')}</span>{/if}
											</p>
											{#if webHref}
												<a class="source-link" href={webHref} target={webHref.startsWith('/lumen/sources/') ? undefined : '_blank'} rel="noopener noreferrer nofollow" aria-label={t('sources.openInNewTab', { title: entry.title ?? entry.domain })}>
													<span class="title">{entry.title ?? entry.domain}</span>
													<span class="url">{entry.url}</span>
												</a>
											{:else}
												<p class="title">{entry.title ?? entry.domain}</p>
												<p class="url">{entry.url}</p>
											{/if}
										</div>
									</div>
									{#if entry.quote}
										<blockquote class="quote" aria-label={t('sources.quote')}>{entry.quote}</blockquote>
									{/if}
									{#if entry.preview}
										{#if entry.preview.length > 220}
											<details class="preview">
												<summary>
													<span class="clamp">{entry.preview}</span>
													<span class="more">{t('sources.viewContent')}</span>
												</summary>
												<p class="full">{entry.preview}</p>
											</details>
										{:else}
											<p class="snippet">{entry.preview}</p>
										{/if}
									{/if}
								</li>
							{/each}
						</ol>
					{/if}
				{:else}
					{#if sources.documents.length === 0}
						<p class="empty">{t('sources.emptyDocuments')}</p>
					{:else}
						<ol class="list">
							{#each sources.documents as doc, index (`${documentIdentity(doc)}:${doc.page ?? ''}:${doc.line_start ?? ''}:${index}`)}
								{@const location = citationLocation(doc)}
								{@const href = citationHref(doc)}
								<li class="doc-item">
									<div class="row-head">
										<SourceMonogram kind="document" size="md" tone={sourceTone(documentIdentity(doc))} />
										<div class="min-w-0 grow">
											<p class="meta">
												<span class="num">{index + 1}</span>
												<span>{doc.path ? t('sources.tabDocuments') : citationSourceLabel(doc)}</span>
											</p>
											{#if href}
												<a class="source-link" {href} target={href.startsWith('/lumen/sources/') ? undefined : '_blank'} rel="noopener noreferrer nofollow">
													<span class="title">{citationLabel(doc)}</span>
												</a>
											{:else}
												<p class="title">{citationLabel(doc)}</p>
											{/if}
											{#if doc.path}<p class="path">{doc.path}</p>{/if}
											{#if location}
												<p class="location"><span class="sr-only">{t('sources.location')}: </span>{location}</p>
											{/if}
										</div>
									</div>
									{#if doc.quote}
										<blockquote class="quote" aria-label={t('sources.quote')}>{doc.quote}</blockquote>
									{/if}
									{#if doc.snippet && doc.snippet !== doc.quote}
										<p class="snippet">{doc.snippet}</p>
									{/if}
								</li>
							{/each}
						</ol>
					{/if}
				{/if}
			</div>
		</section>
	</SlidePanel>
{/if}

<style>
	.sources-panel {
		padding: 0 1rem 1.5rem;
	}
	.panel-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 0.75rem;
		margin-bottom: 0.75rem;
	}
	h2 {
		margin: 0;
		font-size: 1rem;
		font-weight: 600;
		color: var(--color-ink-0);
	}
	.panel-desc {
		margin: 0.35rem 0 0;
		font-size: 0.75rem;
		line-height: 1.5;
		color: var(--color-ink-2);
	}
	.scope-btn {
		flex: 0 0 auto;
		min-block-size: 2rem;
		padding: 0.3rem 0.65rem;
		border: 1px solid var(--color-line-2);
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--color-ink-1);
		font-size: 0.75rem;
		cursor: pointer;
	}
	.scope-btn:hover { background: var(--color-surface-sunken); }
	.scope-btn:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.tabpanel {
		padding-top: 0.25rem;
	}
	.empty {
		padding: 2rem 0;
		font-size: 0.875rem;
		line-height: 1.6;
		color: var(--color-ink-2);
	}
	.list {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.list > li {
		padding: 0.9rem 0;
		border-bottom: 1px solid var(--color-line);
	}
	.list > li:last-child { border-bottom: none; }
	.row-head {
		display: flex;
		align-items: flex-start;
		gap: 0.65rem;
	}
	.min-w-0 { min-inline-size: 0; }
	.grow { flex: 1 1 auto; }
	.query {
		margin: 0.15rem 0 0;
		font-size: 0.875rem;
		font-weight: 600;
		line-height: 1.45;
		color: var(--color-ink-0);
		overflow-wrap: anywhere;
	}
	.meta {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.3rem 0.45rem;
		margin: 0.15rem 0 0.2rem;
		font-size: 0.75rem;
		color: var(--color-ink-2);
	}
	.num {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-inline-size: 1.1rem;
		block-size: 1.1rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-sm);
		background: var(--color-surface-sunken);
		font-size: 0.6875rem;
		font-variant-numeric: tabular-nums;
	}
	.tag {
		padding: 0 0.35rem;
		border-radius: 999px;
		background: color-mix(in oklab, var(--color-accent) 16%, transparent);
		color: var(--color-ink-1);
		font-size: 0.6875rem;
	}
	.tag.subtle { background: var(--color-surface-sunken); }
	.state { font-size: 0.6875rem; }
	.state.running { color: var(--color-state-info-text); }
	.state.failed { color: var(--color-state-danger-text); }
	.source-link {
		display: block;
		border-radius: var(--radius-md);
		color: var(--color-accent);
		text-decoration: none;
		overflow-wrap: anywhere;
	}
	.source-link:visited { color: var(--color-accent-2); }
	.source-link:hover .title { text-decoration: underline; }
	.source-link:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.title {
		display: block;
		margin: 0;
		font-size: 0.875rem;
		font-weight: 500;
		line-height: 1.45;
		overflow-wrap: anywhere;
	}
	.doc-item .title { color: var(--color-ink-0); }
	.url,
	.path {
		display: block;
		margin: 0.15rem 0 0;
		font-size: 0.6875rem;
		color: var(--color-ink-2);
		word-break: break-all;
	}
	.path { font-family: var(--font-mono); }
	.location {
		display: inline-flex;
		margin: 0.35rem 0 0;
		padding: 0.1rem 0.45rem;
		border: 1px solid var(--color-line);
		border-radius: var(--radius-sm);
		font-size: 0.6875rem;
		font-variant-numeric: tabular-nums;
		color: var(--color-ink-1);
	}
	.quote {
		margin: 0.6rem 0 0 2.4rem;
		padding: 0.45rem 0.65rem;
		border-inline-start: 3px solid var(--color-warm);
		border-radius: 0 var(--radius-md) var(--radius-md) 0;
		background: color-mix(in oklab, var(--color-warm) 9%, transparent);
		font-size: 0.8125rem;
		line-height: 1.55;
		color: var(--color-ink-0);
		white-space: pre-line;
		overflow-wrap: anywhere;
	}
	.snippet,
	.full {
		margin: 0.5rem 0 0 2.4rem;
		font-size: 0.8125rem;
		line-height: 1.55;
		color: var(--color-ink-2);
		white-space: pre-line;
		overflow-wrap: anywhere;
	}
	.preview { margin: 0.5rem 0 0 2.4rem; }
	.preview summary {
		list-style: none;
		cursor: pointer;
		font-size: 0.8125rem;
		line-height: 1.55;
		color: var(--color-ink-2);
	}
	.preview summary::-webkit-details-marker { display: none; }
	.preview summary:focus-visible { outline: none; box-shadow: var(--focus-ring); border-radius: var(--radius-sm); }
	.preview .clamp {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		overflow: hidden;
		overflow-wrap: anywhere;
	}
	.preview[open] .clamp { display: none; }
	.preview .more {
		display: inline-block;
		margin-top: 0.2rem;
		font-size: 0.75rem;
		color: var(--color-accent);
	}
	.preview[open] .more { display: none; }
	.preview .full { margin-left: 0; margin-top: 0; }
	.result-chips {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
		margin: 0.55rem 0 0 2.4rem;
		padding: 0;
		list-style: none;
	}
	.result-chips a {
		display: inline-flex;
		align-items: center;
		gap: 0.3rem;
		min-block-size: 1.75rem;
		padding: 0.15rem 0.5rem 0.15rem 0.2rem;
		border: 1px solid var(--color-line);
		border-radius: 999px;
		color: var(--color-ink-1);
		font-size: 0.6875rem;
		text-decoration: none;
	}
	.result-chips a:hover { background: var(--color-surface-sunken); }
	.result-chips a:focus-visible { outline: none; box-shadow: var(--focus-ring); }
	.sr-only {
		position: absolute;
		inline-size: 1px;
		block-size: 1px;
		overflow: hidden;
		clip-path: inset(50%);
		white-space: nowrap;
	}
	:global(.sources-tabs) { margin-bottom: 0.25rem; }
</style>
