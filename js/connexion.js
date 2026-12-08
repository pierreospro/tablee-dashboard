// Connexion au dashboard connecté.
//
// Le mot de passe ne transite que vers /api/auth/login (même origine), n'est
// jamais stocké côté navigateur, et le serveur répond par un cookie HttpOnly.

const form = document.getElementById('login-form');
const emailInput = document.getElementById('email');
const passwordInput = document.getElementById('motdepasse');
const errorBox = document.getElementById('error');
const submitButton = document.getElementById('submit');

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = !message;
}

/** N'accepte qu'un retour interne au dashboard (pas d'URL externe). */
function safeSuite() {
  const raw = new URLSearchParams(location.search).get('suite') || '';
  if (raw.startsWith('/admin') && !raw.startsWith('//')) return raw;
  return '/admin/';
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  showError('');
  const email = emailInput.value.trim();
  const motdepasse = passwordInput.value;
  if (!email || !motdepasse) {
    showError('Renseignez votre email et votre mot de passe.');
    (email ? passwordInput : emailInput).focus();
    return;
  }

  submitButton.disabled = true;
  submitButton.textContent = 'Connexion…';
  try {
    const response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      credentials: 'same-origin',
      cache: 'no-store',
      body: JSON.stringify({ email, motdepasse }),
    });
    if (response.status === 204) {
      location.replace(safeSuite());
      return;
    }
    let body = null;
    try {
      body = await response.json();
    } catch (err) {
      body = null;
    }
    showError((body && body.erreur) || `Connexion impossible (erreur ${response.status}).`);
    passwordInput.value = '';
    passwordInput.focus();
  } catch (err) {
    showError('Le serveur ne répond pas. Vérifiez que le service est démarré.');
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = 'Se connecter';
  }
});