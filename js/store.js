// Couche de données unique de l'application.
//
// Toutes les vues passent par cette interface asynchrone (Promises) : brancher
// plus tard une API ou une base ne touchera que ce fichier. Aucune vue ne doit
// appeler localStorage directement.

import { isoLocal } from './utils.js';
import { buildDemo } from './seed.js';

const STORAGE_KEY = 'tablee.demo.v2';
// Ancienne clé (v1) : le jeu de démo a changé de contenu, on ne veut pas servir
// des données incohérentes à un navigateur qui aurait déjà chargé la v1.
const LEGACY_KEYS = ['tablee.demo.v1'];
const COLLECTIONS = ['restaurant', 'tables', 'clients', 'reservations'];

let db = null;
let initPromise = null;
let template = null;
let persistent = true;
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

function writeStorage(value) {
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
    return true;
  } catch (err) {
    persistent = false;
    console.warn('Tablée : persistance localStorage indisponible, données en mémoire.', err);
    return false;
  }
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
  const before = db[collection].length;
  db[collection] = db[collection].filter((row) => row.id !== id);
  const changed = db[collection].length !== before;
  if (changed) {
    persist();
    notify();
  }
  return changed;
}

/** Réglages de l'établissement (document unique). */
export async function getRestaurant() {
  const rows = await list('restaurant');
  return rows[0] || null;
}

/** Applique un correctif aux réglages de l'établissement. */
export async function saveRestaurant(patch) {
  const current = await getRestaurant();
  if (!current) throw new Error('Établissement introuvable');
  return write('restaurant', { ...current, ...patch });
}

/**
 * Réinitialise la démo à la date du jour, en conservant les réglages de
 * l'établissement saisis dans Paramètres.
 */
export async function resetDemo() {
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

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
