// Utilitaires partagés : dates civiles locales (jamais d'UTC pour un jour de
// service), formats français, échappement HTML.

const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];
const MOIS_COURT = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
const JOURS = ['dimanche', 'lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi'];
const JOURS_COURT = ['dim.', 'lun.', 'mar.', 'mer.', 'jeu.', 'ven.', 'sam.'];

const pad = (n) => String(n).padStart(2, '0');

/** Date locale au format YYYY-MM-DD (pas de décalage UTC). */
export function isoLocal(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// Journée de référence imposée par le serveur (mode connecté uniquement).
let todayOverride = null;

/** Parse une date civile locale YYYY-MM-DD sans passer par UTC. */
export function parseISO(iso) {
  const [y, m, d] = String(iso).split('-').map(Number);
  return new Date(y, m - 1, d, 12, 0, 0, 0);
}

export function addDaysDate(date, n) {
  const d = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 12, 0, 0, 0);
  d.setDate(d.getDate() + n);
  return d;
}

export function isoAddDays(iso, n) {
  return isoLocal(addDaysDate(parseISO(iso), n));
}

export function todayISO() {
  // En mode connecté, la journée de référence est celle du serveur (fuseau du
  // restaurant) : à 00 h 10 à Rouen, un navigateur resté en UTC voit encore la
  // veille. Sans consigne, on garde la date locale du navigateur.
  return todayOverride || isoLocal(new Date());
}

/** Fixe (ou efface) la journée de référence fournie par le serveur. */
export function setTodayOverride(iso) {
  todayOverride = iso && /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso : null;
}

/** 'HH:MM' -> minutes depuis minuit. */
export function minutesOf(hhmm) {
  const [h, m] = String(hhmm).split(':').map(Number);
  return (h || 0) * 60 + (m || 0);
}

/** minutes -> 'HH:MM' (borné à 23:59). */
export function hhmm(min) {
  const v = Math.max(0, Math.min(24 * 60 - 1, Math.round(min)));
  return `${pad(Math.floor(v / 60))}:${pad(v % 60)}`;
}

export function isHHMM(s) {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(String(s).trim());
}

export function weekdayIndex(iso) {
  return parseISO(iso).getDay();
}

export function fmtDateLong(iso) {
  const d = parseISO(iso);
  return `${JOURS[d.getDay()]} ${d.getDate()} ${MOIS[d.getMonth()]} ${d.getFullYear()}`;
}

export function fmtDateMedium(iso) {
  const d = parseISO(iso);
  return `${JOURS_COURT[d.getDay()]} ${d.getDate()} ${MOIS_COURT[d.getMonth()]}`;
}

export function fmtDateNumeric(iso) {
  const [y, m, d] = String(iso).split('-');
  return `${d}/${m}/${y}`;
}

export function fmtDateTime(isoTs) {
  if (!isoTs) return '—';
  const d = new Date(isoTs);
  if (Number.isNaN(d.getTime())) return '—';
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} à ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const nfInt = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const nfEuro = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 2 });

export const fmtNum = (n) => nfInt.format(Number(n) || 0);
export const fmtDec = (n) => nf1.format(Number(n) || 0);
export const fmtEuro = (n) => nfEuro.format(Number(n) || 0);
export const fmtPct = (n, d = 0) => `${d ? nf1.format(Number(n) || 0) : nfInt.format(Number(n) || 0)} %`;

/** Échappement HTML systématique de toute donnée affichée. */
export function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/** Normalisation pour la recherche : sans accents, minuscules, chiffres seuls pour le téléphone. */
export function normalize(s) {
  return String(s ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

export function digitsOnly(s) {
  return String(s ?? '').replace(/\D+/g, '');
}

export function clamp(n, lo, hi) {
  return Math.min(hi, Math.max(lo, n));
}

/** Arrondi au pas de n minutes (pour placer une table « maintenant + 20 min »). */
export function roundTo(min, step = 5) {
  return Math.round(min / step) * step;
}

/** 'HH:MM' de l'heure courante. */
export function nowHHMM(now = new Date()) {
  return `${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

export function plural(n, sing, plur) {
  return `${nfInt.format(n)} ${n > 1 ? plur : sing}`;
}

export function sortByTime(list, key = 'heure') {
  return list.slice().sort((a, b) => minutesOf(a[key]) - minutesOf(b[key]));
}
