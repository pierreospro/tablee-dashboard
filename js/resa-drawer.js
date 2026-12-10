// Panneau de détail d'une réservation, partagé par l'Aperçu et la vue
// Réservations. Toutes les actions y persistent via actions.js.

import * as store from './store.js';
import { applyAction, allowedActions, ACTION_LABELS } from './actions.js';
import {
  openDrawer, updateDrawer, closeDrawer, statutBadge, sourceBadge, showToast, confirmDialog,
} from './ui.js';
import {
  esc, fmtDateLong, fmtDateTime, fmtNum, todayISO,
} from './utils.js';

const HIST_LIMIT = 5;

function clientName(client, resa) {
  if (!client) return 'Client inconnu';
  return `${client.prenom} ${client.nom}`;
}

function bodyHtml(resa, client, history, allResas) {
  const isFuture = resa.date > todayISO();
  const visits = history.filter((r) => r.statut === 'terminee').length;
  const noShows = history.filter((r) => r.statut === 'no_show').length;
  const notes = [];
  if (client?.allergies) notes.push(`<div class="alert-line danger"><strong>Allergie :</strong> ${esc(client.allergies)}</div>`);
  if (resa.note) notes.push(`<div class="alert-line"><strong>Note de service :</strong> ${esc(resa.note)}</div>`);
  if (resa.arriveLe) notes.push(`<div class="alert-line" style="background:#e6f1ec;border-color:#cfe4da;color:#0a4a3a"><strong>Arrivée pointée</strong> le ${esc(fmtDateTime(resa.arriveLe))}.</div>`);

  return `
    <div class="section-label">Réservation</div>
    <dl class="dl">
      <dt>Date</dt><dd>${esc(fmtDateLong(resa.date))}${isFuture ? ' <span class="chip">à venir</span>' : ''}</dd>
      <dt>Heure</dt><dd>${esc(resa.heure)}</dd>
      <dt>Couverts</dt><dd>${fmtNum(resa.couverts)}</dd>
      <dt>Table</dt><dd>${resa.tableId ? esc(resa.tableId) : '<span class="t-mut">non affectée</span>'}</dd>
      <dt>Statut</dt><dd>${statutBadge(resa.statut)}</dd>
      <dt>Source</dt><dd>${sourceBadge(resa.source)}</dd>
      <dt>Créée le</dt><dd>${esc(fmtDateTime(resa.creeLe))}</dd>
      ${resa.motif ? `<dt>Motif</dt><dd>${esc(resa.motif)}</dd>` : ''}
    </dl>
    ${notes.join('')}

    <div class="section-label">Client</div>
    <dl class="dl">
      <dt>Nom</dt><dd>${esc(clientName(client, resa))}</dd>
      <dt>Téléphone</dt><dd>${client ? `<a href="tel:${esc(client.telephone.replace(/\s/g, ''))}">${esc(client.telephone)}</a>` : '—'}</dd>
      <dt>Email</dt><dd>${client?.email ? `<a href="mailto:${esc(client.email)}">${esc(client.email)}</a>` : '—'}</dd>
      <dt>Préférences</dt><dd>${client?.preferences ? esc(client.preferences) : '<span class="t-mut">aucune</span>'}</dd>
      <dt>Allergies</dt><dd>${client?.allergies ? esc(client.allergies) : '<span class="t-mut">aucune</span>'}</dd>
    </dl>

    <div class="section-label">Historique client</div>
    <p class="t-small t-mut" style="margin-bottom:8px">${fmtNum(visits)} visite${visits > 1 ? 's' : ''} honorée${visits > 1 ? 's' : ''} · ${fmtNum(noShows)} no-show${noShows > 1 ? 's' : ''} · ${fmtNum(history.length)} réservation${history.length > 1 ? 's' : ''} au total</p>
    <ul class="hist">
      ${history.slice(0, HIST_LIMIT).map((r) => `
        <li>
          <span class="cell-date">${esc(r.date.split('-').reverse().join('/'))}<span class="cell-sub">${esc(r.heure)}</span></span>
          <span>${r.couverts} couv.${r.tableId ? ` · ${esc(r.tableId)}` : ''}</span>
          ${statutBadge(r.statut)}
        </li>`).join('') || '<li class="t-mut">Aucun historique</li>'}
    </ul>
  `;
}

function footerHtml(resa, today) {
  const actions = allowedActions(resa, today);
  if (!actions.length) {
    return `<span class="t-mut t-small">Aucune action disponible pour ce statut.</span>
      <button type="button" class="btn btn-ghost" data-close-panel>Fermer</button>`;
  }
  return actions
    .map((action) => `<button type="button" class="btn ${action.variant === 'primary' ? 'btn-primary' : action.variant === 'danger' ? 'btn-danger' : ''}" data-act="${esc(action.key)}">${esc(action.label)}</button>`)
    .join('') + '<button type="button" class="btn btn-ghost" data-close-panel>Fermer</button>';
}

/**
 * Ouvre le panneau pour une réservation donnée.
 * @param {object} options.resa réservation
 * @param {object} options.trigger élément déclencheur (focus rendu à la fermeture)
 * @param {function} options.onChanged appelé après toute action persistée
 */
export async function openResaDrawer({ resa, trigger = null, onChanged = null }) {
  let current = resa;
  const [clients, allResas] = await Promise.all([
    store.list('clients'),
    store.list('reservations'),
  ]);
  const client = clients.find((c) => c.id === current.clientId) || null;
  const fullHistory = allResas.filter((r) => r.clientId === current.clientId);

  const title = () => (client ? `${client.prenom} ${client.nom}` : 'Réservation');
  const subtitle = () => `${fmtDateLong(current.date)} · ${current.heure} · ${current.couverts} couvert${current.couverts > 1 ? 's' : ''}`;

  const paintInitial = () => {
    openDrawer({
      title: title(),
      subtitle: subtitle(),
      body: bodyHtml(current, client, fullHistory, allResas),
      footer: footerHtml(current, todayISO()),
      trigger,
    });
    wire();
  };

  const paint = () => {
    updateDrawer({
      title: title(),
      subtitle: subtitle(),
      body: bodyHtml(current, client, fullHistory, allResas),
      footer: footerHtml(current, todayISO()),
    });
    wire();
  };

  function wire() {
    const root = document.getElementById('drawer-root');
    if (!root) return;
    root.querySelector('[data-close-panel]')?.addEventListener('click', () => closeDrawer());
    root.querySelectorAll('[data-act]').forEach((btn) => {
      btn.addEventListener('click', () => run(btn.dataset.act));
    });
  }

  async function run(action) {
    let motif = '';
    if (action === 'annuler') {
      const answer = await confirmDialog({
        title: 'Annuler la réservation ?',
        message: `${clientName(client, current)} — ${fmtDateLong(current.date)} à ${current.heure}, ${current.couverts} couvert(s).`,
        confirmLabel: 'Annuler la réservation',
        cancelLabel: 'Retour',
        danger: true,
        prompt: { label: 'Motif (facultatif)', placeholder: 'Empêchement, réservation en double…', value: '' },
      });
      if (answer === null) return;
      motif = answer === true ? 'Sans motif' : answer;
    }
    try {
      current = await applyAction(current.id, action, { motif });
      // Les listes du panneau sont des instantanés : on remplace la ligne
      // modifiée pour que l'historique affiché ne montre pas l'ancien statut.
      const replace = (list) => {
        const index = list.findIndex((item) => item.id === current.id);
        if (index !== -1) list[index] = current;
      };
      replace(allResas);
      replace(fullHistory);
      showToast(ACTION_LABELS[action] || 'Modification enregistrée');
      paint();
      if (onChanged) await onChanged({ resa: current });
    } catch (err) {
      console.error(err);
      showToast(err.message || 'Action impossible', 'error');
    }
  }

  paintInitial();
}