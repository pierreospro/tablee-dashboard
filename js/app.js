// Routeur et amorçage de Tablée.
//
// Routes par hash (#/apercu, #/reservations?filtre=futures…) : l'application
// fonctionne aussi bien à la racine d'un domaine que dans un sous-dossier
// GitHub Pages, sans réécriture serveur.

import * as store from './store.js';
import * as metrics from './metrics.js';
import { closeDrawer, errorState, showToast } from './ui.js';
import * as apercu from './views/apercu.js';
import * as reservations from './views/reservations.js';
import * as service from './views/service.js';
import * as planSalle from './views/plan-salle.js';
import * as clients from './views/clients.js';
import * as statistiques from './views/statistiques.js';
import * as parametres from './views/parametres.js';

const VIEWS = {
  apercu, reservations, service, 'plan-de-salle': planSalle, clients, statistiques, parametres,
};
const DEFAULT_VIEW = 'apercu';
let token = 0;

function parseHash() {
  const raw = String(location.hash || '').replace(/^#/, '');
  if (!raw.startsWith('/')) return null;
  const [path, qs] = raw.slice(1).split('?');
  const name = path.replace(/\/+$/, '') || DEFAULT_VIEW;
  return { name, params: Object.fromEntries(new URLSearchParams(qs || '')) };
}

function setChrome(name) {
  document.querySelectorAll('[data-nav]').forEach((link) => {
    if (link.dataset.nav === name) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  const mod = VIEWS[name];
  document.getElementById('page-title').textContent = mod.meta.title;
  document.getElementById('page-sub').textContent = typeof mod.meta.sub === 'function'
    ? mod.meta.sub()
    : (mod.meta.sub || '');
  document.title = store.isApiMode()
    ? `${mod.meta.title} · Tablée`
    : `${mod.meta.title} · Tablée (démonstration)`;
}

/**
 * Rend le mode indiscutable à l'écran : pastille « Connecté à la base »,
 * compte connecté et bouton de déconnexion en mode API ; pastille de
 * démonstration inchangée en mode statique.
 */
async function applyModeChrome() {
  const pill = document.querySelector('[data-testid="demo-pill"]');
  const foot = document.querySelector('.side-foot');
  if (!store.isApiMode()) {
    if (pill) pill.textContent = 'Démo · données fictives';
    document.body.dataset.mode = 'local';
    return;
  }
  document.body.dataset.mode = 'api';
  if (pill) {
    pill.textContent = 'Connecté à la base';
    pill.classList.add('demo-pill-live');
  }
  if (!foot) return;
  const staff = await store.staffInfo();
  const line = document.createElement('p');
  line.className = 'side-user';
  line.textContent = staff ? staff.email : 'Session active';
  const out = document.createElement('button');
  out.type = 'button';
  out.className = 'side-logout';
  out.textContent = 'Déconnexion';
  out.addEventListener('click', () => {
    out.disabled = true;
    store.logout();
  });
  foot.append(line, out);
}

async function refreshSidebar() {
  const restaurant = await store.getRestaurant();
  if (!restaurant) return;
  const el = document.getElementById('side-resto');
  if (el) el.textContent = `${restaurant.nom} · ${restaurant.ville}`;
}

export async function renderRoute() {
  const route = parseHash() || { name: DEFAULT_VIEW, params: {} };
  const name = VIEWS[route.name] ? route.name : DEFAULT_VIEW;
  const mod = VIEWS[name];
  const mine = ++token;

  closeDrawer({ restore: false });
  setChrome(name);

  const container = document.getElementById('view');
  container.setAttribute('aria-busy', 'true');
  container.replaceChildren();
  const root = document.createElement('div');
  root.className = 'view-root';
  container.appendChild(root);

  const ctx = {
    el: root,
    params: route.params,
    navigate: (hash) => {
      if (location.hash === hash) renderRoute();
      else location.hash = hash;
    },
    refresh: async () => {
      if (mine === token) await renderRoute();
    },
  };

  try {
    await mod.render(ctx);
  } catch (err) {
    console.error('Tablée — rendu impossible', err);
    if (mine !== token) return;
    root.innerHTML = errorState(err.message || 'Erreur inconnue');
    root.querySelector('[data-retry]')?.addEventListener('click', () => renderRoute());
  } finally {
    if (mine === token) container.setAttribute('aria-busy', 'false');
  }
}

async function boot() {
  document.querySelector('[data-skip]')?.addEventListener('click', (event) => {
    event.preventDefault();
    document.getElementById('main').focus();
  });
  window.addEventListener('hashchange', () => {
    renderRoute();
  });
  document.addEventListener('tablee:restaurant-change', () => {
    refreshSidebar();
  });

  try {
    const info = await store.init();
    await applyModeChrome();
    await refreshSidebar();
    if (!location.hash.startsWith('#/')) history.replaceState(null, '', `#/${DEFAULT_VIEW}`);
    await renderRoute();
    if (info.regenerated) showToast('Démo actualisée à la date du jour');
    if (!store.isPersistent()) {
      showToast('Stockage local refusé par le navigateur : les modifications ne survivront pas au rechargement.', 'error');
    }
  } catch (err) {
    console.error('Tablée — démarrage impossible', err);
    const container = document.getElementById('view');
    container.setAttribute('aria-busy', 'false');
    container.innerHTML = errorState(
      store.isApiMode()
        ? (err.message || 'La base du serveur n’a pas répondu.')
        : (err.message || 'Le fichier data/seed.json n’a pas pu être chargé. Ouvrez l’application via un serveur HTTP (python3 -m http.server).'),
    );
    container.querySelector('[data-retry]')?.addEventListener('click', () => location.reload());
  }
}

// Point d'entrée exposé pour les vérifications automatisées (et pour un
// branchement futur sur une API : c'est store.js qu'il faudra remplacer).
window.__tablee = {
  version: '0.1.0',
  store,
  metrics,
  renderRoute,
  refreshSidebar,
};

boot();
