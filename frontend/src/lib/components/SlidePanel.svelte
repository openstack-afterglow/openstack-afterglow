<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import type { Snippet } from 'svelte';
  import { dialogFocus } from '$lib/utils/dialogFocus';
  import { motionDuration } from '$lib/utils/motion';
  import { t } from '$lib/i18n/ns/shared';
  import { sidebarExpanded } from '$lib/stores/sidebar';
  import { closeOnPagePress, createInsetPanel, type InsetPlan } from '$lib/utils/insetPanel';

  interface Props {
    onClose: () => void;
    width?: string;
    resizable?: boolean;
    storageKey?: string;
    dataTour?: string;
    ariaLabel?: string;
    labelledBy?: string;
    /** `flow` gives the button a row above the content; `overlay` lays it over content that fills the panel. */
    closePlacement?: 'flow' | 'overlay';
    /** Title and actions in the row of the close button. They stay in place while the content scrolls. */
    header?: Snippet;
    children: Snippet;
  }

  let {
    onClose,
    width = 'w-full md:w-[75vw] max-w-5xl',
    resizable = true,
    storageKey,
    dataTour,
    ariaLabel,
    labelledBy,
    closePlacement = 'flow',
    header,
    children,
  }: Props = $props();

  const MIN_PX = 360;

  let widthPx = $state<number | null>(null);
  let panelEl = $state<HTMLElement | null>(null);
  let isDesktop = $state<boolean>(true);
  let viewportWidth = $state(typeof window === 'undefined' ? 0 : window.innerWidth);
  let frameEl = $state<HTMLElement | null>(null);
  let plan = $state<InsetPlan>({ inset: false, width: 0, fold: false });
  const insetPane = createInsetPanel();
  function sidebarWidthPixels(): number {
    const root = getComputedStyle(document.documentElement);
    const value = root.getPropertyValue('--app-sidebar-offset').trim();
    if (value.endsWith('rem')) return parseFloat(value) * parseFloat(root.fontSize);
    const parsed = parseFloat(value);
    return Number.isFinite(parsed) ? parsed : 240;
  }

  function maxPanelWidth(): number {
    // A pushing pane may grow until the page reaches its minimum beside the folded rail.
    if (plan.inset) return Math.max(MIN_PX, viewportWidth - (sidebarWidthPixels() ? 68 : 0) - 576);
    return Math.max(MIN_PX, viewportWidth - sidebarWidthPixels());
  }

  function clampPanelWidth(value: number): number {
    return Math.max(MIN_PX, Math.min(maxPanelWidth(), value));
  }

  function resolvedKey(): string {
    return storageKey ?? `slidePanel.${window.location.pathname}.width`;
  }

  $effect(() => {
    const mq = window.matchMedia('(min-width: 768px)');
    const update = () => {
      isDesktop = mq.matches;
      viewportWidth = window.innerWidth;
    };
    update();
    window.addEventListener('resize', update);
    mq.addEventListener('change', update);
    return () => {
      window.removeEventListener('resize', update);
      mq.removeEventListener('change', update);
    };
  });
  onMount(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    queueMicrotask(() => panelEl?.querySelector<HTMLElement>('[data-slide-panel-close]')?.focus());
    return () => {
      if (opener?.isConnected && !opener.inert) opener.focus({ preventScroll: true });
    };
  });

  $effect(() => {
    const viewport = viewportWidth;
    const preferred = widthPx;
    void $sidebarExpanded;
    untrack(() => {
      const next = insetPane.plan(viewport, preferred);
      if (next.inset !== plan.inset || next.width !== plan.width || next.fold !== plan.fold) plan = next;
    });
  });
  $effect(() => {
    const panel = panelEl;
    if (!panel || !plan.inset) {
      insetPane.reserve(0);
      return;
    }
    const measure = () => insetPane.reserve(panel.offsetWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(panel);
    return () => observer.disconnect();
  });
  $effect(() => {
    if (frameEl && plan.inset) return closeOnPagePress(frameEl, onClose);
  });
  onMount(() => () => insetPane.release());

  // 마운트 시 저장된 폭 복원
  $effect(() => {
    const saved = localStorage.getItem(resolvedKey());
    if (saved !== null) {
      const n = parseInt(saved, 10);
      if (!isNaN(n)) widthPx = n;
    }
  });

  // widthPx 변경 시 영속화
  $effect(() => {
    if (widthPx !== null) {
      localStorage.setItem(resolvedKey(), String(widthPx));
    }
  });

  function onHandleMouseDown(e: MouseEvent) {
    e.preventDefault();
    const startX = e.clientX;
    const startW = widthPx ?? panelEl?.offsetWidth ?? 600;
    document.body.style.userSelect = 'none';
    document.body.style.cursor = 'col-resize';

    function onMove(ev: MouseEvent) {
      viewportWidth = window.innerWidth;
      widthPx = clampPanelWidth(startW + (startX - ev.clientX));
    }

    function onUp() {
      document.body.style.userSelect = '';
      document.body.style.cursor = '';
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    }

    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  }

  function onHandleDblClick() {
    widthPx = null;
    localStorage.removeItem(resolvedKey());
  }
</script>

<!-- Phones get a full sheet, tablets an overlay; from 1024px the pane is inset and pushes the page. -->
<div
  bind:this={frameEl}
  use:dialogFocus={{ enabled: !isDesktop, onEscape: onClose, initialFocus: '[data-slide-panel-close]' }}
  class="app-panel-frame fixed z-[var(--z-modal)] flex justify-end md:z-[var(--z-panel)]"
  class:app-panel-inset={plan.inset}
  style:width={plan.inset ? `${plan.width}px` : undefined}
  role="dialog"
  aria-modal={isDesktop ? undefined : 'true'}
  aria-label={labelledBy ? undefined : ariaLabel}
  aria-labelledby={labelledBy}
  onkeydown={(event) => {
    if (isDesktop && event.key === 'Escape' && !event.defaultPrevented) onClose();
  }}
  tabindex="-1"
>
  {#if !plan.inset}
    <button
      type="button"
      class="motion-fade absolute inset-0 cursor-default bg-surface-scrim-soft"
      onclick={onClose}
      aria-label={t('slidePanel.closeOverlay')}
      tabindex={isDesktop ? -1 : 0}
    ></button>
  {/if}
  <div
    bind:this={panelEl}
    data-tour={dataTour}
    class="motion-enter @container/panel relative flex h-full min-w-0 flex-col border-line bg-surface-raised [--motion-enter-offset:0rem] [--motion-enter-x:1.5rem] {plan.inset ? 'overflow-hidden rounded-xl border' : 'border-l shadow-[var(--shadow-restraint)]'} {width}"
    style={isDesktop && widthPx !== null ? `width: ${widthPx}px; max-width: 100%` : ''}
  >
    <!-- One button for both placements, so that it keeps the focus when the placement changes. It is shown at the
         end of the row and stays first in the tab order. -->
    <div class={closePlacement === 'overlay' ? '' : `flex flex-none items-center justify-end gap-3 px-3 ${header ? 'min-h-14 border-b border-line py-2 pl-4 md:pl-8' : 'pb-1 pt-2'}`}>
      <button
        type="button"
        data-slide-panel-close
        class="flex flex-none items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-surface-selected hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)] {closePlacement === 'overlay' ? 'absolute right-3 top-3 z-20 size-11' : 'order-last size-9 border border-line'}"
        onclick={onClose}
        aria-label={t('slidePanel.closeButton')}
      >×</button>
      {#if header && closePlacement === 'flow'}<div class="min-w-0 flex-1">{@render header()}</div>{/if}
    </div>
    {#if resizable && isDesktop}
      <!-- 폭 조정 핸들: 태블릿/데스크톱에서만 노출, 더블클릭으로 기본값 리셋 -->
      <div
        class="absolute inset-y-0 left-0 z-10 hidden w-1 cursor-col-resize hover:bg-[var(--color-line-2)] md:block"
        aria-hidden="true"
        onmousedown={onHandleMouseDown}
        ondblclick={onHandleDblClick}
      ></div>
    {/if}
    <!-- The only scroll area. Content that has its own (a wizard with a footer) fills it with `h-full`. -->
    <div data-slide-panel-body class="min-h-0 flex-1 overflow-y-auto overscroll-contain">{@render children()}</div>
  </div>
</div>
