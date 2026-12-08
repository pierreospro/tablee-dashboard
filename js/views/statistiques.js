// Écran 5 — Statistiques : séries calculées uniquement depuis les
// réservations du jeu de démonstration. Graphique en SVG natif, sans librairie.

import * as store from '../store.js';
import {
  dailyCovers, noShowStats, periodCovers, sourceBreakdown, isCounted,
} from '../metrics.js';
import {
  esc, fmtDateMedium, fmtDec, fmtNum, fmtPct, isoAddDays, todayISO,
} from '../utils.js';
import { SOURCE_LABELS } from '../ui.js';

export const meta = {
  title: 'Statistiques',
  sub: () => '30 derniers jours',
};

function chartSvg(days) {
  const W = 780;
  const H = 250;
  const pad = { l: 40, r: 10, t: 12, b: 28 };
  const innerW = W - pad.l - pad.r;
  const innerH = H - pad.t - pad.b;
  const max = Math.max(10, ...days.map((d) => d.couverts));
  const top = Math.ceil(max / 10) * 10;
  const step = innerW / days.length;
  const bw = Math.max(3, Math.min(20, step - 3));
  const yOf = (v) => pad.t + innerH * (1 - v / top);
  const ticks = [0, 0.5, 1].map((f) => Math.round(top * f));
  const lastIndex = days.length - 1;

  const grid = ticks.map((tick) => `
    <line x1="${pad.l}" x2="${W - pad.r}" y1="${yOf(tick).toFixed(1)}" y2="${yOf(tick).toFixed(1)}" stroke="#e8e5dd" stroke-width="1"/>
    <text x="${pad.l - 8}" y="${(yOf(tick) + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="#626966">${tick}</text>`).join('');

  const bars = days.map((d, i) => {
    const x = pad.l + i * step + (step - bw) / 2;
    const h = Math.max(1, innerH * (d.couverts / top));
    const y = pad.t + innerH - h;
    const isLast = i === lastIndex;
    const label = `${fmtDateMedium(d.date)} : ${d.couverts} couverts`;
    return `<g>
      <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="2"
        fill="${isLast ? '#0a4a3a' : '#0d5b48'}" opacity="${isLast ? 1 : 0.82}">
        <title>${esc(label)}</title>
      </rect>
      <rect x="${(pad.l + i * step).toFixed(1)}" y="${pad.t}" width="${step.toFixed(1)}" height="${innerH}" fill="transparent">
        <title>${esc(label)}</title>
      </rect>
    </g>`;
  }).join('');

  const xLabels = days.map((d, i) => {
    if (i % 5 !== 0 && i !== lastIndex) return '';
    const [, mm, dd] = d.date.split('-');
    return `<text x="${(pad.l + i * step + step / 2).toFixed(1)}" y="${H - 9}" text-anchor="middle" font-size="10" fill="#626966">${dd}/${mm}</text>`;
  }).join('');

  return `<svg viewBox="0 0 ${W} ${H}" role="img"
      aria-label="Couverts par jour sur les 30 derniers jours, du ${esc(fmtDateMedium(days[0].date))} au ${esc(fmtDateMedium(days[lastIndex].date))}">
      ${grid}
      ${bars}
      ${xLabels}
      <line x1="${pad.l}" x2="${W - pad.r}" y1="${pad.t + innerH}" y2="${pad.t + innerH}" stroke="#d8d4ca" stroke-width="1"/>
    </svg>`;
}

function deltaHtml(current, previous) {
  if (!previous) return '<span class="delta flat">—</span>';
  const diff = ((current - previous) / previous) * 100;
  const cls = diff > 0.5 ? 'up' : diff < -0.5 ? 'down' : 'flat';
  const arrow = diff > 0.5 ? '▲' : diff < -0.5 ? '▼' : '=';
  return `<span class="delta ${cls}">${arrow} ${fmtDec(Math.abs(diff))} %</span>`;
}

export async function render(ctx) {
  const [reservations, restaurant] = await Promise.all([
    store.list('reservations'),
    store.getRestaurant(),
  ]);
  const today = todayISO();
  const last30 = dailyCovers(reservations, today, 30);
  const last7 = periodCovers(reservations, isoAddDays(today, -7), isoAddDays(today, -1));
  const prev7 = periodCovers(reservations, isoAddDays(today, -14), isoAddDays(today, -8));
  const sources = sourceBreakdown(reservations, isoAddDays(today, -30), isoAddDays(today, -1));
  const noShow = noShowStats(reservations, isoAddDays(today, -60), isoAddDays(today, -1), today);
  const total30 = last30.reduce((sum, d) => sum + d.couverts, 0);
  const best = last30.reduce((acc, d) => (d.couverts > acc.couverts ? d : acc), last30[0]);
  const moyenne = total30 / last30.length;
  const fenetre30 = reservations.filter((r) => r.date >= isoAddDays(today, -30) && r.date <= isoAddDays(today, -1));
  const annulees30 = fenetre30.filter((r) => r.statut === 'annulee').length;
  const tauxAnnulation = fenetre30.length ? (annulees30 / fenetre30.length) * 100 : 0;

  ctx.el.innerHTML = `
    <div class="kpis">
      <div class="kpi">
        <div class="kpi-label">Couverts · 7 derniers jours</div>
        <div class="kpi-value" data-testid="stat-7j" data-value="${last7.couverts}">${fmtNum(last7.couverts)}</div>
        <div class="kpi-sub">${deltaHtml(last7.couverts, prev7.couverts)} vs ${fmtNum(prev7.couverts)} les 7 jours précédents</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Taux de no-show</div>
        <div class="kpi-value" data-testid="stat-noshow" data-value="${(noShow.taux * 100).toFixed(1)}">${fmtPct(noShow.taux * 100, 1)}</div>
        <div class="kpi-sub">${fmtNum(noShow.noShow)} no-shows sur ${fmtNum(noShow.total)} réservations dues · ${fmtNum(noShow.couvertsPerdus)} couverts perdus</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Moyenne par jour</div>
        <div class="kpi-value">${fmtDec(moyenne)} <small>couverts</small></div>
        <div class="kpi-sub">sur 30 jours · meilleur jour : ${esc(fmtDateMedium(best.date))} (${fmtNum(best.couverts)})</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Taux d’annulation</div>
        <div class="kpi-value" data-testid="stat-annulation" data-value="${tauxAnnulation.toFixed(1)}">${fmtPct(tauxAnnulation, 1)}</div>
        <div class="kpi-sub">${fmtNum(annulees30)} annulations sur ${fmtNum(fenetre30.length)} réservations · 30 derniers jours</div>
      </div>
    </div>

    <section class="card" style="margin-top:16px" aria-labelledby="chart-title">
      <header class="card-head">
        <div>
          <h2 class="card-title" id="chart-title">Couverts par jour</h2>
          <p class="card-sub">30 derniers jours, réservations confirmées et terminées</p>
        </div>
        <span class="chip">${fmtNum(total30)} couverts au total</span>
      </header>
      <div class="card-body">
        <div class="chart-wrap" data-testid="chart-30j">${chartSvg(last30)}</div>
        <div class="chart-legend"><span><i></i>Couverts confirmés</span><span>Survolez une barre pour le détail du jour</span></div>
      </div>
    </section>

    <div class="split" style="margin-top:16px">
      <section class="card" aria-labelledby="sources-title">
        <header class="card-head">
          <h2 class="card-title" id="sources-title">Origine des réservations</h2>
          <span class="chip">30 derniers jours</span>
        </header>
        <div class="card-body">
          <div class="bars">
            ${sources.parts.map((part) => `
              <div class="bar-row">
                <span>${esc(SOURCE_LABELS[part.source] || part.source)}</span>
                <span class="bar-track"><span class="bar-fill" style="width:${(part.part * 100).toFixed(1)}%"></span></span>
                <span class="bar-val">${fmtNum(part.nb)} · ${fmtPct(part.part * 100)}</span>
              </div>`).join('')}
          </div>
          <p class="t-mut t-small" style="margin-top:12px">${fmtNum(sources.total)} réservations hors annulations. Aucune commission n’est prélevée, quelle que soit l’origine.</p>
        </div>
      </section>

      <section class="card" aria-labelledby="compare-title">
        <header class="card-head">
          <h2 class="card-title" id="compare-title">Semaine contre semaine</h2>
        </header>
        <div class="card-body">
          <div class="stat-grid">
            <div class="stat">
              <div class="stat-value">${fmtNum(last7.couverts)}</div>
              <div class="stat-label">7 derniers jours</div>
            </div>
            <div class="stat">
              <div class="stat-value">${fmtNum(prev7.couverts)}</div>
              <div class="stat-label">7 jours précédents</div>
            </div>
          </div>
          <p style="margin-top:12px">${deltaHtml(last7.couverts, prev7.couverts)}
            <span class="t-mut t-small">sur les couverts · ${fmtNum(last7.reservations)} réservations contre ${fmtNum(prev7.reservations)}</span></p>
          <p class="t-mut t-small" style="margin-top:10px">Capacité de référence : ${fmtNum(restaurant.capacite)} places, ticket moyen ${esc(String(restaurant.ticketMoyen).replace('.', ','))} €.</p>
        </div>
      </section>
    </div>

    <section class="card" style="margin-top:16px" aria-labelledby="detail-title">
      <header class="card-head">
        <h2 class="card-title" id="detail-title">Détail jour par jour</h2>
        <span class="chip">30 jours</span>
      </header>
      <div class="table-scroll">
        <table class="data" data-testid="stats-table">
          <thead><tr><th scope="col">Jour</th><th scope="col" class="num">Couverts</th><th scope="col" class="num">Réservations</th><th scope="col" class="num">No-shows</th><th scope="col" class="num">Remplissage</th></tr></thead>
          <tbody>
            ${last30.slice().reverse().map((d) => {
              const taux = restaurant.capacite ? (d.couverts / (restaurant.capacite * 2)) * 100 : 0;
              return `<tr><td class="nowrap">${esc(fmtDateMedium(d.date))}</td>
                <td class="num">${fmtNum(d.couverts)}</td>
                <td class="num">${fmtNum(d.reservations)}</td>
                <td class="num">${d.noShow ? fmtNum(d.noShow) : '0'}</td>
                <td class="num">${fmtPct(taux)}</td></tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
      <footer class="card-foot">
        <span class="t-mut">Tous les chiffres sont recalculés depuis les ${fmtNum(reservations.length)} réservations de la démonstration.</span>
      </footer>
    </section>`;
}
