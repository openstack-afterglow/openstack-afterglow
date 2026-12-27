// Page layout behaviour of the GitHub Pages site (DESIGN.md "Docs pages").
// The console's /docs has the same rules in frontend/src/lib/docs/layoutBehaviour.ts.
(() => {
  const ISSUES = 'https://github.com/openstack-afterglow/openstack-afterglow/issues';
  const SCROLL_KEY = 'afterglow-docs-list-scroll';

  // The theme centres the current nav link with scrollIntoView, which also moves the page now that the
  // list sits in the flow. Remember the position before its DOMContentLoaded handler runs.
  const initialY = window.scrollY;

  const start = () => {
    const anchor = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (anchor) anchor.scrollIntoView({ behavior: 'instant' });
    else window.scrollTo({ top: initialY, behavior: 'instant' });

    const english = document.documentElement.lang === 'en';
    const text = english
      ? { help: 'Still need help?', body: 'Search the GitHub issues for a similar problem, or open a new one. The tracker is public, so leave out secrets, keys and personal information.', issues: 'Open the GitHub issue tracker', previous: 'Previous', next: 'Next', pager: 'Previous and next pages', close: 'Close', menu: 'Documentation menu', toc: 'In this article' }
      : { help: '도움이 더 필요하신가요?', body: 'GitHub 이슈에서 비슷한 문제를 찾아보고, 없으면 새 이슈를 등록하세요. 공개된 곳이므로 비밀번호·키·개인정보는 적지 마세요.', issues: 'GitHub 이슈 트래커 열기', previous: '이전', next: '다음', pager: '이전·다음 문서', close: '닫기', menu: '문서 메뉴', toc: '이 문서에서' };
    const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const el = (tag, props = {}, ...children) => {
      const node = document.createElement(tag);
      Object.entries(props).forEach(([name, value]) => node.setAttribute(name, value));
      node.append(...children);
      return node;
    };

    const slot = document.querySelector('.ag-header-slot');
    const header = document.querySelector('.ag-header');
    const list = document.querySelector('.ag-list');
    const main = document.querySelector('#main-content main');
    if (!slot || !header || !list || !main) return;
    const opening = main.querySelector('h1');

    // Outline
    const headings = [...main.querySelectorAll('h2[id], h3[id]')];
    const outline = document.querySelector('.ag-outline');
    const outlineList = () => el('ul', {}, ...headings.map((heading) =>
      el('li', { class: `ag-level-${heading.tagName.toLowerCase()}` }, el('a', { href: `#${heading.id}` }, heading.textContent.trim()))));
    if (headings.length > 1) {
      outline.append(el('p', {}, text.toc), el('nav', { 'aria-label': text.toc }, outlineList()));
      outline.hidden = false;
      document.body.classList.add('ag-has-outline');
    }

    // End of the article: help, then previous and next in page-list order (same language only).
    const links = [...document.querySelectorAll('#site-nav a.nav-list-link')];
    const current = links.find((link) => link.classList.contains('active'));
    const isEnglish = (link) => !link.hasAttribute('href') ? english : /\/en(\/|$)/.test(link.pathname);
    // The language's home comes first, so the first article links back to it (the theme sorts by title).
    const root = header.querySelector('.site-title').pathname;
    // The theme drops the href of the current page's link, so that one is compared by the address.
    const path = (link) => (link.hasAttribute('href') ? link.pathname : location.pathname).replace(/index\.html$/, '');
    const isHome = (link) => path(link) === (english ? `${root}en/` : root);
    const pages = links.filter((link) => isEnglish(link) === english).sort((a, b) => isHome(b) - isHome(a));
    const index = pages.indexOf(current);
    const pagerLink = (link, rel) => el('a', { class: `ag-pager-link ag-pager-${rel}`, href: link.getAttribute('href'), rel },
      el('span', {}, rel === 'prev' ? `← ${text.previous}` : `${text.next} →`), el('strong', {}, link.textContent.trim()));
    const pager = el('nav', { class: 'ag-pager', 'aria-label': text.pager });
    if (index > 0) pager.append(pagerLink(pages[index - 1], 'prev'));
    if (index >= 0 && pages[index + 1]) pager.append(pagerLink(pages[index + 1], 'next'));
    document.getElementById('main-content').append(el('div', { class: 'ag-end' },
      el('aside', { class: 'ag-help' },
        el('p', { class: 'ag-help-title' }, text.help),
        el('p', {}, text.body),
        el('a', { href: ISSUES }, `${text.issues} ↗`)),
      pager));

    // Page list: keep its position, show where there is more.
    const mark = () => {
      list.toggleAttribute('data-more-above', list.scrollTop > 1);
      list.toggleAttribute('data-more-below', list.scrollTop + list.clientHeight < list.scrollHeight - 1);
    };
    try { list.scrollTop = Number(sessionStorage.getItem(SCROLL_KEY)) || 0; } catch { /* storage blocked */ }
    if (current) {
      current.setAttribute('aria-current', 'page');
      const box = list.getBoundingClientRect();
      const item = current.getBoundingClientRect();
      if (item.top < box.top + 40 || item.bottom > box.bottom - 56) list.scrollTop += item.top - box.top - (box.height - item.height) / 2;
    }
    mark();
    list.addEventListener('scroll', () => {
      mark();
      try { sessionStorage.setItem(SCROLL_KEY, String(list.scrollTop)); } catch { /* storage blocked */ }
    }, { passive: true });
    new ResizeObserver(mark).observe(list);
    new ResizeObserver(mark).observe(list.firstElementChild);
    [['.ag-more-up', -1], ['.ag-more-down', 1]].forEach(([selector, direction]) => {
      document.querySelector(selector).addEventListener('click', () =>
        list.scrollBy({ top: direction * list.clientHeight * 0.6, behavior: reduced() ? 'auto' : 'smooth' }));
    });
    document.addEventListener('keydown', (event) => {
      const search = document.getElementById('search-input');
      if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey || !search) return;
      if (event.target.closest?.('input, textarea, select, [contenteditable="true"], dialog')) return;
      event.preventDefault();
      search.focus();
    });

    // Phone and tablet bar with its two sheets.
    const sheet = (title, body) => {
      const close = el('button', { type: 'button', 'data-sheet-close': '', 'aria-label': text.close }, '✕');
      const dialog = el('dialog', { class: 'ag-sheet', 'aria-label': title },
        el('div', { class: 'ag-sheet-heading' }, el('p', {}, title), close),
        el('div', { class: 'ag-sheet-body' }, body));
      dialog.addEventListener('click', (event) => {
        if (event.target === dialog || event.target.closest('a, [data-sheet-close]')) dialog.close();
      });
      document.body.append(dialog);
      return dialog;
    };
    const open = (dialog) => {
      dialog.showModal();
      dialog.querySelector('[aria-current], .nav-list-link.active')?.scrollIntoView({ block: 'center' });
    };
    const bar = el('div', { class: 'ag-bar' });
    const barButton = (dialog, label) => {
      const button = el('button', { type: 'button', 'aria-haspopup': 'dialog' }, label);
      button.addEventListener('click', () => open(dialog));
      bar.append(button);
    };
    const pageSheet = sheet(text.menu, document.querySelector('#site-nav > .nav-list')?.cloneNode(true) ?? el('ul'));
    barButton(pageSheet, el('span', {}, `☰ ${text.menu}`));
    const currentName = el('span', {}, text.toc);
    let outlineSheet;
    if (headings.length > 1) {
      outlineSheet = sheet(text.toc, outlineList());
      barButton(outlineSheet, currentName);
    }
    document.body.append(bar);
    window.matchMedia('(min-width: 66.5rem)').addEventListener('change', () => { pageSheet.close(); outlineSheet?.close(); });

    // Header and current section, at most once per frame.
    let state = 'top';
    const apply = (next) => { state = next; header.dataset.state = next; };
    const openingLeft = () => window.scrollY > 0 && (opening ?? slot).getBoundingClientRect().bottom <= 0;
    const update = () => {
      if (openingLeft()) {
        if (state === 'top') apply(reduced() ? 'floating' : 'entering');
        else if (state === 'leaving') apply('floating');
      } else if (state !== 'top') {
        // The theme jumps to the top while searching, where the header has no animation to end.
        apply(reduced() || document.documentElement.classList.contains('search-active') ? 'top' : 'leaving');
      }

      let reading;
      headings.forEach((heading) => { if (heading.getBoundingClientRect().top <= window.innerHeight * 0.2) reading = heading; });
      document.querySelectorAll('.ag-outline a, .ag-sheet-body a[href^="#"]').forEach((link) => {
        if (reading && link.getAttribute('href') === `#${reading.id}`) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
      currentName.textContent = reading ? reading.textContent.trim() : text.toc;
    };
    let frame = 0;
    const schedule = () => { frame ||= requestAnimationFrame(() => { frame = 0; update(); }); };
    header.addEventListener('animationend', (event) => {
      if (event.target !== header) return;
      if (state === 'entering') apply('floating');
      else if (state === 'leaving') apply(openingLeft() ? 'floating' : 'top');
    });
    // The slot keeps the header's height while the header is out of the flow.
    new ResizeObserver(() => { if (state === 'top') slot.style.minHeight = `${header.offsetHeight}px`; }).observe(header);
    apply('top');
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    new ResizeObserver(schedule).observe(document.body);
    update();
  };

  // Deferred scripts run before DOMContentLoaded, where the theme (registered first) marks the current page.
  if (document.readyState === 'complete') start();
  else document.addEventListener('DOMContentLoaded', start, { once: true });
})();
