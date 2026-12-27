// Small accessibility actions shared by the pages (Phase 13).
import type { Action } from 'svelte/action';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Modal behaviour for a `role="dialog"` element: focus moves into it, Tab stays inside it,
 * Escape closes it, and focus returns to what had it before. Pass the close callback.
 */
export const dialog: Action<HTMLElement, (() => void) | undefined> = (node, close) => {
  const before = document.activeElement as HTMLElement | null;
  if (!node.hasAttribute('tabindex')) node.tabIndex = -1;
  (node.querySelector<HTMLElement>('[autofocus], input, textarea, select') ?? node.querySelector<HTMLElement>(FOCUSABLE) ?? node).focus();

  function onKey(e: KeyboardEvent) {
    if (e.key === 'Escape' && close) {
      e.stopPropagation();
      close();
      return;
    }
    if (e.key !== 'Tab') return;
    const items = [...node.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
    if (!items.length) { e.preventDefault(); node.focus(); return; }
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === node)) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault(); first.focus();
    }
  }
  node.addEventListener('keydown', onKey);
  return {
    update(next) { close = next; },
    destroy() {
      node.removeEventListener('keydown', onKey);
      before?.focus?.();
    }
  };
};

/**
 * Delegated click handler on a container whose children come from `{@html}` (copy buttons,
 * citation links). The children are real buttons and links, so the keyboard already works;
 * attaching with an action keeps a non-interactive container from looking clickable.
 */
export const clicks: Action<HTMLElement, (e: MouseEvent) => void> = (node, handler) => {
  const on = (e: MouseEvent) => handler(e);
  node.addEventListener('click', on);
  return { destroy() { node.removeEventListener('click', on); } };
};
