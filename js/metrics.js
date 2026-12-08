// Tous les indicateurs sont recalculés ici, à partir des réservations.
//
// Définitions appliquées partout (Aperçu, Service, Statistiques) :
// • « couverts confirmés » = somme des couverts des réservations au statut
//   `confirmee` ou `terminee`. Les statuts `attente`, `annulee` et `no_show`
//   n'entrent jamais dans un compteur de couverts.
// • service « midi » = heure < 15:00, service « soir » = heure >= 15:00.
// • taux de remplissage = couverts confirmés / capacité des services ouverts.
// • taux de no-show = no_show / (toutes les réservations dues, annulées exclues).

import { minutesOf, isoAddDays, normalize, digitsOnly } from './utils.js';

export const MIDI_END_MIN = 15 * 60;
export const COUNTED_STATUTS = ['confirmee', 'terminee'];

export function isMidi(heure) {
  return minutesOf(heure) < MIDI_END_MIN;
}

export function serviceOf(heure) {
  return isMidi(heure) ? 'midi' : 'soir';
}

export function isCounted(resa) {
  return COUNTED_STATUTS.includes(resa.statut);
}

export function coversOf(list) {
  return list.reduce((sum, r) => sum + (isCounted(r) ? r.couverts : 0), 0);
}

/** Couverts confirmés d'une journée, répartis par service (+ attente). */
export function dayCoverage(reservations, dateISO, restaurant) {
  const day = reservations.filter((r) => r.date === dateISO && isCounted(r));
  const attente = reservations.filter((r) => r.date === dateISO && r.statut === 'attente');
  const midi = coversOf(day.filter((r) => isMidi(r.heure)));
  const soir = coversOf(day.filter((r) => !isMidi(r.heure)));
  const capacite = Number(restaurant.capaciteMidi || restaurant.capacite || 0)
    + Number(restaurant.capaciteSoir || restaurant.capacite || 0);
  return {
    midi,
    soir,
    total: midi + soir,
    couvertsAttente: coversOf(attente),
    nbReservations: day.length,
    nbAttente: attente.length,
    capacite,
    taux: capacite > 0 ? (midi + soir) / capacite : 0,
  };
}

/** Chiffre d'affaires encaissé estimé du jour (réservations terminées). */
export function dayRevenue(reservations, dateISO, ticketMoyen) {
  const terminees = reservations.filter((r) => r.date === dateISO && r.statut === 'terminee');
  const couverts = coversOf(terminees);
  return { couverts, montant: couverts * (Number(ticketMoyen) || 0), nb: terminees.length };
}

/** Prochaine arrivée aujourd'hui (couverts confirmés, heure >= maintenant). */
export function nextArrival(reservations, now = new Date()) {
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const candidates = reservations
    .filter((r) => r.date === today && r.statut === 'confirmee' && !r.arriveLe && minutesOf(r.heure) >= nowMin)
    .sort((a, b) => minutesOf(a.heure) - minutesOf(b.heure));
  if (!candidates.length) return null;
  const resa = candidates[0];
  return { resa, minutes: minutesOf(resa.heure) - nowMin };
}

/** Arrivées encore attendues un jour donné, triées par heure. */
export function todayArrivals(reservations, dateISO) {
  return reservations
    .filter((r) => r.date === dateISO && ['confirmee', 'attente'].includes(r.statut))
    .sort(byHeureAsc);
}

/** Tri utilitaire (heure croissante) — évite de dupliquer la logique dans les vues. */
export function byHeureAsc(a, b) {
  return minutesOf(a.heure) - minutesOf(b.heure);
}

export function todayList(reservations, dateISO) {
  return reservations.filter((r) => r.date === dateISO).sort(byHeureAsc);
}

/**
 * Créneaux encore libres pour un service : pour chaque créneau, on cumule les
 * couverts des réservations dont l'occupation [heure, heure + durée) recouvre
 * le créneau, puis on compare à la capacité du service.
 */
export function freeSlots(restaurant, reservations, dateISO, service, minPlaces = 2) {
  const slots = service === 'midi' ? restaurant.creneauxMidi : restaurant.creneauxSoir;
  const capacite = Number(service === 'midi' ? restaurant.capaciteMidi : restaurant.capaciteSoir)
    || Number(restaurant.capacite) || 0;
  const dur = Number(restaurant.dureeServiceMin) || 90;
  const dayResas = reservations.filter((r) => r.date === dateISO && isCounted(r) && serviceOf(r.heure) === service);
  return slots.map((heure) => {
    const start = minutesOf(heure);
    const used = dayResas
      .filter((r) => {
        const rStart = minutesOf(r.heure);
        return rStart < start + dur && start < rStart + dur;
      })
      .reduce((sum, r) => sum + r.couverts, 0);
    return { heure, used, remaining: Math.max(0, capacite - used), capacite };
  }).filter((slot) => slot.remaining >= minPlaces);
}

/** Couverts par jour sur une fenêtre glissante (inclut le dernier jour). */
export function dailyCovers(reservations, endISO, days = 30) {
  const out = [];
  for (let i = days - 1; i >= 0; i -= 1) {
    const dateISO = isoAddDays(endISO, -i);
    const list = reservations.filter((r) => r.date === dateISO && isCounted(r));
    out.push({
      date: dateISO,
      couverts: coversOf(list),
      reservations: list.length,
      noShow: reservations.filter((r) => r.date === dateISO && r.statut === 'no_show').length,
    });
  }
  return out;
}

export function sourceBreakdown(reservations, fromISO, toISO) {
  const inWindow = reservations.filter((r) => r.date >= fromISO && r.date <= toISO && r.statut !== 'annulee');
  const total = inWindow.length;
  const map = { en_ligne: 0, telephone: 0, sur_place: 0 };
  inWindow.forEach((r) => {
    if (map[r.source] === undefined) map[r.source] = 0;
    map[r.source] += 1;
  });
  return {
    total,
    parts: Object.entries(map).map(([source, nb]) => ({
      source,
      nb,
      part: total ? nb / total : 0,
    })),
  };
}

/** Statistiques de no-show sur des dates passées strictement antérieures à `todayISO`. */
export function noShowStats(reservations, fromISO, toISO, todayISO) {
  const dues = reservations.filter(
    (r) => r.date >= fromISO && r.date <= toISO && r.date < todayISO && r.statut !== 'annulee',
  );
  const noShow = dues.filter((r) => r.statut === 'no_show');
  const couvertsPerdus = noShow.reduce((sum, r) => sum + r.couverts, 0);
  return {
    total: dues.length,
    noShow: noShow.length,
    couvertsPerdus,
    taux: dues.length ? noShow.length / dues.length : 0,
  };
}

export function periodCovers(reservations, fromISO, toISO) {
  const list = reservations.filter((r) => r.date >= fromISO && r.date <= toISO && isCounted(r));
  return { couverts: coversOf(list), reservations: list.length };
}

/** Filtre partagé entre la vue Réservations et les vérifications. */
export function filterReservations(reservations, clients, { filtre = 'toutes', statut = '', q = '', today }) {
  const byId = new Map(clients.map((c) => [c.id, c]));
  const qn = normalize(q);
  const qd = digitsOnly(q);
  return reservations.filter((r) => {
    if (statut && r.statut !== statut) return false;
    if (filtre === 'aujourdhui' && r.date !== today) return false;
    if (filtre === 'futures' && !(r.date > today)) return false;
    if (filtre === 'passees' && !(r.date < today)) return false;
    if (!qn) return true;
    const c = byId.get(r.clientId);
    if (!c) return false;
    const hay = normalize(`${c.prenom} ${c.nom} ${c.email}`);
    const digits = digitsOnly(c.telephone);
    return hay.includes(qn) || (qd.length >= 2 && digits.includes(qd));
  });
}

/** Historique d'un client, du plus récent au plus ancien. */
export function clientHistory(reservations, clientId) {
  return reservations
    .filter((r) => r.clientId === clientId)
    .sort((a, b) => (a.date === b.date ? minutesOf(b.heure) - minutesOf(a.heure) : a.date < b.date ? 1 : -1));
}

/** Synthèse client : visites terminées, no-shows, dernière visite. */
export function clientSummary(reservations, clientId, todayISO) {
  const history = clientHistory(reservations, clientId);
  const terminees = history.filter((r) => r.statut === 'terminee');
  const noShow = history.filter((r) => r.statut === 'no_show');
  const annulees = history.filter((r) => r.statut === 'annulee');
  const passees = history.filter((r) => r.date <= todayISO && isCounted(r));
  const couverts = terminees.reduce((sum, r) => sum + r.couverts, 0);
  return {
    history,
    visites: terminees.length,
    noShow: noShow.length,
    annulees: annulees.length,
    couverts,
    derniere: passees.length ? passees[0].date : null,
    moyenne: terminees.length ? couverts / terminees.length : 0,
  };
}
