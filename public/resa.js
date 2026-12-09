// Page publique de réservation de Tablée.
//
// Zéro dépendance : DOM natif, fetch same-origin sur /api. Toute donnée
// affichée passe par textContent (aucune injection HTML possible), et le
// serveur reste seul juge des règles métier : la validation locale ne sert
// qu'à donner un retour immédiat.

const API = '/api';
const MAX_JOURS = 90;
const JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi'];
const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];
const TEL_RE = /^(?:\+33|0)[\s.\-]?[1-9](?:[\s.\-]?\d{2}){4}$/;

const $ = (selector) => document.querySelector(selector);
const pad = (n) => String(n).padStart(2, '0');

function isoLocal(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

const state = {
  restaurant: null,
  date: isoLocal(new Date()),
  couverts: 2,
  heure: null,
  sending: false,
};

// Journée de service : celle du restaurant (fournie par l'API), pas celle du
// poste visiteur. Mise à jour dès que /api/restaurant répond.
let TODAY = isoLocal(new Date());

function parseISO(iso) {
  const [year, month, day] = String(iso).split('-').map(Number);
  return new Date(year, month - 1, day, 12, 0, 0, 0);
}

function addDays(iso, days) {
  const date = parseISO(iso);
  date.setDate(date.getDate() + days);
  return isoLocal(date);
}

function fmtLong(iso) {
  const date = parseISO(iso);
  return `${JOURS[date.getDay()]} ${date.getDate()} ${MOIS[date.getMonth()]} ${date.getFullYear()}`;
}

function plural(n, singulier, pluriel) {
  return `${n} ${n > 1 ? pluriel : singulier}`;
}

function el(tag, options = {}, children = []) {
  const node = document.createElement(tag);
  if (options.className) node.className = options.className;
  if (options.text !== undefined) node.textContent = options.text;
  if (options.attrs) {
    Object.entries(options.attrs).forEach(([key, value]) => {
      if (value !== null && value !== undefined && value !== false) node.setAttribute(key, String(value));
    });
  }
  children.filter(Boolean).forEach((child) => node.append(child));
  return node;
}

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { Accept: 'application/json', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    ...options,
  });
  let body = null;
  if (response.status !== 204) {
    try {
      body = await response.json();
    } catch {
      body = null;
    }
  }
  if (!response.ok) {
    const error = new Error((body && body.erreur) || `Le serveur a répondu ${response.status}.`);
    error.status = response.status;
    error.body = body;
    throw error;
  }
  return body;
}

// ── En-tête ────────────────────────────────────────────────────────────────

async function loadRestaurant() {
  try {
    const restaurant = await api('/restaurant');
    state.restaurant = restaurant;
    $('#resto-nom').textContent = restaurant.nom;
    const meta = $('#resto-meta');
    meta.textContent = '';
    meta.append(
      document.createTextNode(`${restaurant.ville} · ${restaurant.adresse} · `),
      el('a', { text: restaurant.telephone, attrs: { href: `tel:${restaurant.telephone.replace(/\s/g, '')}` } }),
    );
    $('#foot-resto').textContent = `${restaurant.nom} — ${restaurant.ville}`;
    document.title = `Réserver une table — ${restaurant.nom} (${restaurant.ville})`;
    $('#confirm-adresse').textContent = restaurant.adresse;
    $('#confirm-tel').textContent = restaurant.telephone;
    if (/^\d{4}-\d{2}-\d{2}$/.test(restaurant.dateDuJour || '')) {
      TODAY = restaurant.dateDuJour;
      state.date = TODAY;
    }
  } catch (error) {
    $('#resto-meta').textContent = 'Informations du restaurant indisponibles.';
    showError(`Impossible de charger les informations du restaurant (${error.message}).`);
  }
}

// ── Étape 1 : le jour ─────────────────────────────────────────────────────

function renderDays() {
  const container = $('#days');
  container.textContent = '';
  const today = TODAY;
  for (let offset = 0; offset < 7; offset += 1) {
    const iso = addDays(today, offset);
    const date = parseISO(iso);
    const label = offset === 0 ? 'auj.' : JOURS[date.getDay()].slice(0, 3);
    const button = el('button', {
      className: 'day',
      attrs: { type: 'button', 'aria-pressed': String(iso === state.date), 'data-date': iso },
    }, [
      el('span', { className: 'dow', text: label }),
      el('span', { className: 'num-day', text: String(date.getDate()) }),
      el('span', { className: 'mon', text: MOIS[date.getMonth()].slice(0, 4) }),
    ]);
    button.addEventListener('click', () => setDate(iso));
    container.append(button);
  }
  syncDayButtons();
}

function syncDayButtons() {
  document.querySelectorAll('.day').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.date === state.date));
  });
}

function clampDate(iso) {
  const today = TODAY;
  const max = addDays(today, MAX_JOURS);
  if (iso < today) return { iso: today, adjusted: true };
  if (iso > max) return { iso: max, adjusted: true };
  return { iso, adjusted: false };
}

function setDate(iso) {
  const { iso: safe, adjusted } = clampDate(iso);
  state.date = safe;
  state.heure = null;
  $('#date-input').value = safe;
  syncDayButtons();
  hideStep3();
  $('#date-label').textContent = adjusted
    ? `Date ramenée au ${fmtLong(safe)} (réservation en ligne limitée à ${MAX_JOURS} jours).`
    : fmtLong(safe);
  loadSlots();
}

// ── Étape 2 : les créneaux ────────────────────────────────────────────────

function slotLabel(slot) {
  if (slot.passe) return 'horaire passé';
  if (slot.placesRestantes <= 0) return 'complet';
  return plural(slot.placesRestantes, 'place', 'places');
}

function renderServices(payload) {
  const container = $('#slots');
  container.textContent = '';
  let available = 0;

  payload.services.forEach((service) => {
    const libelle = service.service === 'midi' ? 'Service du midi' : 'Service du soir';
    const dispo = service.creneaux.filter((slot) => slot.disponible).length;
    available += dispo;
    const head = el('div', { className: 'service-head' }, [
      el('h3', { text: libelle, attrs: { id: `svc-${service.service}` } }),
      el('span', { text: dispo ? plural(dispo, 'horaire libre', 'horaires libres') : 'complet' }),
    ]);
    const grid = el('div', {
      className: 'slots',
      attrs: { role: 'group', 'aria-labelledby': `svc-${service.service}` },
    });
    service.creneaux.forEach((slot) => {
      const button = el('button', {
        className: 'slot',
        attrs: {
          type: 'button',
          'data-heure': slot.heure,
          'aria-pressed': String(state.heure === slot.heure),
          disabled: !slot.disponible,
          'aria-label': `${slot.heure} — ${slotLabel(slot)}`,
        },
      }, [
        el('span', { className: 'h', text: slot.heure }),
        el('span', { className: 'p', text: slotLabel(slot) }),
      ]);
      button.addEventListener('click', () => selectSlot(slot.heure));
      grid.append(button);
    });
    container.append(el('div', { className: 'service' }, [head, grid]));
  });

  const total = payload.services.reduce((sum, service) => sum + service.creneaux.length, 0);
  $('#date-label').textContent = `${fmtLong(payload.date)} · ${available}/${total} créneaux disponibles pour ${plural(state.couverts, 'couvert', 'couverts')}`;

  // Le créneau sélectionné a pu disparaître après un changement de couverts.
  if (state.heure) {
    const still = payload.services.some((service) => service.creneaux.some((slot) => slot.heure === state.heure && slot.disponible));
    if (!still) {
      state.heure = null;
      hideStep3();
      showError('Ce créneau ne peut plus accueillir cette tablée. Choisissez un autre horaire.', false);
    }
  }
}

async function loadSlots() {
  const container = $('#slots');
  container.textContent = '';
  container.append(el('p', { className: 'loading', text: 'Chargement des disponibilités…' }));
  try {
    const payload = await api(`/disponibilites?date=${encodeURIComponent(state.date)}&couverts=${state.couverts}`);
    renderServices(payload);
  } catch (error) {
    container.textContent = '';
    const retry = el('button', { className: 'btn', text: 'Réessayer', attrs: { type: 'button' } });
    retry.addEventListener('click', loadSlots);
    container.append(
      el('div', { className: 'form-error', attrs: { role: 'alert' } }, [
        el('span', { text: `Disponibilités indisponibles : ${error.message}` }),
      ]),
      el('div', { className: 'form-actions' }, [retry]),
    );
  }
}

// ── Étape 3 : coordonnées ─────────────────────────────────────────────────

function selectSlot(heure) {
  state.heure = heure;
  document.querySelectorAll('.slot').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.heure === heure));
  });
  hideError();
  updateRecap();
  const step = $('#step-coordonnees');
  const wasHidden = step.hidden;
  step.hidden = false;
  if (wasHidden) {
    $('#f-prenom').focus({ preventScroll: true });
    step.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }
}

function hideStep3() {
  $('#step-coordonnees').hidden = true;
  hideError();
}

function updateRecap() {
  const recap = $('#recap');
  if (!state.heure) {
    recap.textContent = '';
    return;
  }
  recap.textContent = '';
  recap.append(
    el('strong', { text: 'Votre demande : ' }),
    document.createTextNode(`${fmtLong(state.date)} à ${state.heure} · ${plural(state.couverts, 'couvert', 'couverts')}.`),
  );
}

function showError(message, scroll = true) {
  const error = $('#form-error');
  error.textContent = message;
  error.hidden = !message;
  if (message && scroll) error.scrollIntoView({ block: 'nearest' });
}

function hideError() {
  const error = $('#form-error');
  error.textContent = '';
  error.hidden = true;
  const neighbours = $('#form-neighbours');
  neighbours.textContent = '';
  neighbours.hidden = true;
}

function showNeighbours(list) {
  const box = $('#form-neighbours');
  box.textContent = '';
  box.hidden = true;
  if (!Array.isArray(list) || !list.length) return;
  const wrap = el('div', { className: 'neighbours' }, [el('span', { text: 'Créneaux voisins libres :' })]);
  list.forEach((heure) => {
    const button = el('button', { text: heure, attrs: { type: 'button' } });
    button.addEventListener('click', () => {
      hideError();
      selectSlot(heure);
    });
    wrap.append(button);
  });
  box.append(wrap);
  box.hidden = false;
}

function formValues() {
  return {
    prenom: $('#f-prenom').value.trim(),
    nom: $('#f-nom').value.trim(),
    telephone: $('#f-tel').value.trim(),
    email: $('#f-email').value.trim(),
    note: $('#f-note').value.trim(),
    consentement: $('#f-consent').checked,
  };
}

function validate(values) {
  if (!values.prenom) return 'Le prénom est obligatoire.';
  if (!values.nom) return 'Le nom est obligatoire.';
  if (!TEL_RE.test(values.telephone)) return 'Numéro de téléphone français invalide (exemple : 06 12 34 56 78).';
  if (values.email && !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(values.email)) return 'Adresse email invalide.';
  if (!values.consentement) return 'Cochez la case de consentement pour envoyer la demande.';
  if (!state.heure) return 'Choisissez d’abord un horaire.';
  return '';
}

async function submit(event) {
  event.preventDefault();
  if (state.sending) return;
  hideError();
  const values = formValues();
  const problem = validate(values);
  if (problem) {
    showError(problem);
    return;
  }

  state.sending = true;
  const button = $('#submit');
  button.disabled = true;
  button.textContent = 'Envoi…';
  try {
    const body = await api('/reservations', {
      method: 'POST',
      body: JSON.stringify({
        date: state.date,
        heure: state.heure,
        couverts: state.couverts,
        ...values,
      }),
    });
    showConfirmation(body);
  } catch (error) {
    if (error.status === 409) {
      showError(error.message);
      showNeighbours(error.body && error.body.voisins);
      await loadSlots();
    } else if (error.status === 429) {
      showError(error.message);
    } else {
      showError(error.message || 'La demande n’a pas pu être enregistrée.');
    }
  } finally {
    state.sending = false;
    button.disabled = false;
    button.textContent = 'Envoyer ma demande';
  }
}

function showConfirmation(body) {
  const recap = body.recapitulatif || {};
  $('#confirm-ref').textContent = body.reference || '—';
  $('#confirm-nom').textContent = recap.nomComplet || '—';
  $('#confirm-date').textContent = `${fmtLong(body.date)} à ${body.heure}`;
  $('#confirm-couverts').textContent = plural(body.couverts, 'couvert', 'couverts');
  $('#confirm-table').textContent = recap.table || 'à attribuer';
  $('#confirm-note').textContent = body.doublon
    ? 'Cette demande avait déjà été enregistrée : la référence ci-dessus est la bonne, elle n’a pas été dupliquée.'
    : 'Statut : en attente de confirmation par le restaurant. Conservez votre référence.';

  // L'annulation se fait sans e-mail (pas de SMTP) : la référence est reprise
  // dans le lien, le téléphone reste à saisir pour prouver l'identité.
  const reference = body.reference || '';
  $('#confirm-annul-ref').textContent = reference || '—';
  const annulLink = $('#confirm-annul-link');
  annulLink.href = reference ? `/annulation?ref=${encodeURIComponent(reference)}` : '/annulation';

  document.querySelectorAll('main > .step').forEach((section) => {
    if (section.id !== 'confirmation') section.hidden = true;
  });
  const block = $('#confirmation');
  block.hidden = false;
  block.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: 'auto' });
  document.title = `Réservation ${body.reference} — ${state.restaurant ? state.restaurant.nom : 'Tablée'}`;
}

function resetForm() {
  $('#resa-form').reset();
  $('#couverts').value = String(state.couverts);
  hideError();
  document.querySelectorAll('main > .step').forEach((section) => {
    section.hidden = section.id === 'step-coordonnees' || section.id === 'confirmation';
  });
  state.heure = null;
  document.querySelectorAll('.slot').forEach((button) => button.setAttribute('aria-pressed', 'false'));
  document.title = state.restaurant
    ? `Réserver une table — ${state.restaurant.nom} (${state.restaurant.ville})`
    : 'Réserver une table';
  loadSlots();
  $('#step-jour').scrollIntoView({ block: 'start', behavior: 'smooth' });
}

// ── Amorçage ──────────────────────────────────────────────────────────────

async function boot() {
  await loadRestaurant();
  renderDays();
  const input = $('#date-input');
  input.value = TODAY;
  input.min = TODAY;
  input.max = addDays(TODAY, MAX_JOURS);

  input.addEventListener('change', () => {
    if (input.value) setDate(input.value);
    else input.value = state.date;
  });
  $('#couverts').addEventListener('change', (event) => {
    state.couverts = Number(event.target.value) || 2;
    updateRecap();
    loadSlots();
  });
  $('#resa-form').addEventListener('submit', submit);
  $('#back-to-slots').addEventListener('click', () => {
    hideStep3();
    if (state.heure) {
      document.querySelector(`.slot[data-heure="${state.heure}"]`)?.focus({ preventScroll: true });
    } else {
      document.querySelector('.slot:not(:disabled)')?.focus({ preventScroll: true });
    }
    $('#slots').scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  });
  $('#new-resa').addEventListener('click', resetForm);

  setDate(TODAY);
}

window.__resa = { state, api };
boot();