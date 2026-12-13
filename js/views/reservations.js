// Écran 2 — Réservations : le cœur de la demande (passées / futures).
// Filtres, recherche, tri, tableau paginé et panneau de détail avec actions
// qui persistent réellement.

import * as store from '../store.js';
import { filterReservations, isMidi } from '../metrics.js';
import {
  esc, fmtDateMedium, fmtNum, minutesOf, todayISO,
} from '../utils.js';
import { statutBadge, emptyState, showToast, SOURCE_LABELS, STATUT_LABELS, STATUT_ORDER } from '../ui.js';
import { openResaDrawer } from '../resa-drawer.js';

const PAGE_SIZE = 40;
const FILTRES = [
    ['aujourdhui', 'Aujourd’hui'],
    ['futures', 'Futures'],
    ['passees', 'Passées'],
    ['toutes', 'Toutes'],
];

export const meta = {
  title: 'Réservations',
  sub: () => 'Historique et à venir',
};

function sortRows(rows, tri) {
  const sorted = rows.toSorted((a, b) => {
    if (a.date !== b.date) return a.date < b.date ? -1 : 1;
    return minutesOf(a.heure) - minutesOf(b.heure);
  });
  return tri === 'desc' ? sorted.reverse() : sorted;
}

export async function render(ctx) {
  const [reservations, clients, restaurant] = await Promise.all([
    store.list('reservations'),
    store.list('clients'),
    store.getRestaurant(),
  ]);
  const today = todayISO();
  const p = ctx.params || {};
  const state = {
    filtre: FILTRES.some(([key]) => key === p.filtre) ? p.filtre : 'futures',
    statut: STATUT_ORDER.includes(p.statut) ? p.statut : '',
    q: p.q || '',
    tri: p.tri === 'desc' ? 'desc' : 'asc',
    page: Math.max(1, Number(p.page) || 1),
  };
  const clientsById = new Map(clients.map((c) => [c.id, c]));

  ctx.el.innerHTML = `
    <div class="toolbar" role="search">
      <div class="toolbar-group">
        <div class="segmented" role="group" aria-label="Période">
          ${FILTRES.map(([key, label]) => `<button type="button" data-filtre="${key}" aria-pressed="${state.filtre === key}">${esc(label)}</button>`).join('')}
        </div>
        <div class="select-inline">
          <label for="f-statut">Statut</label>
          <select id="f-statut">
            <option value="">Tous</option>
            ${STATUT_ORDER.map((s) => `<option value="${s}" ${state.statut === s ? 'selected' : ''}>${esc(STATUT_LABELS[s])}</option>`).join('')}
          </select>
        </div>
        <div class="select-inline">
          <label for="f-tri">Tri</label>
          <select id="f-tri">
            <option value="asc" ${state.tri === 'asc' ? 'selected' : ''}>Date croissante</option>
            <option value="desc" ${state.tri === 'desc' ? 'selected' : ''}>Date décroissante</option>
          </select>
        </div>
      </div>
      <div class="toolbar-group">
        <div class="search">
          <span class="search-icon" aria-hidden="true">⌕</span>
          <label class="sr-only" for="f-q">Rechercher un client</label>
          <input id="f-q" class="input" type="search" placeholder="Nom, téléphone ou email" value="${esc(state.q)}" autocomplete="off">
        </div>
        <button type="button" class="btn btn-ghost btn-sm" data-reset>Réinitialiser</button>
      </div>
    </div>
    <p class="result-line" id="resa-count" aria-live="polite"></p>
    <section class="card">
      <div class="table-scroll">
        <table class="data" data-testid="resa-table">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Heure</th>
              <th scope="col">Nom</th>
              <th scope="col" class="num">Couverts</th>
              <th scope="col">Table</th>
              <th scope="col">Statut</th>
              <th scope="col">Note</th>
            </tr>
          </thead>
          <tbody id="resa-tbody" data-testid="resa-rows"></tbody>
        </table>
      </div>
      <div class="pager" id="resa-pager"></div>
    </section>`;

  const tbody = ctx.el.querySelector('#resa-tbody');
  const countEl = ctx.el.querySelector('#resa-count');
  const pagerEl = ctx.el.querySelector('#resa-pager');
  const qInput = ctx.el.querySelector('#f-q');

  function rowHtml(r) {
    const client = clientsById.get(r.clientId);
    const name = client ? `${client.prenom} ${client.nom}` : 'Client inconnu';
    const note = r.note || (r.statut === 'annulee' ? `Motif : ${r.motif || 'non précisé'}` : '');
    return `<tr data-id="${esc(r.id)}" data-statut="${esc(r.statut)}" data-date="${esc(r.date)}" data-couverts="${r.couverts}">
      <td class="cell-date">${esc(fmtDateMedium(r.date))}<span class="cell-sub">${esc(r.date.split('-')[0])}</span></td>
      <td class="cell-date">${esc(r.heure)}<span class="cell-sub">${isMidi(r.heure) ? 'midi' : 'soir'}</span></td>
      <td>
        <button type="button" class="row-open" data-open="${esc(r.id)}" aria-label="Détail de la réservation de ${esc(name)}">${esc(name)}</button>
        <span class="cell-sub">${esc(SOURCE_LABELS[r.source] || r.source)}</span>
      </td>
      <td class="num">${fmtNum(r.couverts)}</td>
      <td>${r.tableId ? esc(r.tableId) : '<span class="t-mut">—</span>'}</td>
      <td>${statutBadge(r.statut)}${r.arriveLe ? '<span class="cell-sub">arrivé</span>' : ''}</td>
      <td class="cell-note">${note ? `<span title="${esc(note)}">${esc(note)}</span>` : '<span class="t-mut">—</span>'}</td>
    </tr>`;
  }

  function apply() {
    const rows = sortRows(
      filterReservations(reservations, clients, {
        filtre: state.filtre, statut: state.statut, q: state.q, today,
      }),
      state.tri,
    );
    const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    state.page = Math.min(state.page, pages);
    const start = (state.page - 1) * PAGE_SIZE;
    const visible = rows.slice(start, start + PAGE_SIZE);

    tbody.innerHTML = visible.length
      ? visible.map(rowHtml).join('')
      : `<tr><td colspan="7">${emptyState({
        title: 'Aucune réservation pour ces filtres',
        text: 'Élargissez la période ou videz la recherche.',
        icon: '∅',
      })}</td></tr>`;

    const label = state.filtre === 'toutes' ? 'réservations' : 'réservations';
    countEl.innerHTML = `<strong>${fmtNum(rows.length)}</strong> ${label} · page ${state.page}/${pages}`
      + (rows.length ? ` · ${fmtNum(start + 1)}–${fmtNum(start + visible.length)}` : '')
      + (state.q ? ` · recherche « ${esc(state.q)} »` : '');

    pagerEl.innerHTML = `
      <span>${rows.length ? `${fmtNum(start + 1)}–${fmtNum(start + visible.length)} sur ${fmtNum(rows.length)}` : 'Aucun résultat'}</span>
      <div class="pager-actions">
        <button type="button" class="btn btn-sm" data-page="prev" ${state.page <= 1 ? 'disabled' : ''}>← Précédent</button>
        <button type="button" class="btn btn-sm" data-page="next" ${state.page >= pages ? 'disabled' : ''}>Suivant →</button>
      </div>`;

    ctx.el.querySelectorAll('[data-filtre]').forEach((btn) => {
      btn.setAttribute('aria-pressed', String(btn.dataset.filtre === state.filtre));
    });
    syncHash();
  }

  function syncHash() {
    const qs = new URLSearchParams();
    if (state.filtre !== 'futures') qs.set('filtre', state.filtre);
    if (state.statut) qs.set('statut', state.statut);
    if (state.q) qs.set('q', state.q);
    if (state.tri !== 'asc') qs.set('tri', state.tri);
    if (state.page > 1) qs.set('page', String(state.page));
    const hash = `#/reservations${qs.toString() ? `?${qs.toString()}` : ''}`;
    if (location.hash !== hash) history.replaceState(null, '', hash);
  }

  ctx.el.querySelector('.segmented').addEventListener('click', (event) => {
    const btn = event.target.closest('[data-filtre]');
    if (!btn) return;
    state.filtre = btn.dataset.filtre;
    state.page = 1;
    apply();
  });

  ctx.el.querySelector('#f-statut').addEventListener('change', (event) => {
    state.statut = event.target.value;
    state.page = 1;
    apply();
  });

  ctx.el.querySelector('#f-tri').addEventListener('change', (event) => {
    state.tri = event.target.value;
    state.page = 1;
    apply();
  });

  let searchTimer = null;
  qInput.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = qInput.value.trim();
      state.page = 1;
      apply();
    }, 120);
  });

  ctx.el.querySelector('[data-reset]').addEventListener('click', () => {
    state.filtre = 'futures';
    state.statut = '';
    state.q = '';
    state.tri = 'asc';
    state.page = 1;
    qInput.value = '';
    ctx.el.querySelector('#f-statut').value = '';
    ctx.el.querySelector('#f-tri').value = 'asc';
    apply();
  });

  pagerEl.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-page]');
    if (!btn) return;
    state.page += btn.dataset.page === 'next' ? 1 : -1;
    apply();
    ctx.el.querySelector('.card').scrollIntoView({ block: 'nearest' });
  });

  tbody.addEventListener('click', (event) => {
    const row = event.target.closest('tr[data-id]');
    if (!row) return;
    const resa = reservations.find((r) => r.id === row.dataset.id);
    if (!resa) return;
    openResaDrawer({
      resa,
      trigger: row.querySelector('[data-open]'),
      onChanged: async () => {
        // Le tableau est rendu à partir d'un instantané pris au chargement de
        // la vue : après une action, il faut relire la collection, sinon la
        // ligne garde son ancien statut (« En attente » après confirmation)
        // alors que le serveur (ou localStorage) a bien enregistré.
        const fresh = await store.list('reservations');
        reservations.splice(0, reservations.length, ...fresh);
        apply();
      },
    });
  });

  apply();
}
