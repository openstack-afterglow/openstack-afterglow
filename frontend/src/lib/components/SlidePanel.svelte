<script lang="ts">
  import { onMount } from 'svelte';
  import type { Snippet } from 'svelte';
  import { dialogFocus } from '$lib/utils/dialogFocus';
  import { motionDuration } from '$lib/utils/motion';
  import { t } from '$lib/i18n/ns/shared';

  interface Props {
    onClose: () => void;
    width?: string;
    resizable?: boolean;
    storageKey?: string;
    dataTour?: string;
    ariaLabel?: string;
    labelledBy?: string;
    closePlacement?: 'flow' | 'overlay';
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
    children,
  }: Props = $props();

  const MIN_PX = 360;

  let widthPx = $state<number | null>(null);
  let panelEl = $state<HTMLElement | null>(null);
  let isDesktop = $state<boolean>(true);
  let viewportWidth = $state(typeof window === 'undefined' ? 0 : window.innerWidth);
  function sidebarWidthPixels(): number {
    const root = getComputedStyle(document.documentElement);
    const value = root.getPropertyValue('--app-sidebar-offset').trim();
    if (value.endsWith('rem')) return parseFloat(value) * parseFloat(root.fontSize);
    const parsed = parseFloat(value);
    return Number.isFinite(parsed) ? parsed : 240;
  }

  function maxPanelWidth(): number {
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

<!-- Mobile covers the viewport; tablet/desktop preserve shared header/sidebar offsets. -->
<div
  use:dialogFocus={{ enabled: !isDesktop, onEscape: onClose, initialFocus: '[data-slide-panel-close]' }}
  class="app-panel-frame fixed z-[var(--z-modal)] flex justify-end md:z-[var(--z-panel)]"
  role="dialog"
  aria-modal={isDesktop ? undefined : 'true'}
  aria-label={labelledBy ? undefined : ariaLabel}
  aria-labelledby={labelledBy}
  onkeydown={(event) => {
    if (isDesktop && event.key === 'Escape' && !event.defaultPrevented) onClose();
  }}
  tabindex="-1"
>
  <button
    type="button"
    class="motion-fade absolute inset-0 cursor-default bg-surface-scrim-soft"
    onclick={onClose}
    aria-label={t('slidePanel.closeOverlay')}
    tabindex={isDesktop ? -1 : 0}
  ></button>
  <div
    bind:this={panelEl}
    data-tour={dataTour}
    class="motion-enter @container/panel relative h-full min-w-0 overflow-y-auto border-l border-line bg-surface-raised shadow-[var(--shadow-restraint)] [--motion-enter-offset:0rem] [--motion-enter-x:1.5rem] {width}"
    style={isDesktop && widthPx !== null ? `width: ${widthPx}px; max-width: 100%` : ''}
  >
    <button
      type="button"
      data-slide-panel-close
      class={closePlacement === 'overlay'
        ? 'absolute right-3 top-3 z-20 flex size-11 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-surface-selected hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)]'
        : 'sticky right-3 top-3 z-20 ml-auto mr-3 mt-3 flex size-9 items-center justify-center rounded-md border border-line bg-surface-raised text-ink-2 transition-colors hover:bg-surface-sunken hover:text-ink-0 focus-visible:outline-none focus-visible:shadow-[var(--focus-ring)]'}
      onclick={onClose}
      aria-label={t('slidePanel.closeButton')}
    >×</button>
    {#if resizable && isDesktop}
      <!-- 폭 조정 핸들: 태블릿/데스크톱에서만 노출, 더블클릭으로 기본값 리셋 -->
      <div
        class="absolute inset-y-0 left-0 z-10 hidden w-1 cursor-col-resize hover:bg-[var(--color-line-2)] md:block"
        aria-hidden="true"
        onmousedown={onHandleMouseDown}
        ondblclick={onHandleDblClick}
      ></div>
    {/if}
    {@render children()}
  </div>
</div>
