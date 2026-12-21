// Écran — Plan de salle : plan visuel des salles (Terrasse / Intérieur),
// tables numérotées, capacités 2 / 4 / 6, capacité totale recalculée depuis les
// tables, et enregistrement du plan (store.getPlan / store.savePlan).
//
// Le plan est un document local (localStorage) : il survit au rechargement et
// à la régénération quotidienne du jeu de démonstration. En mode édition, deux
// gestes seulement : changer la capacité d'une table (2, 4 ou 6 places) et
// échanger la place de deux tables sur le plan. Tout le reste est recalculé.

import * as store from '../store.js';
import { esc, fmtDateTime, fmtDec, fmtNum } from '../utils.js';
import { confirmDialog, emptyState, showToast } from '../ui.js';

export const meta = {
  title: 'Plan de salle',
  sub: () => 'Salles, tables et capacité',
};

const CAPACITES = [2, 4, 6];
const FORME = { 2: 'ronde', 4: 'carrée', 6: 'rectangulaire' };

/** Numéro d'ordre d'une table, pour trier « T2 » avant « T10 ». */
function tableNumber(table) {
  const n = Number(String(table.nom ?? table.id).replace(/\D+/g, ''));
  return Number.isFinite(n) ? n : 0;
}

/** Capacité totale, nombre de tables et détail par capacité d'une salle. */
function statsOf(salle) {
  const counts = { 2: 0, 4: 0, 6: 0 };
  salle.tables.forEach((t) => {
    counts[t.places] = (counts[t.places] || 0) + 1;
  });
  const total = salle.tables.reduce((sum, t) => sum + Number(t.places || 0), 0);
  const tables = salle.tables.length;
  return {
    counts,
    total,
    tables,
    moyenne: tables ? total / tables : 0,
    detail: CAPACITES.map((places) => ({
      places,
      tables: counts[places] || 0,
      seats: (counts[places] || 0) * places,
    })),
  };
}

export async function render(ctx) {
  const plan = await store.getPlan();
  if (!plan.salles.length) {
    ctx.el.innerHTML = emptyState({
      title: 'Aucun plan de salle',
      text: 'Le modèle de plan (data/seed.json) n’a pas pu être chargé : ouvrez la démo via un serveur HTTP.',
      icon: '◻',
    });
    return;
  }

  // ── État de l'écran ─────────────────────────────────────────────────────
  let salleActive = plan.salleActive || plan.salles[0].id;
  let draft = structuredClone(plan.salles); // copie éditable, non enregistrée
  let updatedAt = plan.updatedAt;
  let editing = false;
  let selected = null; // id de la table sélectionnée pour un échange de place
  let dirty = false;

  const q = (selector) => ctx.el.querySelector(selector);
  const currentSalle = () => draft.find((s) => s.id === salleActive) || draft[0];

  ctx.el.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <div class="segmented" role="group" aria-label="Choisir la salle" id="plan-rooms">
          ${plan.salles.map((salle) => `<button type="button" data-salle="${esc(salle.id)}" aria-pressed="${salle.id === salleActive}">${esc(salle.nom)}</button>`).join('')}
        </div>
      </div>
      <div class="toolbar-group" id="plan-chips"></div>
    </div>

    <div class="kpis" id="plan-kpis" aria-live="polite"></div>

    <div class="plan-layout">
      <section class="card" aria-labelledby="plan-title">
        <header class="card-head">
          <div>
            <h2 class="card-title" id="plan-title">Plan</h2>
            <p class="card-sub" id="plan-sub"></p>
          </div>
          <span class="chip plan-mode-chip" id="plan-mode-chip" hidden>Mode édition</span>
        </header>
        <div class="card-body">
          <div class="plan" id="plan-canvas" role="group"></div>
          <p class="plan-legend" aria-hidden="true">
            <span><i class="shape is-2"></i>ronde · 2 places</span>
            <span><i class="shape is-4"></i>carrée · 4 places</span>
            <span><i class="shape is-6"></i>rectangle · 6 places</span>
          </p>
          <p class="hint" id="plan-hint"></p>
        </div>
      </section>

      <section class="card" aria-labelledby="plan-detail-title">
        <header class="card-head">
          <div>
            <h2 class="card-title" id="plan-detail-title">Tables de la salle</h2>
            <p class="card-sub" id="plan-detail-sub"></p>
          </div>
        </header>
        <div class="card-body" id="plan-detail"></div>
      </section>
    </div>

    <section class="card" style="margin-top:16px" aria-labelledby="plan-recap-title">
      <header class="card-head">
        <div>
          <h2 class="card-title" id="plan-recap-title">Répartition par capacité</h2>
          <p class="card-sub" id="plan-recap-sub"></p>
        </div>
      </header>
      <div class="card-body tight" id="plan-recap"></div>
    </section>

    <div class="plan-foot">
      <div class="plan-status" id="plan-status" role="status" aria-live="polite"></div>
      <div class="plan-foot-actions" id="plan-actions"></div>
    </div>`;

  // ── Rendu ───────────────────────────────────────────────────────────────

  function paintRooms() {
    q('#plan-rooms').querySelectorAll('[data-salle]').forEach((btn) => {
      btn.setAttribute('aria-pressed', btn.dataset.salle === salleActive ? 'true' : 'false');
    });
  }

  function paintHeader() {
    const salle = currentSalle();
    const st = statsOf(salle);
    q('#plan-chips').innerHTML = `
      <span class="chip" data-testid="plan-nb-tables">${fmtNum(st.tables)} tables</span>
      <span class="chip chip-warn" data-testid="plan-chip-cap">${fmtNum(st.total)} places</span>
      <span class="chip" data-testid="plan-chip-mix">${st.counts[2]} × 2 pl. · ${st.counts[4]} × 4 pl. · ${st.counts[6]} × 6 pl.</span>`;
    q('#plan-title').textContent = `Plan — ${salle.nom}`;
    q('#plan-sub').textContent = `${salle.sousTitre || ''}${salle.sousTitre ? ' · ' : ''}${fmtNum(st.tables)} tables, ${fmtNum(st.total)} places`;
    q('#plan-detail-sub').textContent = `${fmtNum(st.tables)} tables numérotées · capacité ${fmtNum(st.total)} places`;
    q('#plan-recap-sub').textContent = `Salle ${salle.nom}`;
  }

  function paintKpis() {
    const salle = currentSalle();
    const st = statsOf(salle);
    q('#plan-kpis').innerHTML = `
      <div class="kpi">
        <span class="kpi-label">Capacité totale · ${esc(salle.nom)}</span>
        <div class="kpi-value" data-testid="plan-capacite">${fmtNum(st.total)} <small>places</small></div>
        <p class="kpi-sub">${fmtNum(st.tables)} tables · ${fmtDec(st.moyenne)} pl. par table</p>
      </div>
      ${st.detail.map((row) => `
        <div class="kpi">
          <span class="kpi-label">Tables de ${row.places}</span>
          <div class="kpi-value" data-testid="plan-count-${row.places}">${fmtNum(row.tables)} <small>tables</small></div>
          <p class="kpi-sub"><strong>${fmtNum(row.seats)} places</strong> au total</p>
        </div>`).join('')}`;
  }

  function paintPlan() {
    const salle = currentSalle();
    const canvas = q('#plan-canvas');
    canvas.setAttribute('aria-label', `Plan de la salle ${salle.nom} : ${salle.tables.length} tables`);
    const reperes = (salle.reperes || []).map((r) => (
      `<span class="plan-repere${r.vertical ? ' is-vertical' : ''}" style="left:${r.x}%;top:${r.y}%">${esc(r.label)}</span>`
    )).join('');
    const tables = salle.tables.map((table) => {
      const slot = salle.slots[table.slot] || { x: 50, y: 50 };
      const isSelected = selected === table.id;
      return `<button type="button" class="plan-table is-${table.places}${isSelected ? ' is-selected' : ''}"
        data-table="${esc(table.id)}" style="left:${slot.x}%;top:${slot.y}%"
        aria-pressed="${isSelected}" title="Table ${esc(table.nom)} · ${table.places} places"
        aria-label="Table ${esc(table.nom)}, ${table.places} places"
      ><span class="plan-num">${esc(table.nom)}</span><span class="plan-cap">${table.places} pl.</span></button>`;
    }).join('');
    canvas.innerHTML = `<div class="plan-outline" aria-hidden="true"></div>${reperes}${tables}`;
  }

  function paintDetail() {
    const salle = currentSalle();
    const rows = salle.tables
      .slice()
      .sort((a, b) => tableNumber(a) - tableNumber(b))
      .map((table) => `
        <li data-row="${esc(table.id)}">
          <span class="plan-row-name">${esc(table.nom)}</span>
          <span class="plan-row-meta">${FORME[table.places] || ''} · ${table.places} places</span>
          ${editing
    ? `<span class="segmented segmented-sm" role="group" aria-label="Capacité de la table ${esc(table.nom)}">
            ${CAPACITES.map((places) => `<button type="button" data-place="${places}" data-for="${esc(table.id)}" aria-pressed="${table.places === places}">${places}</button>`).join('')}
          </span>`
    : `<span class="chip">${table.places} pl.</span>`}
        </li>`).join('');
    q('#plan-detail').innerHTML = `<ul class="plan-tables">${rows}</ul>`;
  }

  function paintRecap() {
    const salle = currentSalle();
    const st = statsOf(salle);
    q('#plan-recap').innerHTML = `
      <div class="table-scroll">
        <table class="data plan-recap-table">
          <thead>
            <tr><th scope="col">Capacité</th><th scope="col" class="num">Tables</th><th scope="col" class="num">Places</th></tr>
          </thead>
          <tbody>
            ${st.detail.map((row) => `
              <tr>
                <td>${row.places} places</td>
                <td class="num" data-testid="plan-recap-tables-${row.places}">${fmtNum(row.tables)}</td>
                <td class="num">${fmtNum(row.seats)}</td>
              </tr>`).join('')}
            <tr class="is-total">
              <td>Total</td>
              <td class="num">${fmtNum(st.tables)}</td>
              <td class="num" data-testid="plan-total">${fmtNum(st.total)}</td>
            </tr>
          </tbody>
        </table>
      </div>`;
  }

  function paintStatus() {
    const st = q('#plan-status');
    st.classList.toggle('is-dirty', dirty);
    const saved = updatedAt
      ? `Enregistré le ${fmtDateTime(updatedAt)} · retrouvé après rechargement`
      : 'Plan livré · aucune modification enregistrée sur cet appareil';
    st.innerHTML = `<span class="status-dot" aria-hidden="true"></span><span>${esc(saved)}${dirty ? ' — modifications non enregistrées' : ''}</span>`;

    q('#plan-actions').innerHTML = editing
      ? `<button type="button" class="btn btn-ghost" data-action="cancel">Annuler</button>
         <button type="button" class="btn btn-primary" data-action="save" ${dirty ? '' : 'disabled'}>Enregistrer le plan</button>`
      : `<button type="button" class="btn btn-ghost" data-action="reset">Rétablir le plan d’origine</button>
         <button type="button" class="btn btn-primary" data-action="edit">Modifier le plan</button>`;

    q('#plan-mode-chip').hidden = !editing;
    const hint = q('#plan-hint');
    hint.textContent = editing
      ? (selected
        ? `Table ${selected} sélectionnée : cliquez une autre table pour échanger leurs places.`
        : 'Cliquez une table du plan pour la sélectionner, puis une seconde pour échanger leurs places. La capacité se change dans la liste des tables.')
      : 'Cliquez une table du plan ou de la liste pour la repérer.';
  }

  function paintAll() {
    paintRooms();
    paintHeader();
    paintKpis();
    paintPlan();
    paintDetail();
    paintRecap();
    paintStatus();
  }

  // ── Enregistrement ─────────────────────────────────────────────────────

  async function persist(message) {
    const saved = await store.savePlan({ salles: draft, salleActive });
    updatedAt = saved.updatedAt;
    dirty = false;
    editing = false;
    selected = null;
    paintAll();
    showToast(message);
  }

  // ── Interactions ───────────────────────────────────────────────────────

  // Changement de salle : enregistré immédiatement (c'est la sélection).
  q('#plan-rooms').addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-salle]');
    if (!btn || btn.dataset.salle === salleActive) return;
    const target = draft.find((salle) => salle.id === btn.dataset.salle);
    if (!target) return;
    const previous = salleActive;
    salleActive = target.id;
    btn.disabled = true;
    try {
      await persist(`Salle « ${target.nom} » enregistrée · ${fmtNum(statsOf(target).total)} places`);
    } catch (err) {
      salleActive = previous;
      btn.disabled = false;
      paintAll();
      showToast(err.message || 'Enregistrement impossible', 'error');
    }
  });

  // Plan : repérer une table, ou en mode édition échanger deux places.
  q('#plan-canvas').addEventListener('click', (event) => {
    const btn = event.target.closest('[data-table]');
    if (!btn) return;
    const salle = currentSalle();
    const table = salle.tables.find((t) => t.id === btn.dataset.table);
    if (!table) return;

    if (!editing) {
      selected = selected === table.id ? null : table.id;
      paintPlan();
      paintStatus();
      return;
    }

    if (!selected) {
      selected = table.id;
      paintPlan();
      paintStatus();
      return;
    }
    if (selected === table.id) {
      selected = null;
      paintPlan();
      paintStatus();
      return;
    }
    const other = salle.tables.find((t) => t.id === selected);
    if (!other) {
      selected = table.id;
      paintPlan();
      paintStatus();
      return;
    }
    const swap = table.slot;
    table.slot = other.slot;
    other.slot = swap;
    selected = null;
    dirty = true;
    paintAll();
  });

  // Capacité d'une table (mode édition) : 2, 4 ou 6 places.
  q('#plan-detail').addEventListener('click', (event) => {
    const btn = event.target.closest('[data-place][data-for]');
    if (!btn || !editing) return;
    const table = currentSalle().tables.find((t) => t.id === btn.dataset.for);
    const places = Number(btn.dataset.place);
    if (!table || !CAPACITES.includes(places) || table.places === places) return;
    table.places = places;
    dirty = true;
    paintAll();
    // Le rendu recrée les boutons : on rend le focus au choix qui vient d'être fait.
    q('#plan-detail').querySelector(`[data-for="${table.id}"][data-place="${places}"]`)?.focus();
  });

  // Actions : modifier / enregistrer / annuler / rétablir.
  q('#plan-actions').addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;

    if (action === 'edit') {
      editing = true;
      selected = null;
      dirty = false;
      paintAll();
      return;
    }

    if (action === 'save') {
      btn.disabled = true;
      try {
        const salle = currentSalle();
        await persist(`Plan « ${salle.nom} » enregistré · ${fmtNum(statsOf(salle).total)} places`);
      } catch (err) {
        btn.disabled = false;
        showToast(err.message || 'Enregistrement impossible', 'error');
      }
      return;
    }

    if (action === 'cancel') {
      const fresh = await store.getPlan();
      draft = structuredClone(fresh.salles);
      salleActive = fresh.salleActive || salleActive;
      updatedAt = fresh.updatedAt;
      editing = false;
      selected = null;
      dirty = false;
      paintAll();
      showToast('Modifications annulées');
      return;
    }

    if (action === 'reset') {
      const ok = await confirmDialog({
        title: 'Rétablir le plan d’origine ?',
        message: 'Les places et les capacités enregistrées sur cet appareil seront remplacées par le plan livré, salle active comprise.',
        confirmLabel: 'Rétablir',
        cancelLabel: 'Annuler',
        danger: true,
      });
      if (!ok) return;
      const fresh = await store.resetPlan();
      draft = structuredClone(fresh.salles);
      salleActive = fresh.salleActive || fresh.salles[0].id;
      updatedAt = fresh.updatedAt;
      editing = false;
      selected = null;
      dirty = false;
      paintAll();
      showToast('Plan d’origine rétabli');
    }
  });

  paintAll();
}
