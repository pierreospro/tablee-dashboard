// Écran 6 — Paramètres : établissement, services et créneaux, données de démo.
// Les formulaires persistent dans localStorage via store.saveRestaurant().

import * as store from '../store.js';
import {
  esc, fmtDateLong, fmtDateTime, fmtNum, isHHMM, minutesOf,
} from '../utils.js';
import { confirmDialog, showToast } from '../ui.js';

export const meta = {
  title: 'Paramètres',
  sub: () => 'Établissement, services et données',
};

function parseSlots(value) {
  const parts = String(value || '')
    .split(/[,;\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (!parts.length) return { error: 'Indiquez au moins un créneau.' };
  const invalid = parts.filter((p) => !isHHMM(p));
  if (invalid.length) return { error: `Format HH:MM attendu : ${invalid.join(', ')}` };
  const slots = [...new Set(parts)].sort((a, b) => minutesOf(a) - minutesOf(b));
  return { slots };
}

function setFormError(form, message) {
  const el = form.querySelector('.form-error');
  if (!el) return;
  el.textContent = message || '';
  el.hidden = !message;
}

export async function render(ctx) {
  const [restaurant, tables, reservations, clients, snapshot] = await Promise.all([
    store.getRestaurant(),
    store.list('tables'),
    store.list('reservations'),
    store.list('clients'),
    store.snapshot(),
  ]);
  const info = snapshot.meta;
  const places = tables.reduce((sum, t) => sum + t.places, 0);
  const live = store.isApiMode();

  ctx.el.innerHTML = `
    <section class="card" aria-labelledby="resto-title">
      <header class="card-head">
        <div>
          <h2 class="card-title" id="resto-title">Établissement</h2>
          <p class="card-sub">Ces informations alimentent l’en-tête et les documents du dashboard.</p>
        </div>
      </header>
      <form class="card-body" id="form-resto" novalidate>
        <div class="form-grid">
          <div class="field">
            <label for="r-nom">Nom</label>
            <input id="r-nom" class="input" type="text" value="${esc(restaurant.nom)}" required maxlength="80">
          </div>
          <div class="field">
            <label for="r-ville">Ville</label>
            <input id="r-ville" class="input" type="text" value="${esc(restaurant.ville)}" maxlength="60">
          </div>
          <div class="field full">
            <label for="r-adresse">Adresse</label>
            <input id="r-adresse" class="input" type="text" value="${esc(restaurant.adresse)}" maxlength="120">
          </div>
          <div class="field">
            <label for="r-tel">Téléphone</label>
            <input id="r-tel" class="input" type="tel" value="${esc(restaurant.telephone)}" maxlength="30">
          </div>
          <div class="field">
            <label for="r-email">Email</label>
            <input id="r-email" class="input" type="email" value="${esc(restaurant.email)}" maxlength="80">
          </div>
          <div class="field">
            <label for="r-ticket">Ticket moyen (€)</label>
            <input id="r-ticket" class="input" type="number" min="5" max="200" step="0.5" value="${esc(restaurant.ticketMoyen)}">
            <span class="hint">Sert au calcul du CA estimé, jamais présenté comme une recette réelle.</span>
          </div>
        </div>
        <p class="field-error form-error" role="alert" hidden></p>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary">Enregistrer l’établissement</button>
        </div>
      </form>
    </section>

    <section class="card" style="margin-top:16px" aria-labelledby="service-title">
      <header class="card-head">
        <div>
          <h2 class="card-title" id="service-title">Horaires, créneaux et capacité</h2>
          <p class="card-sub">Les créneaux pilotent la page Service et le calcul des places libres.</p>
        </div>
      </header>
      <form class="card-body" id="form-service" novalidate>
        <div class="form-grid">
          <div class="field full">
            <label for="s-midi">Créneaux du midi</label>
            <input id="s-midi" class="input" type="text" value="${esc((restaurant.creneauxMidi || []).join(', '))}">
            <span class="hint">Liste au format HH:MM séparée par des virgules, ex. 12:00, 12:15, 12:30.</span>
          </div>
          <div class="field full">
            <label for="s-soir">Créneaux du soir</label>
            <input id="s-soir" class="input" type="text" value="${esc((restaurant.creneauxSoir || []).join(', '))}">
            <span class="hint">L’heure de coupure midi / soir est fixée à 15:00.</span>
          </div>
          <div class="field">
            <label for="s-duree">Durée d’occupation d’une table (min)</label>
            <input id="s-duree" class="input" type="number" min="30" max="240" step="15" value="${esc(restaurant.dureeServiceMin)}">
          </div>
          <div class="field">
            <label for="s-cap-midi">Capacité service du midi (couverts)</label>
            <input id="s-cap-midi" class="input" type="number" min="1" max="300" step="1" value="${esc(restaurant.capaciteMidi)}">
            <span class="hint">${fmtNum(places)} places assises au total (${tables.length} tables).</span>
          </div>
          <div class="field">
            <label for="s-cap-soir">Capacité service du soir (couverts)</label>
            <input id="s-cap-soir" class="input" type="number" min="1" max="300" step="1" value="${esc(restaurant.capaciteSoir)}">
          </div>
        </div>
        <p class="field-error form-error" role="alert" hidden></p>
        <div class="form-actions">
          <button type="submit" class="btn btn-primary">Enregistrer les services</button>
        </div>
      </form>
    </section>

    <section class="card" style="margin-top:16px" aria-labelledby="data-title">
      <header class="card-head">
        <div>
          <h2 class="card-title" id="data-title">${live ? 'Base de démonstration' : 'Données de démonstration'}</h2>
          <p class="card-sub">${live
            ? 'Stockées côté serveur (SQLite) : la page publique de réservation écrit dans la même base, sans commission.'
            : 'Stockées dans votre navigateur (localStorage), aucune donnée ne quitte cet appareil.'}</p>
        </div>
        <span class="demo-pill${live ? ' demo-pill-live' : ''}">${live ? 'Connecté à la base' : 'Démonstration — données fictives'}</span>
      </header>
      <div class="card-body">
        <dl class="dl">
          <dt>Jeu de données</dt><dd>${fmtNum(reservations.length)} réservations · ${fmtNum(clients.length)} clients · ${fmtNum(tables.length)} tables</dd>
          <dt>Journée de référence</dt><dd>${esc(fmtDateLong(info.anchorDate))}</dd>
          <dt>Généré le</dt><dd>${esc(fmtDateTime(info.generatedAt || new Date().toISOString()))}</dd>
          <dt>Persistance</dt><dd>${live
            ? 'Base SQLite var/tablee.sqlite3 : les réservations en ligne et les modifications du dashboard sont partagées.'
            : (store.isPersistent() ? 'localStorage actif : les modifications survivent au rechargement' : 'localStorage indisponible : les modifications sont perdues au rechargement')}</dd>
        </dl>
        <p class="notice" style="margin-top:12px">${live
          ? '<strong>Réinitialisation désactivée</strong> en mode connecté : cette base contient les réservations réelles de la démonstration. Pour la reconstruire, lancez <code>python3 server/seed_db.py --reset</code> côté serveur.'
          : '<strong>Réinitialiser</strong> reconstruit un jeu complet autour de la date du jour : 60 jours de réservations passées et 30 jours à venir. Vos réglages d’établissement et de services sont conservés.'}</p>
        <div class="form-actions">
          <button type="button" class="btn btn-danger" id="btn-reset" ${live ? 'disabled' : ''}>Réinitialiser la démo</button>
        </div>
      </div>
    </section>`;

  // ── Établissement ────────────────────────────────────────────────────────
  const formResto = ctx.el.querySelector('#form-resto');
  formResto.addEventListener('submit', async (event) => {
    event.preventDefault();
    const nom = formResto.querySelector('#r-nom').value.trim();
    const email = formResto.querySelector('#r-email').value.trim();
    const tel = formResto.querySelector('#r-tel').value.trim();
    const ticket = Number(formResto.querySelector('#r-ticket').value.replace(',', '.'));
    if (!nom) return setFormError(formResto, 'Le nom de l’établissement est obligatoire.');
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return setFormError(formResto, 'Adresse email invalide.');
    if (tel && tel.replace(/\D/g, '').length < 9) return setFormError(formResto, 'Numéro de téléphone trop court.');
    if (!Number.isFinite(ticket) || ticket <= 0) return setFormError(formResto, 'Ticket moyen invalide.');
    setFormError(formResto, '');
    await store.saveRestaurant({
      nom,
      ville: formResto.querySelector('#r-ville').value.trim(),
      adresse: formResto.querySelector('#r-adresse').value.trim(),
      telephone: tel,
      email,
      ticketMoyen: Math.round(ticket * 100) / 100,
    });
    document.dispatchEvent(new CustomEvent('tablee:restaurant-change'));
    showToast('Établissement enregistré');
    await ctx.refresh();
  });

  // ── Services et créneaux ────────────────────────────────────────────────
  const formService = ctx.el.querySelector('#form-service');
  formService.addEventListener('submit', async (event) => {
    event.preventDefault();
    const midi = parseSlots(formService.querySelector('#s-midi').value);
    if (midi.error) return setFormError(formService, `Midi — ${midi.error}`);
    const soir = parseSlots(formService.querySelector('#s-soir').value);
    if (soir.error) return setFormError(formService, `Soir — ${soir.error}`);
    const duree = Number(formService.querySelector('#s-duree').value);
    const capMidi = Number(formService.querySelector('#s-cap-midi').value);
    const capSoir = Number(formService.querySelector('#s-cap-soir').value);
    if (!Number.isFinite(duree) || duree < 30 || duree > 240) return setFormError(formService, 'Durée d’occupation attendue entre 30 et 240 minutes.');
    if (!Number.isFinite(capMidi) || capMidi < 1 || !Number.isFinite(capSoir) || capSoir < 1) {
      return setFormError(formService, 'Les capacités doivent être des nombres positifs.');
    }
    setFormError(formService, '');
    await store.saveRestaurant({
      creneauxMidi: midi.slots,
      creneauxSoir: soir.slots,
      dureeServiceMin: duree,
      capaciteMidi: capMidi,
      capaciteSoir: capSoir,
    });
    showToast('Services et créneaux enregistrés');
    await ctx.refresh();
  });

  // ── Réinitialisation ────────────────────────────────────────────────────
  ctx.el.querySelector('#btn-reset').addEventListener('click', async () => {
    if (store.isApiMode()) return;
    const ok = await confirmDialog({
      title: 'Réinitialiser la démonstration ?',
      message: 'Toutes les réservations et fiches clients seront reconstruites à partir d’aujourd’hui. Vos réglages d’établissement sont conservés.',
      confirmLabel: 'Réinitialiser',
      cancelLabel: 'Annuler',
      danger: true,
    });
    if (!ok) return;
    await store.resetDemo();
    showToast('Démonstration réinitialisée');
    ctx.navigate('#/apercu');
  });
}
