// Composants d'interface partagés : badges de statut, panneau de détail
// (drawer accessible au clavier), notifications, dialogues de confirmation,
// états vides / erreur.

import { esc } from './utils.js';

export const STATUT_LABELS = {
  confirmee: 'Confirmée',
  attente: 'En attente',
  annulee: 'Annulée',
  no_show: 'No-show',
  terminee: 'Terminée',
};

export const STATUT_ORDER = ['confirmee', 'attente', 'annulee', 'no_show', 'terminee'];

export const SOURCE_LABELS = {
  en_ligne: 'En ligne',
  telephone: 'Téléphone',
  sur_place: 'Sur place',
};

export function statutBadge(statut) {
  const label = STATUT_LABELS[statut] || statut;
  return `<span class="badge badge-${esc(statut)}">${esc(label)}</span>`;
}

export function sourceBadge(source) {
  return `<span class="chip">${esc(SOURCE_LABELS[source] || source)}</span>`;
}

export function changedDate(isoTS) {
  if (!isoTS) return '';
  const d = new Date(isoTS);
  return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

let toastTimer = null;
export function showToast(message, kind = 'info') {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = message;
  el.className = `toast toast-${kind} show`;
  el.setAttribute('aria-live', kind === 'error' ? 'assertive' : 'polite');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.remove('show');
  }, 3600);
}

export function emptyState({ title, text = '', action = '', icon = '·' }) {
  return `<div class="empty">
    <span class="empty-icon" aria-hidden="true">${esc(icon)}</span>
    <h3>${esc(title)}</h3>
    ${text ? `<p>${esc(text)}</p>` : ''}
    ${action || ''}
  </div>`;
}

export function errorState(message, retryLabel = 'Réessayer') {
  return `<div class="empty empty-error" role="alert">
    <span class="empty-icon" aria-hidden="true">!</span>
    <h3>Impossible de charger les données</h3>
    <p>${esc(message)}</p>
    <button type="button" class="btn" data-retry>${esc(retryLabel)}</button>
  </div>`;
}

// ── Panneau de détail ───────────────────────────────────────────────────────

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

let drawerState = { trigger: null, onClose: null, closeEl: null };

function drawerElements() {
  const root = document.getElementById('drawer-root');
  const panel = root ? root.querySelector('.drawer') : null;
  return { root, panel };
}

function onDrawerKey(event) {
  const { panel } = drawerElements();
  if (!panel) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    closeDrawer();
    return;
  }
  if (event.key !== 'Tab') return;
  const items = Array.from(panel.querySelectorAll(FOCUSABLE)).filter(
    (el) => el.offsetParent !== null || el === document.activeElement,
  );
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  // Filet de sécurité : si le focus a quitté le panneau, on le ramène.
  if (!panel.contains(document.activeElement)) {
    event.preventDefault();
    first.focus();
    return;
  }
  if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

export function openDrawer({ title, subtitle = '', body, footer = '', trigger = null, onClose = null }) {
  closeDrawer({ restore: false, silent: true });
  const root = document.getElementById('drawer-root');
  if (!root) return;
  root.innerHTML = `<div class="drawer-backdrop" data-backdrop>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" tabindex="-1">
        <header class="drawer-head">
          <div>
            <h2 id="drawer-title">${esc(title)}</h2>
            ${subtitle ? `<p class="drawer-sub">${subtitle}</p>` : ''}
          </div>
          <button type="button" class="icon-btn drawer-close" data-close aria-label="Fermer le panneau (Échap)">✕</button>
        </header>
        <div class="drawer-body">${body}</div>
        ${footer ? `<footer class="drawer-foot">${footer}</footer>` : ''}
      </aside>
    </div>`;

  drawerState = {
    trigger: trigger || drawerState.trigger,
    onClose,
    closeEl: root.querySelector('.drawer-close'),
  };
  document.addEventListener('keydown', onDrawerKey, true);
  document.body.classList.add('drawer-open');

  root.querySelector('[data-close]')?.addEventListener('click', () => closeDrawer());
  root.querySelector('[data-backdrop]')?.addEventListener('mousedown', (event) => {
    if (event.target === event.currentTarget) closeDrawer();
  });

  const panel = root.querySelector('.drawer');
  // Focus synchrone (puis un second passage) : ne dépend pas de rAF, qui peut
  // être différé dans un onglet en arrière-plan.
  const focusPanel = () => {
    const target = panel.querySelector('[data-autofocus]') || panel;
    target.focus();
    if (!panel.contains(document.activeElement)) panel.focus();
  };
  focusPanel();
  setTimeout(focusPanel, 0);
}

/** Remplace le contenu du panneau sans perdre le focus du clavier. */
export function updateDrawer({ title, subtitle = '', body, footer = '' }) {
  const { root, panel } = drawerElements();
  if (!root || !panel) return;
  const head = panel.querySelector('.drawer-head');
  if (head && title) {
    head.innerHTML = `<div>
        <h2 id="drawer-title">${esc(title)}</h2>
        ${subtitle ? `<p class="drawer-sub">${subtitle}</p>` : ''}
      </div>
      <button type="button" class="icon-btn drawer-close" data-close aria-label="Fermer le panneau (Échap)">✕</button>`;
    head.querySelector('[data-close]').addEventListener('click', () => closeDrawer());
  }
  panel.querySelector('.drawer-body').innerHTML = body;
  const foot = panel.querySelector('.drawer-foot');
  if (foot && footer) foot.innerHTML = footer;
}

export function closeDrawer({ restore = true, silent = false } = {}) {
  const root = document.getElementById('drawer-root');
  if (!root || !root.firstChild) return;
  root.replaceChildren();
  document.removeEventListener('keydown', onDrawerKey, true);
  document.body.classList.remove('drawer-open');
  const { trigger, onClose } = drawerState;
  drawerState = { trigger: null, onClose: null, closeEl: null };
  if (restore && trigger && document.contains(trigger) && trigger.isConnected) trigger.focus();
  if (onClose && !silent) onClose();
}

export function drawerIsOpen() {
  const { panel } = drawerElements();
  return Boolean(panel);
}

// ── Dialogue de confirmation ────────────────────────────────────────────────

export function confirmDialog({ title, message, confirmLabel = 'Confirmer', cancelLabel = 'Annuler', danger = false, prompt = null }) {
  return new Promise((resolve) => {
    const root = document.getElementById('drawer-root');
    const restore = document.activeElement;
    const fieldId = 'confirm-prompt';
    root.innerHTML = `<div class="drawer-backdrop modal-backdrop" data-backdrop>
      <div class="modal" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-desc">
        <h2 id="confirm-title">${esc(title)}</h2>
        <p id="confirm-desc">${esc(message)}</p>
        ${prompt ? `<label class="field-label" for="${fieldId}">${esc(prompt.label)}</label>
          <input id="${fieldId}" type="text" class="input" value="${esc(prompt.value || '')}" placeholder="${esc(prompt.placeholder || '')}" maxlength="120">` : ''}
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" data-cancel>${esc(cancelLabel)}</button>
          <button type="button" class="btn ${danger ? 'btn-danger' : 'btn-primary'}" data-ok>${esc(confirmLabel)}</button>
        </div>
      </div>
    </div>`;

    const modal = root.querySelector('.modal');
    const input = root.querySelector(`#${fieldId}`);
    const finish = (value) => {
      document.removeEventListener('keydown', onKey, true);
      root.replaceChildren();
      if (restore && restore.isConnected) restore.focus();
      resolve(value);
    };
    const onKey = (event) => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        finish(null);
      }
      if (event.key === 'Enter' && document.activeElement !== input) {
        event.preventDefault();
        finish(prompt ? (input.value.trim() || prompt.value || 'Sans motif') : true);
      }
    };
    root.querySelector('[data-cancel]').addEventListener('click', () => finish(null));
    root.querySelector('[data-ok]').addEventListener('click', () => {
      finish(prompt ? (input.value.trim() || prompt.value || 'Sans motif') : true);
    });
    root.querySelector('[data-backdrop]').addEventListener('mousedown', (event) => {
      if (event.target === event.currentTarget) finish(null);
    });
    document.addEventListener('keydown', onKey, true);
    (input || modal.querySelector('[data-ok]')).focus();
  });
}

export function setButtonsBusy(container, busy) {
  if (!container) return;
  container.querySelectorAll('button').forEach((btn) => {
    btn.disabled = busy;
  });
}
