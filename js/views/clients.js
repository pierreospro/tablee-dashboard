// Écran 4 — Clients : liste, recherche, fiche détaillée avec historique et
// préférences modifiables (persistées).

import * as store from '../store.js';
import { clientSummary } from '../metrics.js';
import {
  esc, fmtDateMedium, fmtDateNumeric, fmtNum, normalize, digitsOnly, todayISO,
} from '../utils.js';
import {
  openDrawer, updateDrawer, closeDrawer, statutBadge, emptyState, showToast,
} from '../ui.js';

export const meta = {
  title: 'Clients',
  sub: () => 'Fiches et historique de visites',
};

const TRIS = [
  ['visite', 'Dernière visite'],
  ['nom', 'Nom (A–Z)'],
  ['visites', 'Nombre de visites'],
];

export async function render(ctx) {
  const [reservations, clients] = await Promise.all([
    store.list('reservations'),
    store.list('clients'),
  ]);
  const today = todayISO();
  const p = ctx.params || {};
  const state = {
    q: p.q || '',
    tri: TRIS.some(([k]) => k === p.tri) ? p.tri : 'visite',
  };

  // `entries` est un instantané : il doit être reconstruit après une
  // modification, sinon la fiche enregistrée garde ses anciennes valeurs
  // (téléphone, préférences, allergies) dans le tableau.
  const buildEntries = () => clients.map((c) => ({ client: c, stats: clientSummary(reservations, c.id, today) }));
  const entries = buildEntries();

  /** Relit les fiches depuis le store puis reconstruit le tableau. */
  async function refreshAfterEdit() {
    const fresh = await store.list('clients');
    clients.splice(0, clients.length, ...fresh);
    entries.splice(0, entries.length, ...buildEntries());
    apply();
  }

  ctx.el.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <div class="search">
          <span class="search-icon" aria-hidden="true">⌕</span>
          <label class="sr-only" for="cli-q">Rechercher un client</label>
          <input id="cli-q" class="input" type="search" placeholder="Nom, téléphone ou email" value="${esc(state.q)}" autocomplete="off">
        </div>
      </div>
      <div class="toolbar-group">
        <div class="select-inline">
          <label for="cli-tri">Trier par</label>
          <select id="cli-tri">
            ${TRIS.map(([k, label]) => `<option value="${k}" ${state.tri === k ? 'selected' : ''}>${esc(label)}</option>`).join('')}
          </select>
        </div>
      </div>
    </div>
    <p class="result-line" id="cli-count" aria-live="polite"></p>
    <section class="card">
      <div class="table-scroll">
        <table class="data" data-testid="clients-table">
          <thead>
            <tr>
              <th scope="col">Nom</th>
              <th scope="col">Téléphone</th>
              <th scope="col" class="num">Visites</th>
              <th scope="col">Dernière visite</th>
              <th scope="col" class="num">No-shows</th>
              <th scope="col">Allergies</th>
            </tr>
          </thead>
          <tbody id="cli-tbody" data-testid="clients-rows"></tbody>
        </table>
      </div>
    </section>`;

  const tbody = ctx.el.querySelector('#cli-tbody');
  const countEl = ctx.el.querySelector('#cli-count');

  function apply() {
    const q = normalize(state.q);
    const qd = digitsOnly(state.q);
    let rows = entries.filter(({ client }) => {
      if (!q) return true;
      const hay = normalize(`${client.prenom} ${client.nom} ${client.email}`);
      return hay.includes(q) || (qd.length >= 2 && digitsOnly(client.telephone).includes(qd));
    });
    if (state.tri === 'nom') {
      rows.sort((a, b) => `${a.client.nom} ${a.client.prenom}`.localeCompare(`${b.client.nom} ${b.client.prenom}`, 'fr'));
    } else if (state.tri === 'visites') {
      rows.sort((a, b) => b.stats.visites - a.stats.visites || a.client.nom.localeCompare(b.client.nom, 'fr'));
    } else {
      rows.sort((a, b) => {
        if (a.stats.derniere === b.stats.derniere) return a.client.nom.localeCompare(b.client.nom, 'fr');
        if (!a.stats.derniere) return 1;
        if (!b.stats.derniere) return -1;
        return a.stats.derniere < b.stats.derniere ? 1 : -1;
      });
    }
    rows = rows.slice(0, 80);

    tbody.innerHTML = rows.length ? rows.map(({ client, stats }) => `
      <tr data-id="${esc(client.id)}" data-nom="${esc(normalize(client.nom))}">
        <td><button type="button" class="row-open" data-open="${esc(client.id)}">${esc(client.prenom)} ${esc(client.nom)}</button>
          <span class="cell-sub">${esc(client.email)}</span></td>
        <td class="nowrap">${esc(client.telephone)}</td>
        <td class="num">${fmtNum(stats.visites)}<span class="cell-sub">${fmtNum(stats.couverts)} couv.</span></td>
        <td class="nowrap">${stats.derniere ? esc(fmtDateMedium(stats.derniere)) : '<span class="t-mut">jamais</span>'}</td>
        <td class="num">${stats.noShow ? `<span class="badge badge-no_show">${fmtNum(stats.noShow)}</span>` : '0'}</td>
        <td>${client.allergies ? `<span class="chip chip-warn">${esc(client.allergies)}</span>` : '<span class="t-mut">—</span>'}</td>
      </tr>`).join('') : `<tr><td colspan="6">${emptyState({
        title: 'Aucun client trouvé',
        text: 'Essayez un autre nom ou un numéro de téléphone.',
        icon: '∅',
      })}</td></tr>`;

    countEl.innerHTML = `<strong>${fmtNum(rows.length)}</strong> client${rows.length > 1 ? 's' : ''} affiché${rows.length > 1 ? 's' : ''}`
      + ` · ${fmtNum(entries.length)} au total` + (state.q ? ` · recherche « ${esc(state.q)} »` : '');
    history.replaceState(null, '', `#/clients?${new URLSearchParams({
      ...(state.q ? { q: state.q } : {}), ...(state.tri !== 'visite' ? { tri: state.tri } : {}),
    }).toString()}`);
  }

  let timer = null;
  ctx.el.querySelector('#cli-q').addEventListener('input', (event) => {
    state.q = event.target.value.trim();
    clearTimeout(timer);
    timer = setTimeout(apply, 120);
  });
  ctx.el.querySelector('#cli-tri').addEventListener('change', (event) => {
    state.tri = event.target.value;
    apply();
  });

  tbody.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-open]');
    if (!btn) return;
    const client = clients.find((c) => c.id === btn.dataset.open);
    if (client) openClientDrawer({ client, trigger: btn, reservations, onChanged: refreshAfterEdit });
  });

  apply();

  // Lien direct depuis le panneau d'une réservation : #/clients?open=cli-042
  if (p.open) {
    const client = clients.find((c) => c.id === p.open);
    if (client) openClientDrawer({ client, reservations, onChanged: refreshAfterEdit });
  }
}

/** Fiche client : coordonnées, préférences éditables, historique complet. */
export function openClientDrawer({ client, trigger = null, reservations, onChanged = null }) {
  let current = { ...client };
  const history = reservations
    .filter((r) => r.clientId === current.id)
    .sort((a, b) => (a.date === b.date ? b.heure.localeCompare(a.heure) : a.date < b.date ? 1 : -1));
  const stats = clientSummary(reservations, current.id, todayISO());

  function bodyHtml() {
    return `
      <div class="section-label">Coordonnées</div>
      <dl class="dl">
        <dt>Téléphone</dt><dd>${esc(current.telephone || '—')}</dd>
        <dt>Email</dt><dd>${esc(current.email || '—')}</dd>
        <dt>Client depuis</dt><dd>${esc(fmtDateNumeric(current.creeLe))}</dd>
      </dl>

      <div class="stat-grid" style="margin:14px 0 4px">
        <div class="stat"><div class="stat-value">${fmtNum(stats.visites)}</div><div class="stat-label">Visites honorées</div></div>
        <div class="stat"><div class="stat-value">${fmtNum(stats.couverts)}</div><div class="stat-label">Couverts cumulés</div></div>
        <div class="stat"><div class="stat-value">${fmtNum(stats.noShow)}</div><div class="stat-label">No-shows</div></div>
        <div class="stat"><div class="stat-value">${stats.derniere ? esc(fmtDateMedium(stats.derniere)) : '—'}</div><div class="stat-label">Dernière visite</div></div>
      </div>

      <div class="section-label">Préférences et allergies</div>
      <form id="client-form" novalidate>
        <div class="form-grid">
          <div class="field">
            <label for="c-tel">Téléphone</label>
            <input id="c-tel" class="input" type="tel" value="${esc(current.telephone || '')}" autocomplete="off">
          </div>
          <div class="field">
            <label for="c-email">Email</label>
            <input id="c-email" class="input" type="email" value="${esc(current.email || '')}" autocomplete="off">
          </div>
          <div class="field full">
            <label for="c-prefs">Préférences</label>
            <input id="c-prefs" class="input" type="text" value="${esc(current.preferences || '')}" placeholder="Table calme, banquette…">
          </div>
          <div class="field full">
            <label for="c-allergies">Allergies</label>
            <input id="c-allergies" class="input" type="text" value="${esc(current.allergies || '')}" placeholder="Fruits à coque, gluten…">
          </div>
        </div>
        <p class="field-error" id="client-form-error" role="alert" hidden></p>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary">Enregistrer la fiche</button>
        </div>
      </form>

      <div class="section-label">Historique des réservations (${fmtNum(history.length)})</div>
      <ul class="hist">
        ${history.slice(0, 14).map((r) => `<li>
          <span class="cell-date">${esc(fmtDateMedium(r.date))}<span class="cell-sub">${esc(r.heure)}</span></span>
          <span>${fmtNum(r.couverts)} couv.${r.tableId ? ` · ${esc(r.tableId)}` : ''}</span>
          ${statutBadge(r.statut)}
        </li>`).join('') || '<li class="t-mut">Aucune réservation enregistrée</li>'}
      </ul>
      ${history.length > 14 ? `<p class="t-mut t-small" style="margin-top:8px">14 plus récentes affichées sur ${fmtNum(history.length)}.</p>` : ''}`;
  }

  function paint() {
    updateDrawer({
      title: `${current.prenom} ${current.nom}`,
      subtitle: `${fmtNum(stats.visites)} visite${stats.visites > 1 ? 's' : ''} · ${current.telephone || 'sans téléphone'}`,
      body: bodyHtml(),
      footer: '<button type="button" class="btn btn-ghost" data-close-panel>Fermer</button>'
        + '<a class="btn" href="#/reservations?q=' + encodeURIComponent(current.nom) + '">Voir ses réservations</a>',
    });
    wire();
  }

  function wire() {
    const root = document.getElementById('drawer-root');
    if (!root) return;
    root.querySelector('[data-close-panel]')?.addEventListener('click', () => closeDrawer());
    const form = root.querySelector('#client-form');
    form?.addEventListener('submit', async (event) => {
      event.preventDefault();
      const errorEl = root.querySelector('#client-form-error');
      const tel = root.querySelector('#c-tel').value.trim();
      const email = root.querySelector('#c-email').value.trim();
      if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
        errorEl.textContent = 'Adresse email invalide.';
        errorEl.hidden = false;
        return;
      }
      if (tel && tel.replace(/\D/g, '').length < 9) {
        errorEl.textContent = 'Numéro de téléphone trop court.';
        errorEl.hidden = false;
        return;
      }
      const updated = await store.write('clients', {
        ...current,
        telephone: tel,
        email,
        preferences: root.querySelector('#c-prefs').value.trim(),
        allergies: root.querySelector('#c-allergies').value.trim(),
        majLe: new Date().toISOString(),
      });
      current = updated;
      showToast('Fiche client enregistrée');
      paint();
      if (onChanged) await onChanged();
    });
  }

  openDrawer({
    title: `${current.prenom} ${current.nom}`,
    subtitle: `${fmtNum(stats.visites)} visite${stats.visites > 1 ? 's' : ''} · ${current.telephone || 'sans téléphone'}`,
    body: bodyHtml(),
    footer: '<button type="button" class="btn btn-ghost" data-close-panel>Fermer</button>'
      + '<a class="btn" href="#/reservations?q=' + encodeURIComponent(current.nom) + '">Voir ses réservations</a>',
    trigger,
  });
  wire();
}
