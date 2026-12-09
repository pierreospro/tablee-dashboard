// Page publique d'annulation de Tablée.
//
// Même contrat que resa.js : zéro dépendance, DOM natif, fetch same-origin sur
// /api, et tout texte affiché passe par textContent (aucune injection HTML).
// Le serveur reste seul juge : le couple référence + téléphone est validé
// côté serveur, la page ne fait que mettre en forme sa réponse.
//
// Parcours : formulaire → récapitulatif (lecture seule) → confirmation
// explicite → écran « réservation annulée ». Aucune écriture avant le clic sur
// « Oui, annuler définitivement ».

const API = '/api';
const JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi'];
const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];
const REF_RE = /^TB-[A-Z0-9]{4}$/;
const STATUTS = {
  attente: 'en attente de confirmation',
  confirmee: 'confirmée',
  annulee: 'annulée',
  no_show: 'non honorée (no-show)',
  terminee: 'terminée',
};
const STATUTS_OK = new Set(['attente', 'confirmee']);

const $ = (selector) => document.querySelector(selector);
const pad = (n) => String(n).padStart(2, '0');

const state = {
  restaurant: null,
  recap: null, // { reference, telephone, ...réponse du serveur }
  sending: false,
};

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

function plural(n, singulier, pluriel) {
  return `${n} ${n > 1 ? pluriel : singulier}`;
}

function parseISO(iso) {
  const [year, month, day] = String(iso).split('-').map(Number);
  return new Date(year, month - 1, day, 12, 0, 0, 0);
}

function fmtLong(iso) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(iso))) return String(iso || '—');
  const date = parseISO(iso);
  return `${JOURS[date.getDay()]} ${date.getDate()} ${MOIS[date.getMonth()]} ${date.getFullYear()}`;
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

// ── Affichage ───────────────────────────────────────────────────────────────

function showStep(id) {
  document.querySelectorAll('main > .step').forEach((section) => {
    section.hidden = section.id !== id;
  });
  const step = document.getElementById(id);
  step.hidden = false;
  step.focus({ preventScroll: true });
  window.scrollTo({ top: 0, behavior: 'auto' });
}

function showError(message, scroll = true) {
  const box = $('#form-error');
  box.textContent = message;
  box.hidden = !message;
  if (message && scroll) box.scrollIntoView({ block: 'nearest' });
}

function hideError() {
  const box = $('#form-error');
  box.textContent = '';
  box.hidden = true;
}

function showRecapError(message) {
  const box = $('#recap-error');
  box.textContent = message;
  box.hidden = !message;
}

function statutText(statut) {
  return STATUTS[statut] || String(statut || '—');
}

function statutNode(statut) {
  return el('span', {
    className: STATUTS_OK.has(statut) ? 'badge badge-ok' : 'badge',
    text: statutText(statut),
  });
}

// ── En-tête (nom, adresse, téléphone du restaurant) ─────────────────────────

async function loadRestaurant() {
  try {
    const restaurant = await api('/restaurant');
    state.restaurant = restaurant;
    const meta = $('#resto-meta');
    meta.textContent = '';
    meta.append(
      document.createTextNode(`${restaurant.ville} · ${restaurant.adresse} · `),
      el('a', { text: restaurant.telephone, attrs: { href: `tel:${restaurant.telephone.replace(/\s/g, '')}` } }),
    );
    $('#foot-resto').textContent = `${restaurant.nom} — ${restaurant.ville}`;
    document.title = `Annuler une réservation — ${restaurant.nom} (${restaurant.ville})`;
  } catch (error) {
    $('#resto-meta').textContent = 'Informations du restaurant indisponibles.';
    showError(`Impossible de charger les informations du restaurant (${error.message}).`);
  }
}

// ── Étape 1 : recherche ─────────────────────────────────────────────────────

function referenceFromUrl() {
  const raw = new URLSearchParams(window.location.search).get('ref') || '';
  const clean = raw.trim().toUpperCase();
  return REF_RE.test(clean) ? clean : '';
}

async function rechercher(event) {
  event.preventDefault();
  if (state.sending) return;
  hideError();

  const reference = $('#f-ref').value.trim().toUpperCase();
  const telephone = $('#f-tel').value.trim();
  if (!reference) {
    showError('Indiquez la référence reçue à la réservation (format TB-XXXX).');
    $('#f-ref').focus();
    return;
  }
  if (telephone.replace(/\D/g, '').length < 9) {
    showError('Indiquez le téléphone utilisé lors de la réservation (exemple : 06 12 34 56 78).');
    $('#f-tel').focus();
    return;
  }

  const button = $('#submit');
  state.sending = true;
  button.disabled = true;
  button.textContent = 'Recherche…';
  try {
    const body = await api('/annulation/verification', {
      method: 'POST',
      body: JSON.stringify({ reference, telephone }),
    });
    state.recap = { ...body, telephone };
    $('#f-ref').value = body.reference;
    renderRecap();
  } catch (error) {
    showError(error.message || 'La recherche n’a pas abouti : réessayez dans un instant.');
  } finally {
    state.sending = false;
    button.disabled = false;
    button.textContent = 'Retrouver ma réservation';
  }
}

function renderRecap() {
  const recap = state.recap;
  const annulable = recap.annulable === true && STATUTS_OK.has(recap.statut);

  $('#recap-ref').textContent = recap.reference || '—';
  $('#recap-nom').textContent = recap.nomComplet || '—';
  $('#recap-date').textContent = fmtLong(recap.date);
  $('#recap-heure').textContent = recap.heure || '—';
  $('#recap-couverts').textContent = plural(recap.couverts, 'couvert', 'couverts');
  const statutBox = $('#recap-statut');
  statutBox.textContent = '';
  statutBox.append(statutNode(recap.statut));

  const raison = $('#recap-raison');
  raison.textContent = annulable ? '' : (recap.raison || 'Cette réservation ne peut pas être annulée en ligne.');
  raison.hidden = annulable;

  showRecapError('');
  $('#confirm-box').hidden = true;
  $('#annul-confirm').hidden = !annulable;
  $('#annul-confirm').disabled = false;
  showStep('etape-recap');
}

// ── Étape 2 : confirmation explicite puis annulation ────────────────────────

function demanderConfirmation() {
  const box = $('#confirm-box');
  box.hidden = false;
  $('#annul-confirm').hidden = true;
  $('#annul-yes').focus({ preventScroll: true });
  box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function annulerConfirmation() {
  $('#confirm-box').hidden = true;
  $('#annul-confirm').hidden = false;
  $('#annul-confirm').focus({ preventScroll: true });
}

async function annuler() {
  if (state.sending || !state.recap) return;
  hideError();
  showRecapError('');

  const button = $('#annul-yes');
  state.sending = true;
  button.disabled = true;
  button.textContent = 'Annulation…';
  try {
    const body = await api('/annulation', {
      method: 'POST',
      body: JSON.stringify({ reference: state.recap.reference, telephone: state.recap.telephone }),
    });
    showDone(body);
  } catch (error) {
    if (error.status === 409 || error.status === 404) {
      // L'état a bougé pendant la saisie : on redemande le récapitulatif
      // plutôt que d'afficher un message seul.
      showRecapError(error.message);
      try {
        const fresh = await api('/annulation/verification', {
          method: 'POST',
          body: JSON.stringify({ reference: state.recap.reference, telephone: state.recap.telephone }),
        });
        state.recap = { ...fresh, telephone: state.recap.telephone };
        renderRecap();
        showRecapError(error.message);
      } catch (refreshError) {
        if (refreshError.status === 404) {
          showStep('etape-recherche');
          showError(error.message);
        }
      }
    } else {
      showRecapError(error.message || 'L’annulation n’a pas abouti : réessayez dans un instant.');
    }
  } finally {
    state.sending = false;
    button.disabled = false;
    button.textContent = 'Oui, annuler définitivement';
  }
}

function showDone(body) {
  $('#done-ref').textContent = body.reference || '—';
  $('#done-date').textContent = fmtLong(body.date);
  $('#done-heure').textContent = body.heure || '—';
  $('#done-couverts').textContent = plural(body.couverts, 'couvert', 'couverts');
  $('#done-motif').textContent = body.motif || 'Annulation en ligne';

  const tel = state.restaurant ? state.restaurant.telephone : '';
  const note = $('#done-note');
  note.textContent = '';
  note.append(
    document.createTextNode('Une erreur ? '),
    tel
      ? el('a', { text: `Appelez le restaurant au ${tel}`, attrs: { href: `tel:${tel.replace(/\s/g, '')}` } })
      : document.createTextNode('Appelez le restaurant.'),
    document.createTextNode('.'),
  );

  const link = $('#done-again');
  link.href = '/';
  document.title = `Réservation ${body.reference} annulée`;
  showStep('etape-faite');
}

function revenirAuFormulaire() {
  state.recap = null;
  hideError();
  $('#confirm-box').hidden = true;
  $('#annul-confirm').hidden = false;
  showStep('etape-recherche');
  $('#f-ref').focus({ preventScroll: true });
}

// ── Amorçage ────────────────────────────────────────────────────────────────

async function boot() {
  $('#annul-form').addEventListener('submit', rechercher);
  $('#annul-confirm').addEventListener('click', demanderConfirmation);
  $('#annul-yes').addEventListener('click', annuler);
  $('#annul-no').addEventListener('click', annulerConfirmation);
  $('#annul-back').addEventListener('click', revenirAuFormulaire);

  const prefilled = referenceFromUrl();
  if (prefilled) $('#f-ref').value = prefilled;

  await loadRestaurant();
  if (prefilled) {
    $('#f-tel').focus({ preventScroll: true });
  }
}

window.__annulation = { state, api };
boot();
