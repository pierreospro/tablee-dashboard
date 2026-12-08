// Transitions autorisées sur une réservation. Toute action de l'interface
// passe par ici : une seule règle métier, utilisée par l'Aperçu, la vue
// Réservations et le panneau de détail.

import * as store from './store.js';
import { todayISO } from './utils.js';

export const ACTION_LABELS = {
  confirmer: 'Réservation confirmée',
  arriver: 'Arrivée enregistrée',
  terminer: 'Réservation terminée',
  no_show: 'No-show enregistré',
  annuler: 'Réservation annulée',
};

/**
 * Actions légitimes pour une réservation.
 * Sur une date future, seules la confirmation et l'annulation ont du sens :
 * on ne pointe pas une arrivée qui n'a pas encore eu lieu.
 */
export function allowedActions(resa, today = todayISO()) {
  if (!resa) return [];
  const isFuture = resa.date > today;
  const out = [];
  if (resa.statut === 'attente') out.push({ key: 'confirmer', label: 'Confirmer', variant: 'primary' });
  if (['confirmee', 'attente'].includes(resa.statut)) {
    if (!isFuture && !resa.arriveLe) {
      out.push({
        key: 'arriver',
        label: 'Marquer arrivé',
        variant: resa.statut === 'confirmee' ? 'primary' : '',
      });
    }
    if (!isFuture) out.push({ key: 'terminer', label: 'Marquer terminé', variant: '' });
    if (!isFuture) out.push({ key: 'no_show', label: 'No-show', variant: '' });
    out.push({ key: 'annuler', label: 'Annuler', variant: 'danger' });
  }
  return out;
}

export async function applyAction(id, action, { motif = '' } = {}) {
  const resa = await store.read('reservations', id);
  if (!resa) throw new Error('Réservation introuvable');
  if (!allowedActions(resa).some((a) => a.key === action)) {
    throw new Error('Cette action n’est pas possible pour ce statut.');
  }
  // Mode connecté : la transition part au serveur, qui applique exactement les
  // mêmes règles et journalise l'opération (l'interface ne fait pas autorité).
  if (store.isApiMode()) {
    return store.apiAction(id, action, { motif });
  }
  const next = { ...resa, majLe: new Date().toISOString() };
  switch (action) {
    case 'confirmer':
      next.statut = 'confirmee';
      break;
    case 'arriver':
      next.arriveLe = new Date().toISOString();
      if (next.statut === 'attente') next.statut = 'confirmee';
      break;
    case 'terminer':
      next.statut = 'terminee';
      break;
    case 'no_show':
      next.statut = 'no_show';
      break;
    case 'annuler':
      next.statut = 'annulee';
      next.motif = motif || 'Sans motif';
      break;
    default:
      throw new Error(`Action inconnue : ${action}`);
  }
  return store.write('reservations', next);
}