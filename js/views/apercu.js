// Écran 1 — Aperçu du jour.
// Volontairement 4 indicateurs : la page doit respirer.

import * as store from '../store.js';
import {
  dayCoverage, dayRevenue, nextArrival, todayArrivals, freeSlots, isMidi,
} from '../metrics.js';
import {
  esc, fmtDateLong, fmtEuro, fmtNum, isoAddDays, isoLocal, minutesOf, todayISO,
} from '../utils.js';
import { statutBadge, emptyState, showToast } from '../ui.js';
import { applyAction, allowedActions } from '../actions.js';
import { openResaDrawer } from '../resa-drawer.js';

export const meta = {
  title: 'Aperçu',
  sub: () => `Aujourd'hui, ${fmtDateLong(todayISO())}`,
};

function delayLabel(resa, nowMin) {
  if (resa.arriveLe) return { text: 'sur place', tone: 'ok' };
  if (resa.statut === 'attente') return { text: 'à confirmer', tone: 'warn' };
  const late = nowMin - minutesOf(resa.heure);
  if (late > 5) return { text: `retard ${late} min`, tone: 'warn' };
  return { text: '', tone: '' };
}

function minutesText(minutes) {
  if (minutes <= 0) return 'maintenant';
  if (minutes < 60) return `dans ${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `dans ${h} h ${String(m).padStart(2, '0')}` : `dans ${h} h`;
}

/** Prochain service qui a encore de la place, à partir de maintenant. */
function nextServiceWithSlots(restaurant, reservations, now) {
  const today = isoLocal(now);
  const nowMin = now.getHours() * 60 + now.getMinutes();
  const candidates = [];
  if ((restaurant.creneauxMidi || []).some((h) => minutesOf(h) >= nowMin)) candidates.push({ dateISO: today, service: 'midi' });
  if ((restaurant.creneauxSoir || []).some((h) => minutesOf(h) >= nowMin)) candidates.push({ dateISO: today, service: 'soir' });
  candidates.push({ dateISO: isoAddDays(today, 1), service: 'midi' });
  candidates.push({ dateISO: isoAddDays(today, 1), service: 'soir' });
  for (const candidate of candidates) {
    let slots = freeSlots(restaurant, reservations, candidate.dateISO, candidate.service, 2);
    if (candidate.dateISO === today) {
      slots = slots.filter((slot) => minutesOf(slot.heure) >= nowMin);
    }
    if (slots.length) return { ...candidate, slots };
  }
  return null;
}

export async function render(ctx) {
  const [reservations, clients, restaurant] = await Promise.all([
    store.list('reservations'),
    store.list('clients'),
    store.getRestaurant(),
  ]);
  const today = todayISO();
  const now = new Date();
  const nowMin = now.getHours() * 60 + now.getMinutes();

  const coverage = dayCoverage(reservations, today, restaurant);
  const revenue = dayRevenue(reservations, today, restaurant.ticketMoyen);
  const next = nextArrival(reservations, now, today);
  const arrivals = todayArrivals(reservations, today);
  const nextSlots = nextServiceWithSlots(restaurant, reservations, now);
  const todayAll = reservations.filter((r) => r.date === today);
  const counts = {
    total: todayAll.length,
    attente: todayAll.filter((r) => r.statut === 'attente').length,
    noShow: todayAll.filter((r) => r.statut === 'no_show').length,
    annulee: todayAll.filter((r) => r.statut === 'annulee').length,
    arrivees: todayAll.filter((r) => r.arriveLe).length,
    terminees: todayAll.filter((r) => r.statut === 'terminee').length,
  };
  const pct = Math.round(coverage.taux * 100);

  const kpis = `
    <div class="kpis">
      <div class="kpi">
        <div class="kpi-label">Couverts confirmés</div>
        <div class="kpi-value" data-testid="kpi-couverts" data-value="${coverage.total}">${fmtNum(coverage.total)} <small>/ ${fmtNum(coverage.capacite)}</small></div>
        <div class="kpi-sub">Midi <strong>${fmtNum(coverage.midi)}</strong> · Soir <strong>${fmtNum(coverage.soir)}</strong>${
          coverage.couvertsAttente ? ` · +${fmtNum(coverage.couvertsAttente)} en attente` : ''
        }</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Taux de remplissage</div>
        <div class="kpi-value" data-testid="kpi-remplissage" data-value="${pct}">${pct} %</div>
        <div class="kpi-sub">${fmtNum(counts.total)} réservations · ${fmtNum(coverage.capacite)} places sur deux services</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Prochaine arrivée</div>
        <div class="kpi-value" data-testid="kpi-prochaine" data-value="${next ? esc(next.resa.heure) : ''}">${
          next ? esc(next.resa.heure) : '—'
        }</div>
        <div class="kpi-sub">${
          next
            ? `${minutesText(next.minutes).replace('dans', 'dans')} · ${fmtNum(next.resa.couverts)} couverts`
            : 'Aucune arrivée à venir aujourd’hui'
        }</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">CA encaissé estimé</div>
        <div class="kpi-value" data-testid="kpi-ca" data-value="${revenue.montant.toFixed(2)}">${esc(fmtEuro(revenue.montant))}</div>
        <div class="kpi-sub">${fmtNum(revenue.couverts)} couverts terminés · ticket moyen ${esc(fmtEuro(restaurant.ticketMoyen))}</div>
      </div>
    </div>`;

  const arrivalRows = arrivals.map((r) => {
    const client = clients.find((c) => c.id === r.clientId);
    const name = client ? `${client.prenom} ${client.nom}` : 'Client inconnu';
    const delay = delayLabel(r, nowMin);
    const actions = allowedActions(r, today);
    // Une demande en attente se confirme ; une réservation confirmée se pointe.
    const quick = r.statut === 'attente'
      ? actions.find((a) => a.key === 'confirmer')
      : (actions.find((a) => a.key === 'arriver') || actions.find((a) => a.key === 'confirmer'));
    return `<tr data-id="${esc(r.id)}" data-statut="${esc(r.statut)}">
      <td class="cell-date"><strong>${esc(r.heure)}</strong>${
        delay.text ? `<span class="cell-sub ${delay.tone === 'warn' ? '' : 't-mut'}">${esc(delay.text)}</span>` : ''
      }</td>
      <td><button type="button" class="row-open" data-open="${esc(r.id)}">${esc(name)}</button>
        <span class="cell-sub">${esc(r.source === 'en_ligne' ? 'En ligne' : r.source === 'telephone' ? 'Téléphone' : 'Sur place')}</span></td>
      <td class="num">${fmtNum(r.couverts)}</td>
      <td>${r.tableId ? esc(r.tableId) : '<span class="t-mut">—</span>'}</td>
      <td>${statutBadge(r.statut)}${r.arriveLe ? ' <span class="chip">Arrivé</span>' : ''}</td>
      <td class="num">${
        quick ? `<button type="button" class="btn btn-sm ${quick.key === 'arriver' ? 'btn-primary' : ''}" data-act="${esc(quick.key)}" data-id="${esc(r.id)}">${esc(quick.label)}</button>` : ''
      }</td>
    </tr>`;
  }).join('');

  const slotsHtml = nextSlots
    ? `<ul class="slot-list">
        ${nextSlots.slots.slice(0, 5).map((slot) => `
          <li>
            <span class="cell-date">${esc(slot.heure)}</span>
            <span class="t-mut t-small">reste ${fmtNum(slot.remaining)} place${slot.remaining > 1 ? 's' : ''}</span>
          </li>`).join('')}
      </ul>`
    : `<p class="t-mut t-small">Aucun créneau libre identifié sur les prochains services.</p>`;

  const serviceLabel = nextSlots
    ? `${nextSlots.service === 'midi' ? 'Service du midi' : 'Service du soir'} — ${nextSlots.dateISO === today ? 'aujourd’hui' : esc(fmtDateLong(nextSlots.dateISO))}`
    : '';

  ctx.el.innerHTML = `
    ${kpis}
    <div class="split" style="margin-top:16px">
      <section class="card" aria-labelledby="arrivals-title">
        <header class="card-head">
          <div>
            <h2 class="card-title" id="arrivals-title">Arrivées à venir aujourd’hui</h2>
            <p class="card-sub">Réservations confirmées ou en attente, triées par heure</p>
          </div>
          <span class="chip">${fmtNum(arrivals.length)} attendue${arrivals.length > 1 ? 's' : ''}</span>
        </header>
        ${arrivals.length ? `
        <div class="table-scroll">
          <table class="data" data-testid="arrivals-table">
            <thead>
              <tr>
                <th scope="col">Heure</th>
                <th scope="col">Client</th>
                <th scope="col" class="num">Couverts</th>
                <th scope="col">Table</th>
                <th scope="col">Statut</th>
                <th scope="col" class="num"><span class="sr-only">Action rapide</span></th>
              </tr>
            </thead>
            <tbody>${arrivalRows}</tbody>
          </table>
        </div>` : emptyState({
          title: 'Aucune arrivée en attente',
          text: 'Toutes les réservations du jour sont pointées ou closes.',
          icon: '✓',
        })}
        <footer class="card-foot">
          <a class="btn btn-sm" href="#/reservations?filtre=aujourdhui">Voir les réservations du jour</a>
          <span class="t-mut">${fmtNum(counts.terminees)} terminée${counts.terminees > 1 ? 's' : ''} · ${fmtNum(counts.noShow)} no-show · ${fmtNum(counts.annulee)} annulée${counts.annulee > 1 ? 's' : ''}</span>
        </footer>
      </section>

      <div class="grid">
        <section class="card" aria-labelledby="slots-title">
          <header class="card-head">
            <h2 class="card-title" id="slots-title">Prochains créneaux libres</h2>
          </header>
          <div class="card-body">
            ${slotsHtml}
          </div>
          ${serviceLabel ? `<footer class="card-foot"><span class="t-mut">${serviceLabel}</span></footer>` : ''}
        </section>

        <section class="card" aria-labelledby="day-title">
          <header class="card-head">
            <h2 class="card-title" id="day-title">Le jour en un coup d’œil</h2>
          </header>
          <div class="card-body">
            <div class="stat-grid">
              <div class="stat">
                <div class="stat-value" data-testid="day-reservations">${fmtNum(counts.total)}</div>
                <div class="stat-label">Réservations aujourd’hui</div>
              </div>
              <div class="stat">
                <div class="stat-value">${fmtNum(counts.attente)}</div>
                <div class="stat-label">En attente de confirmation</div>
              </div>
              <div class="stat">
                <div class="stat-value">${fmtNum(counts.arrivees)}</div>
                <div class="stat-label">Arrivées pointées</div>
              </div>
              <div class="stat">
                <div class="stat-value">${fmtNum(counts.noShow + counts.annulee)}</div>
                <div class="stat-label">No-show + annulations</div>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>`;

  // Actions rapides + ouverture du panneau de détail.
  ctx.el.addEventListener('click', async (event) => {
    const actionBtn = event.target.closest('[data-act]');
    if (actionBtn) {
      actionBtn.disabled = true;
      try {
        await applyAction(actionBtn.dataset.id, actionBtn.dataset.act);
        showToast(actionBtn.dataset.act === 'arriver' ? 'Arrivée enregistrée' : 'Réservation confirmée');
        await ctx.refresh();
      } catch (err) {
        console.error(err);
        showToast(err.message || 'Action impossible', 'error');
        actionBtn.disabled = false;
      }
      return;
    }
    const openBtn = event.target.closest('[data-open]');
    if (openBtn) {
      const resa = reservations.find((r) => r.id === openBtn.dataset.open);
      if (!resa) return;
      await openResaDrawer({
        resa,
        trigger: openBtn,
        onChanged: async () => {
          await ctx.refresh();
        },
      });
    }
  });
}
