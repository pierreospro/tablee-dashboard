// Génération du jeu de démonstration.
//
// Le seed livré (data/seed.json) ne contient que la configuration de
// l'établissement, les tables et les listes de noms : les clients et les
// réservations sont construits ici **à partir de la date du jour**, pour que
// l'écran « Aujourd'hui » ne montre jamais un jeu de données périmé.
// La génération est déterministe pour une date donnée (PRNG semé par le jour),
// donc une réinitialisation produit exactement le même jeu le même jour.

import { isoLocal, isoAddDays, minutesOf, roundTo, weekdayIndex, normalize } from './utils.js';

const MIDI_END_MIN = 15 * 60; // frontière midi / soir

function mulberry32(seed) {
  let a = seed >>> 0;
  return function next() {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hashStr(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

const pick = (rng, arr) => arr[Math.floor(rng() * arr.length)];
const randInt = (rng, lo, hi) => lo + Math.floor(rng() * (hi - lo + 1));

/** Taille de table : les grosses tablées restent minoritaires, max 6 (plus grande table). */
function takeParty(rng, left) {
  const weights = [[1, 2], [2, 32], [3, 12], [4, 32], [5, 9], [6, 13]];
  const avail = weights.filter(([size]) => size <= left);
  if (!avail.length) return left;
  const total = avail.reduce((sum, [, w]) => sum + w, 0);
  let r = rng() * total;
  for (const [size, w] of avail) {
    r -= w;
    if (r <= 0) return size;
  }
  return avail[avail.length - 1][0];
}

/** Créneau tiré au centre du service (12:30 / 20:00 plutôt que 14:00 / 22:30). */
function weightedSlot(rng, slots) {
  const n = slots.length;
  const center = (n - 1) / 2;
  const spread = Math.max(1, n / 3.2);
  const weights = slots.map((_, i) => 1 + 4 * Math.exp(-(((i - center) / spread) ** 2)));
  const total = weights.reduce((a, b) => a + b, 0);
  let r = rng() * total;
  for (let i = 0; i < n; i += 1) {
    r -= weights[i];
    if (r <= 0) return slots[i];
  }
  return slots[n - 1];
}

function slug(str) {
  return normalize(str).replace(/[^a-z]+/g, '');
}

function buildClients(tpl, rng, anchorISO) {
  const clients = [];
  const used = new Set();
  const target = 138; // brief : 120–160 clients
  let guard = 0;
  while (clients.length < target && guard < target * 40) {
    guard += 1;
    const prenom = pick(rng, tpl.pools.prenoms);
    const nom = pick(rng, tpl.pools.noms);
    const key = `${prenom}|${nom}`;
    if (used.has(key)) continue;
    used.add(key);

    const mobile = rng() < 0.78;
    let numero = '';
    for (let i = 0; i < 4; i += 1) numero += String(randInt(rng, 10, 99));
    const telephone = `${mobile ? '06' : '02'} ${numero.slice(0, 2)} ${numero.slice(2, 4)} ${numero.slice(4, 6)} ${numero.slice(6, 8)}`;

    const prefs = [];
    if (rng() < 0.55) prefs.push(pick(rng, tpl.pools.preferences));
    if (rng() < 0.18) {
      const extra = pick(rng, tpl.pools.preferences);
      if (!prefs.includes(extra)) prefs.push(extra);
    }
    const allergies = rng() < 0.22 ? [pick(rng, tpl.pools.allergies)] : [];

    clients.push({
      id: `cli-${String(clients.length + 1).padStart(3, '0')}`,
      nom,
      prenom,
      telephone,
      email: `${slug(prenom)}.${slug(nom)}${rng() < 0.3 ? randInt(rng, 2, 89) : ''}@example.fr`,
      preferences: prefs.join(' · '),
      allergies: allergies.join(' · '),
      creeLe: isoAddDays(anchorISO, -randInt(rng, 12, 1100)),
    });
  }
  return clients;
}

/**
 * Construit le jeu de démonstration complet pour la date `now`.
 * @param {object} template contenu de data/seed.json
 * @param {Date} now date courante (heure locale)
 * @param {object|null} previousRestaurant réglages à conserver lors d'une régénération
 */
export function buildDemo(template, now = new Date(), previousRestaurant = null) {
  const anchorISO = isoLocal(now);
  const rng = mulberry32(hashStr(`tablee|${anchorISO}`));
  const restaurant = { ...structuredClone(template.restaurant), ...(previousRestaurant || {}) };
  delete restaurant.motifErreur;
  const tables = structuredClone(template.tables);
  const clients = buildClients(template, rng, anchorISO);
  const reservations = [];
  const occupancy = new Map(); // date -> [{tableId, start, end}]
  const dur = Number(restaurant.dureeServiceMin) || 90;
  const pools = template.pools;
  let seq = 0;

  const nextId = () => {
    seq += 1;
    return `res-${String(seq).padStart(4, '0')}`;
  };

  function busyFor(dateISO, startMin) {
    if (!occupancy.has(dateISO)) occupancy.set(dateISO, []);
    return occupancy.get(dateISO).filter((b) => startMin < b.end && b.start < startMin + dur);
  }

  function assignTable(dateISO, startMin, couverts) {
    const busy = busyFor(dateISO, startMin);
    const used = new Set(busy.map((b) => b.tableId));
    const candidates = tables
      .filter((t) => t.places >= couverts && !used.has(t.id))
      .sort((a, b) => a.places - b.places || a.nom.localeCompare(b.nom));
    if (!candidates.length) return null;
    const pool = candidates.slice(0, Math.min(3, candidates.length));
    const table = pick(rng, pool);
    occupancy.get(dateISO).push({ tableId: table.id, start: startMin, end: startMin + dur });
    return table.id;
  }

  function source(rngLocal) {
    const r = rngLocal();
    if (r < 0.46) return 'en_ligne';
    if (r < 0.86) return 'telephone';
    return 'sur_place';
  }

  function createdStamp(dateISO, heure, status) {
    const base = new Date(`${dateISO}T${heure}:00`);
    const lead = status === 'terminee' || status === 'no_show' || dateISO < anchorISO
      ? randInt(rng, 1, 26)
      : randInt(rng, 0, 18);
    base.setDate(base.getDate() - lead);
    base.setHours(randInt(rng, 9, 20), pick(rng, [0, 10, 15, 25, 30, 40, 45, 55]), 0, 0);
    return base.toISOString();
  }

  /**
   * Certaines notes de service n'ont de sens qu'au déjeuner (« partir avant
   * 13h30 ») : tirées sur un dîner, elles produisent une incohérence lisible
   * dans le panneau de détail. On restreint ces notes au service du midi.
   */
  function notePool(heure) {
    const midiOnly = pools.notesMidi || [];
    return minutesOf(heure) < MIDI_END_MIN ? [...pools.notes, ...midiOnly] : pools.notes;
  }

  /**
   * Ajoute une réservation si une table est libre. Retourne la réservation ou null.
   * `assign:false` autorise une réservation sans table (utilisé pour l'annulation).
   */
  function addResa(dateISO, heure, couverts, statut, opts = {}) {
    const startMin = minutesOf(heure);
    let tableId = opts.tableId ?? null;
    if (opts.assign !== false && tableId === null) tableId = assignTable(dateISO, startMin, couverts);
    if (opts.assign !== false && tableId === null) return null;
    const client = opts.client || pick(rng, clients);
    const resa = {
      id: nextId(),
      clientId: client.id,
      date: dateISO,
      heure,
      couverts,
      tableId,
      statut,
      source: opts.source || source(rng),
      note: opts.note !== undefined ? opts.note : (rng() < 0.34 ? pick(rng, notePool(heure)) : ''),
      creeLe: opts.creeLe || createdStamp(dateISO, heure, statut),
    };
    if (statut === 'annulee') resa.motif = opts.motif || pick(rng, pools.motifsAnnulation);
    if (opts.arriveLe) resa.arriveLe = opts.arriveLe;
    reservations.push(resa);
    return resa;
  }

  function pastStatus() {
    const r = rng();
    if (r < 0.89) return 'terminee';
    if (r < 0.95) return 'no_show';
    return 'annulee';
  }

  function futureStatus() {
    const r = rng();
    if (r < 0.70) return 'confirmee';
    if (r < 0.92) return 'attente';
    return 'annulee';
  }

  /** Remplit un service : on vise un nombre de couverts, découpé en tablées. */
  function fillService(dateISO, service, target, statusFn) {
    const slots = (service === 'midi' ? restaurant.creneauxMidi : restaurant.creneauxSoir).slice();
    if (!slots.length) return;
    let left = Math.max(0, Math.round(target));
    let guard = 0;
    while (left > 0 && guard < 60) {
      guard += 1;
      const size = takeParty(rng, Math.min(6, left));
      let placed = null;
      for (let attempt = 0; attempt < 5 && !placed; attempt += 1) {
        placed = addResa(dateISO, weightedSlot(rng, slots), size, statusFn());
      }
      if (!placed) {
        // Service saturé à cet instant : on ne boucle pas indéfiniment.
        left -= size;
      } else {
        left -= placed.couverts;
      }
    }
  }

  function dayTargets(dateISO, offset) {
    const wd = weekdayIndex(dateISO); // 0 = dimanche, 5 = vendredi, 6 = samedi
    const weekend = wd === 5 || wd === 6 ? 1 : 0;
    const sunday = wd === 0 ? 1 : 0;
    if (offset < 0) {
      return {
        midi: randInt(rng, 20, 30) + sunday * 5,
        soir: randInt(rng, 24, 34) + weekend * 6,
      };
    }
    const decay = 1 - (offset / 30) * 0.55; // les mois à venir sont moins remplis
    return {
      midi: Math.round((randInt(rng, 18, 28) + sunday * 4) * decay),
      soir: Math.round((randInt(rng, 22, 34) + weekend * 5) * decay),
    };
  }

  // ── 60 jours passés ───────────────────────────────────────────────────────
  for (let offset = -60; offset <= -1; offset += 1) {
    const dateISO = isoAddDays(anchorISO, offset);
    const t = dayTargets(dateISO, offset);
    fillService(dateISO, 'midi', t.midi, pastStatus);
    fillService(dateISO, 'soir', t.soir, pastStatus);
  }

  // ── Aujourd'hui : construit autour de l'heure courante ────────────────────
  const nowMin = now.getHours() * 60 + now.getMinutes();

  // Midi : plan fixe et crédible, statut cohérent avec l'heure.
  const midiPlan = [
    ['12:00', 4], ['12:15', 2], ['12:30', 6], ['12:45', 4],
    ['13:00', 3], ['13:15', 2], ['13:30', 5], ['13:45', 2],
  ];
  for (const [heure, couverts] of midiPlan) {
    const start = minutesOf(heure);
    const statut = start + dur <= nowMin ? 'terminee' : (rng() < 0.25 ? 'attente' : 'confirmee');
    addResa(anchorISO, heure, couverts, statut, { source: source(rng) });
  }
  // Un no-show et une annulation au midi (données de démo assumées).
  addResa(anchorISO, '12:45', 2, 'no_show');
  addResa(anchorISO, '13:15', 4, 'annulee', { assign: false, motif: 'Réservation en double' });

  // Soir : un début de service complet (statut cohérent avec l'heure), puis des
  // arrivées calées sur l'heure courante pour que la page « Aujourd'hui » reste
  // vivante quelle que soit l'heure d'ouverture.
  const earlyEvening = [
    ['19:00', 4], ['19:15', 2], ['19:30', 6], ['19:45', 3],
    ['20:00', 4], ['20:15', 2], ['20:45', 5], ['21:15', 2],
  ];
  for (const [heure, couverts] of earlyEvening) {
    const start = minutesOf(heure);
    const statut = start + dur <= nowMin ? 'terminee' : (rng() < 0.2 ? 'attente' : 'confirmee');
    addResa(anchorISO, heure, couverts, statut);
  }

  const soirSlots = restaurant.creneauxSoir.map(minutesOf);
  const sizes = [4, 2, 6, 3];
  const usedTimes = new Set(earlyEvening.map(([heure]) => heure));
  let upcoming = soirSlots.filter((m) => m >= nowMin + 10 && !usedTimes.has(
    `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`,
  )).slice(0, 4);
  if (upcoming.length < 2) {
    upcoming = soirSlots.slice(-2).filter((m) => !usedTimes.has(
      `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`,
    ));
  }
  upcoming.forEach((slotMin, i) => {
    const heure = `${String(Math.floor(slotMin / 60)).padStart(2, '0')}:${String(slotMin % 60).padStart(2, '0')}`;
    const couverts = sizes[i % sizes.length];
    // La dernière tablée du soir reste « en attente » : la démo montre toujours
    // au moins une demande à confirmer dans la journée.
    const statut = i === upcoming.length - 1 ? 'attente' : 'confirmee';
    addResa(anchorISO, heure, couverts, statut);
  });
  addResa(anchorISO, restaurant.creneauxSoir[2] || '19:30', 3, 'no_show');

  // ── 30 jours à venir ──────────────────────────────────────────────────────
  for (let offset = 1; offset <= 30; offset += 1) {
    const dateISO = isoAddDays(anchorISO, offset);
    const t = dayTargets(dateISO, offset);
    fillService(dateISO, 'midi', t.midi, futureStatus);
    fillService(dateISO, 'soir', t.soir, futureStatus);
  }

  reservations.sort((a, b) => (a.date === b.date ? minutesOf(a.heure) - minutesOf(b.heure) : a.date < b.date ? -1 : 1));

  return {
    meta: {
      version: 1,
      anchorDate: anchorISO,
      generatedAt: new Date().toISOString(),
      seed: `tablee|${anchorISO}`,
      demo: true,
    },
    // L'établissement est une collection à un seul document, comme les autres :
    // list/read/write restent homogènes.
    restaurant: [restaurant],
    tables,
    clients,
    reservations,
  };
}

/** Répartition midi / soir d'une heure 'HH:MM'. */
export function serviceOf(heure) {
  return minutesOf(heure) < MIDI_END_MIN ? 'midi' : 'soir';
}
