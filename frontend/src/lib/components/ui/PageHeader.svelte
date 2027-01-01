<script lang="ts">
  import type { Snippet } from 'svelte';

  import OverflowMenu from './OverflowMenu.svelte';

  interface Props {
    breadcrumb: string;
    title: string;
    subtitle?: string;
    actions?: Snippet;
    /** Secondary actions, behind one menu after `actions`. Call the given function before opening something else. */
    overflow?: Snippet<[close: () => void]>;
    /** Short status (counts, scope) shown beside the title instead of on a row of its own. */
    meta?: Snippet;
    class?: string;
  }

  let { breadcrumb, title, subtitle, actions, overflow, meta, class: className = '' }: Props = $props();
</script>

<div class="page-header {className}">
  <div class="page-header-main">
    <div class="page-header-titlerow">
      <div class="page-header-breadcrumb">{breadcrumb}</div>
      <h1 class="page-header-title">{title}</h1>
      {#if meta}<div class="page-header-meta">{@render meta()}</div>{/if}
    </div>
    {#if subtitle}
      <p class="page-header-subtitle" title={subtitle}>{subtitle}</p>
    {/if}
  </div>
  {#if actions || overflow}
    <div class="page-header-actions">
      {@render actions?.()}
      {#if overflow}<OverflowMenu children={overflow} />{/if}
    </div>
  {/if}
</div>

<style>
  /* One compact title row and one description line: the first screen belongs to the content. */
  .page-header {
    display: flex;
    min-width: 0;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem 1rem;
    margin-bottom: 0.75rem;
  }
  .page-header-main {
    min-width: 0;
    flex: 1 1 12rem;
  }
  .page-header-titlerow {
    display: flex;
    min-width: 0;
    flex-wrap: wrap;
    align-items: baseline;
    column-gap: 0.5rem;
  }
  .page-header-breadcrumb,
  .page-header-meta {
    font-size: var(--type-support);
    color: var(--color-ink-2);
  }
  .page-header-breadcrumb {
    display: none;
    font-weight: 500;
    letter-spacing: -0.01em;
  }
  .page-header-title {
    margin: 0;
    min-width: 0;
    overflow-wrap: anywhere;
    color: var(--color-ink-0);
    font-size: var(--type-console-title);
    font-weight: 600;
    line-height: 1.75rem;
    letter-spacing: -0.015em;
  }
  .page-header-subtitle {
    margin: 0;
    overflow: hidden;
    font-size: var(--type-support);
    line-height: 1.25rem;
    color: var(--color-ink-2);
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 2;
    line-clamp: 2;
  }
  .page-header-actions {
    display: flex;
    max-width: 100%;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 0.5rem;
    margin-left: auto;
  }
  /* Controls keep their text on one line and share one height; a full row wraps whole controls. */
  .page-header-actions > :global(button),
  .page-header-actions > :global(a) { flex: none; min-height: var(--control-height); white-space: nowrap; }
  @media (max-width: 767px), (pointer: coarse) {
    .page-header-actions > :global(button),
    .page-header-actions > :global(a) { min-height: var(--control-touch-height); }
  }
  @media (min-width: 768px) {
    .page-header-breadcrumb {
      display: block;
    }
    .page-header-subtitle {
      display: block;
      white-space: nowrap;
      text-overflow: ellipsis;
    }
  }
  @media (min-width: 1024px) {
    .page-header {
      flex-wrap: nowrap;
    }
    .page-header-actions {
      max-width: 80%;
      flex-shrink: 0;
    }
  }
</style>
