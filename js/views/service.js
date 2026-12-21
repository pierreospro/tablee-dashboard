// Écran 3 — Service / plan de salle : timeline des tables pour un service
// donné (midi ou soir), avec l'affectation et les couverts par créneau.

import * as store from '../store.js';
import { isCounted, serviceOf } from '../metrics.js';
import {
  esc, fmtDateLong, fmtNum, minutesOf, todayISO, weekdayIndex,
} from '../utils.js';
import { emptyState } from '../ui.js';
import { openResaDrawer } from '../resa-drawer.js';

export const meta = {
  title: 'Service',
  sub: () => 'Occupation des tables par service',
};

function shortName(client) {
  if (!client) return '?';
  return `${client.prenom} ${client.nom.charAt(0).toUpperCase()}.`;
}

function blockHtml(item, span, clientsById) {
  const r = item.r;
  const client = clientsById.get(r.clientId);
  const label = `${shortName(client)} — ${r.heure}, ${r.couverts} couverts (${r.statut})`;
  return `<button type="button" class="tl-block is-${esc(r.statut)}" data-open="${esc(r.id)}"
      style="grid-column: span ${span}" title="${esc(label)}"
      aria-label="Ouvrir ${esc(label)}">
      <span class="who">${esc(shortName(client))}</span>
      <span class="cov">${esc(r.heure)} · ${fmtNum(r.couverts)} couv.</span>
    </button>`;
}

export async function render(ctx) {
  const [reservations, clients, restaurant, tables] = await Promise.all([
    store.list('reservations'),
    store.list('clients'),
    store.getRestaurant(),
    store.list('tables'),
  ]);
  const clientsById = new Map(clients.map((c) => [c.id, c]));
  const today = todayISO();
  const p = ctx.params || {};
  const nowMin = new Date().getHours() * 60 + new Date().getMinutes();
  const date = /^\d{4}-\d{2}-\d{2}$/.test(p.date || '') ? p.date : today;
  const service = p.service === 'soir' ? 'soir' : p.service === 'midi' ? 'midi' : (nowMin < 15 * 60 ? 'midi' : 'soir');
  const slots = (service === 'midi' ? restaurant.creneauxMidi : restaurant.creneauxSoir) || [];
  const slotMins = slots.map(minutesOf);
  const dur = Number(restaurant.dureeServiceMin) || 90;
  const capacite = Number(service === 'midi' ? restaurant.capaciteMidi : restaurant.capaciteSoir) || 0;

  const dayResas = reservations
    .filter((r) => r.date === date && serviceOf(r.heure) === service)
    .sort((a, b) => minutesOf(a.heure) - minutesOf(b.heure));
  const counted = dayResas.filter(isCounted);
  const couverts = counted.reduce((sum, r) => sum + r.couverts, 0);
  const tablesOccupees = new Set(counted.map((r) => r.tableId).filter(Boolean)).size;
  const nonAffectees = dayResas.filter((r) => !r.tableId);

  function cellsForTable(table) {
    const items = dayResas
      .filter((r) => r.tableId === table.id)
      .map((r) => ({ r, start: minutesOf(r.heure), end: minutesOf(r.heure) + dur }))
      .sort((a, b) => a.start - b.start);
    const cells = [];
    let covered = -1;
    for (let i = 0; i < slots.length; i += 1) {
      if (i <= covered) continue;
      const hit = items.find((x) => x.start <= slotMins[i] && slotMins[i] < x.end);
      if (!hit) {
        cells.push('<div class="tl-cell"></div>');
        continue;
      }
      let end = i;
      while (end + 1 < slots.length && slotMins[end + 1] < hit.end) end += 1;
      covered = end;
      cells.push(blockHtml(hit, end - i + 1, clientsById));
    }
    return cells.join('');
  }

  const sumCells = slots.map((heure) => {
    const start = minutesOf(heure);
    const used = counted
      .filter((r) => {
        const rStart = minutesOf(r.heure);
        return rStart <= start && start < rStart + dur;
      })
      .reduce((sum, r) => sum + r.couverts, 0);
    return `<div class="tl-cell ${used >= capacite ? 'is-full' : ''}" title="${used} couverts à ${esc(heure)}">${used || ''}</div>`;
  }).join('');

  const columns = `style="grid-template-columns: 96px repeat(${slots.length}, minmax(44px, 1fr))"`;
  const minWidth = 96 + slots.length * 46;

  ctx.el.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <div class="field" style="max-width:210px">
          <label for="svc-date">Journée</label>
          <input id="svc-date" type="date" value="${esc(date)}">
        </div>
        <div class="segmented" role="group" aria-label="Service">
          <button type="button" data-service="midi" aria-pressed="${service === 'midi'}">Midi</button>
          <button type="button" data-service="soir" aria-pressed="${service === 'soir'}">Soir</button>
        </div>
      </div>
      <div class="toolbar-group">
        <span class="chip">${fmtNum(couverts)} couverts confirmés</span>
        <span class="chip">${fmtNum(tablesOccupees)}/${fmtNum(tables.length)} tables</span>
        <span class="chip${couversOver(couverts, capacite) ? ' chip-warn' : ''}">capacité ${fmtNum(capacite)}</span>
      </div>
    </div>

    <p class="result-line">${esc(fmtDateLong(date))} · service du ${service} · ${
      capacite ? `${Math.round((couverts / capacite) * 100)} % de remplissage` : 'capacité non définie'
    }</p>

    <section class="card">
      <div class="tl-wrap">
        <div class="tl" style="min-width:${minWidth}px">
          <div class="tl-row tl-head" ${columns}>
            <div class="tl-lab">Table</div>
            ${slots.map((h) => `<div class="tl-slot-h">${esc(h)}</div>`).join('')}
          </div>
          ${tables.map((table) => `
            <div class="tl-row" ${columns}>
              <div class="tl-lab">${esc(table.nom)}<small>${fmtNum(table.places)} pl. · ${esc(table.zone)}</small></div>
              ${cellsForTable(table)}
            </div>`).join('')}
          <div class="tl-row tl-sum" ${columns}>
            <div class="tl-lab">Couverts</div>
            ${sumCells}
          </div>
        </div>
      </div>
      <footer class="card-foot">
        <span class="t-mut">Chaque bloc correspond à une réservation : cliquez pour ouvrir le détail.</span>
        <span class="chip">Confirmée</span><span class="chip chip-warn">En attente</span>
        <span class="chip">Terminée</span><span class="chip">No-show</span><span class="chip">Annulée</span>
      </footer>
    </section>

    ${nonAffectees.length ? `<section class="card" style="margin-top:16px">
      <header class="card-head"><h2 class="card-title">Réservations sans table</h2></header>
      <div class="card-body">
        <ul class="hist">${nonAffectees.map((r) => `<li>
          <span class="cell-date">${esc(r.heure)}</span>
          <span>${esc(shortName(clientsById.get(r.clientId)))} · ${fmtNum(r.couverts)} couv.</span>
          <span class="chip">${esc(r.statut)}</span></li>`).join('')}</ul>
      </div>
    </section>` : ''}

    ${dayResas.length ? '' : `<section class="card" style="margin-top:16px">${emptyState({
      title: 'Aucune réservation sur ce service',
      text: 'Choisissez une autre journée ou l’autre service pour voir le plan de salle.',
      icon: '◻',
    })}</section>`}`;

  ctx.el.querySelector('#svc-date').addEventListener('change', (event) => {
    const value = event.target.value;
    if (!value) return;
    ctx.navigate(`#/service?date=${value}&service=${service}`);
  });

  ctx.el.querySelector('.segmented').addEventListener('click', (event) => {
    const btn = event.target.closest('[data-service]');
    if (!btn || btn.dataset.service === service) return;
    ctx.navigate(`#/service?date=${date}&service=${btn.dataset.service}`);
  });

  ctx.el.addEventListener('click', async (event) => {
    const trigger = event.target.closest('[data-open]');
    if (!trigger) return;
    const resa = dayResas.find((r) => r.id === trigger.dataset.open);
    if (!resa) return;
    await openResaDrawer({
      resa,
      trigger,
      onChanged: () => ctx.refresh(),
    });
  });
}

function couversOver(couverts, capacite) {
  return capacite > 0 && couverts > capacite;
}
