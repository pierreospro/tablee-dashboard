// Couche de données unique de l'application.
//
// Deux implémentations derrière la même interface asynchrone :
//   • mode « api »    : le dashboard connecté lit la base SQLite du serveur
//     (/api/admin/etat), toute écriture passe par l'API et le cookie de session ;
//   • mode « local »  : la démonstration statique publiée sur GitHub Pages, qui
//     génère son jeu de données et le garde dans localStorage.
//
// Le choix se fait une seule fois au démarrage : `data-api="live"` sur <body>
// ou une réponse valide de /api/restaurant. Aucune vue n'est dupliquée pour
// l'un ou l'autre mode.

import { isoLocal, setTodayOverride } from './utils.js';
import { buildDemo } from './seed.js';

const STORAGE_KEY = 'tablee.demo.v2';
// Plan de salle : document local séparé du jeu de démonstration. Le serveur
// n'expose pas de tables par salle, et la démo se régénère chaque jour : le plan
// garde donc son propre document pour survivre aux deux cas.
const PLAN_KEY = 'tablee.plan.v1';
// Ancienne clé (v1) : le jeu de démo a changé de contenu, on ne veut pas servir
// des données incohérentes à un navigateur qui aurait déjà chargé la v1.
const LEGACY_KEYS = ['tablee.demo.v1'];
const COLLECTIONS = ['restaurant', 'tables', 'clients', 'reservations'];
const API_BASE = '/api';

let db = null;
let initPromise = null;
let template = null;
let persistent = true;
let mode = 'local';
let staff = null;
let lastInitInfo = { fresh: false, regenerated: false, error: null };
const listeners = new Set();

function readStorage() {
  try {
    // Purge des clés d'anciennes versions du jeu de démo (contenu incompatible).
    LEGACY_KEYS.forEach((key) => window.localStorage.removeItem(key));
    return window.localStorage.getItem(STORAGE_KEY);
  } catch (err) {
    persistent = false;
    return null;
  }
}

function writeStorageKey(key, value) {
  try {
    window.localStorage.setItem(key, value);
    return true;
  } catch (err) {
    persistent = false;
    console.warn('Tablée : persistance localStorage indisponible, données en mémoire.', err);
    return false;
  }
}

function writeStorage(value) {
  return writeStorageKey(STORAGE_KEY, value);
}

function isValid(data) {
  return Boolean(
    data
    && data.meta
    && data.restaurant
    && Array.isArray(data.tables)
    && Array.isArray(data.clients)
    && Array.isArray(data.reservations),
  );
}

function persist() {
  return writeStorage(JSON.stringify(db));
}

function clone(value) {
  return structuredClone(value);
}

function notify() {
  listeners.forEach((fn) => {
    try {
      fn();
    } catch (err) {
      console.error('Tablée : abonné en erreur', err);
    }
  });
}

// ── Mode connecté ──────────────────────────────────────────────────────────

async function detectApi() {
  if (document.body && document.body.dataset.api === 'live') return true;
  try {
    const res = await fetch(`${API_BASE}/restaurant`, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      credentials: 'same-origin',
    });
    if (!res.ok) return false;
    if (!(res.headers.get('content-type') || '').includes('application/json')) return false;
    const data = await res.json();
    return Boolean(data && data.nom);
  } catch (err) {
    return false;
  }
}

function redirectToLogin() {
  const suite = encodeURIComponent(`${location.pathname}${location.hash || ''}`);
  location.replace(`/admin/connexion?suite=${suite}`);
}

async function apiSend(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    ...options,
  });
  if (res.status === 401) {
    redirectToLogin();
    throw new Error('Session expirée : reconnectez-vous.');
  }
  let body = null;
  if (res.status !== 204) {
    try {
      body = await res.json();
    } catch (err) {
      body = null;
    }
  }
  if (!res.ok) throw new Error((body && body.erreur) || `Erreur ${res.status}`);
  return body;
}

/** Recharge la photo complète de la base (le dashboard calcule ses indicateurs en client). */
async function refreshApi() {
  const state = await apiSend('/admin/etat');
  db = {
    meta: state.meta || { anchorDate: isoLocal(new Date()) },
    restaurant: state.restaurant || [],
    tables: state.tables || [],
    clients: state.clients || [],
    reservations: state.reservations || [],
  };
  // La « journée » du dashboard est celle du restaurant, pas celle du poste.
  setTodayOverride(db.meta.anchorDate);
  persistent = true;
  notify();
  return db;
}

async function loadStaff() {
  if (mode !== 'api') return null;
  if (staff) return staff;
  try {
    staff = await apiSend('/auth/moi');
  } catch (err) {
    staff = null;
  }
  return staff;
}

export function isApiMode() {
  return mode === 'api';
}

export function staffInfo() {
  return staff;
}

export async function logout() {
  if (mode !== 'api') return false;
  try {
    await apiSend('/auth/logout', { method: 'POST' });
  } catch (err) {
    console.warn('Tablée : déconnexion côté serveur impossible', err);
  }
  location.replace('/admin/connexion');
  return true;
}

// ── Mode statique (inchangé) ───────────────────────────────────────────────

async function loadTemplate() {
  const res = await fetch('./data/seed.json', { cache: 'no-store' });
  if (!res.ok) throw new Error(`Chargement de data/seed.json impossible (HTTP ${res.status})`);
  template = await res.json();
  return template;
}

/**
 * Initialise la base locale. Régénère la démo si elle date d'un autre jour
 * (sans quoi « Aujourd'hui » afficherait des dates périmées).
 */
export async function init() {
  if (initPromise) return initPromise;
  initPromise = (async () => {
    if (await detectApi()) {
      mode = 'api';
      await refreshApi();
      lastInitInfo = { fresh: false, regenerated: false, error: null };
      await loadStaff();
      return lastInitInfo;
    }
    await loadTemplate();
    const raw = readStorage();
    let parsed = null;
    if (raw) {
      try {
        parsed = JSON.parse(raw);
      } catch (err) {
        console.warn('Tablée : données locales illisibles, régénération.', err);
      }
    }
    const today = isoLocal(new Date());
    if (!isValid(parsed)) {
      db = buildDemo(template, new Date());
      const wrote = persist();
      lastInitInfo = { fresh: true, regenerated: Boolean(parsed), error: wrote ? null : 'localStorage indisponible' };
      return lastInitInfo;
    }
    if (parsed.meta.anchorDate !== today) {
      db = buildDemo(template, new Date(), parsed.restaurant);
      persist();
      lastInitInfo = { fresh: false, regenerated: true, error: null };
      return lastInitInfo;
    }
    db = parsed;
    lastInitInfo = { fresh: false, regenerated: false, error: null };
    return lastInitInfo;
  })();
  return initPromise;
}

export function initInfo() {
  return lastInitInfo;
}

export function isPersistent() {
  return persistent;
}

/** Liste une collection ('restaurant' | 'tables' | 'clients' | 'reservations'). */
export async function list(collection) {
  await init();
  if (!COLLECTIONS.includes(collection)) throw new Error(`Collection inconnue : ${collection}`);
  return clone(db[collection]);
}

/** Lit un document par id. */
export async function read(collection, id) {
  await init();
  if (!COLLECTIONS.includes(collection)) throw new Error(`Collection inconnue : ${collection}`);
  const found = db[collection].find((item) => item.id === id);
  return found ? clone(found) : null;
}

/** Crée ou met à jour un document (upsert par id). Retourne le document écrit. */
export async function write(collection, item) {
  await init();
  if (!COLLECTIONS.includes(collection)) throw new Error(`Collection inconnue : ${collection}`);
  if (!item || !item.id) throw new Error('write : un id est requis');

  if (mode === 'api') {
    if (collection === 'clients') {
      const updated = await apiSend(`/admin/clients/${encodeURIComponent(item.id)}`, {
        method: 'PATCH',
        body: JSON.stringify({
          telephone: item.telephone,
          email: item.email,
          preferences: item.preferences,
          allergies: item.allergies,
        }),
      });
      await refreshApi();
      return updated;
    }
    if (collection === 'restaurant') {
      const updated = await apiSend('/admin/parametres', { method: 'PATCH', body: JSON.stringify(item) });
      await refreshApi();
      return updated;
    }
    // Les réservations passent par une action métier (confirmer, annuler…),
    // jamais par une écriture libre : voir actions.js / apiAction().
    throw new Error(`Écriture directe « ${collection} » indisponible en mode connecté.`);
  }

  const index = db[collection].findIndex((row) => row.id === item.id);
  const record = clone(item);
  if (index === -1) db[collection].push(record);
  else db[collection][index] = record;
  persist();
  notify();
  return clone(record);
}

/** Supprime un document. */
export async function remove(collection, id) {
  await init();
  if (!COLLECTIONS.includes(collection)) throw new Error(`Collection inconnue : ${collection}`);
  if (mode === 'api') throw new Error('Suppression indisponible en mode connecté.');
  const before = db[collection].length;
  db[collection] = db[collection].filter((row) => row.id !== id);
  const changed = db[collection].length !== before;
  if (changed) {
    persist();
    notify();
  }
  return changed;
}

/** Applique une transition de statut côté serveur (mode connecté). */
export async function apiAction(id, action, { motif = '' } = {}) {
  if (mode !== 'api') throw new Error('apiAction réservé au mode connecté.');
  const updated = await apiSend(`/admin/reservations/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify({ action, ...(motif ? { motif } : {}) }),
  });
  await refreshApi();
  return updated;
}

/** Réglages de l'établissement (document unique). */
export async function getRestaurant() {
  if (mode === 'api') {
    await init();
    return db.restaurant[0] || null;
  }
  const rows = await list('restaurant');
  return rows[0] || null;
}

/** Applique un correctif aux réglages de l'établissement. */
export async function saveRestaurant(patch) {
  if (mode === 'api') {
    const updated = await apiSend('/admin/parametres', { method: 'PATCH', body: JSON.stringify(patch) });
    await refreshApi();
    return updated;
  }
  const current = await getRestaurant();
  if (!current) throw new Error('Établissement introuvable');
  return write('restaurant', { ...current, ...patch });
}

/**
 * Réinitialise la démo à la date du jour, en conservant les réglages de
 * l'établissement saisis dans Paramètres. Sans effet en mode connecté : la base
 * réelle ne se remet pas à zéro depuis un bouton du dashboard.
 */
export async function resetDemo() {
  if (mode === 'api') {
    throw new Error('La base de démonstration ne se réinitialise pas depuis le dashboard connecté.');
  }
  await init();
  const currentRestaurant = db.restaurant[0] ? { ...db.restaurant[0] } : null;
  db = buildDemo(template, new Date(), currentRestaurant);
  persist();
  notify();
  return clone(db);
}

/** Photo complète des données (debug, exports, vérifications). */
export async function snapshot() {
  await init();
  return clone(db);
}

// ── Plan de salle (document local) ─────────────────────────────────────────

async function ensureTemplate() {
  if (!template) await loadTemplate();
  return template;
}

/**
 * Un plan valide : des salles, des places de plan et, pour chaque table, un
 * identifiant, une capacité autorisée (2, 4 ou 6) et une place existante.
 * Tout document hors de ce cadre est ignoré et remplacé par le plan livré,
 * plutôt que de casser l'écran.
 */
function isValidPlan(plan) {
  if (!plan || !Array.isArray(plan.salles) || !plan.salles.length) return false;
  return plan.salles.every((salle) => Boolean(
    salle
    && typeof salle.id === 'string'
    && Array.isArray(salle.slots) && salle.slots.length
    && Array.isArray(salle.tables) && salle.tables.length
    && salle.tables.every((table) => Boolean(
      table
      && typeof table.id === 'string'
      && [2, 4, 6].includes(table.places)
      && Number.isInteger(table.slot)
      && table.slot >= 0 && table.slot < salle.slots.length
    )),
  ));
}

/** Plan de salle enregistré, sinon le plan livré dans data/seed.json. */
export async function getPlan() {
  await init();
  let stored = null;
  try {
    const raw = window.localStorage.getItem(PLAN_KEY);
    if (raw) stored = JSON.parse(raw);
  } catch (err) {
    console.warn('Tablée : plan de salle illisible, retour au plan livré.', err);
  }
  if (isValidPlan(stored)) {
    const salleActive = stored.salles.some((s) => s.id === stored.salleActive)
      ? stored.salleActive
      : stored.salles[0].id;
    return { salles: clone(stored.salles), salleActive, updatedAt: stored.updatedAt || null };
  }
  const tpl = await ensureTemplate();
  const salles = Array.isArray(tpl.salles) ? clone(tpl.salles) : [];
  const salleActive = salles.some((s) => s.id === tpl.salleActive)
    ? tpl.salleActive
    : (salles.length ? salles[0].id : null);
  return { salles, salleActive, updatedAt: null };
}

/** Enregistre salles + salle active. Retourne le document réellement écrit. */
export async function savePlan({ salles, salleActive }) {
  await init();
  if (!Array.isArray(salles) || !salles.length) throw new Error('Aucune salle à enregistrer.');
  const candidate = { salles: clone(salles), salleActive, updatedAt: new Date().toISOString() };
  if (!isValidPlan(candidate)) throw new Error('Plan invalide : vérifiez les capacités (2, 4 ou 6 places).');
  candidate.salleActive = candidate.salles.some((s) => s.id === salleActive)
    ? salleActive
    : candidate.salles[0].id;
  const wrote = writeStorageKey(PLAN_KEY, JSON.stringify(candidate));
  if (!wrote) throw new Error('Enregistrement impossible : le stockage local du navigateur est bloqué ou plein.');
  return clone(candidate);
}

/** Efface le plan enregistré et renvoie le plan livré. */
export async function resetPlan() {
  await init();
  try {
    window.localStorage.removeItem(PLAN_KEY);
  } catch (err) {
    console.warn('Tablée : plan de salle non effacé.', err);
  }
  return getPlan();
}

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}