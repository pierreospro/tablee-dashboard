"""Authentification du personnel : mot de passe haché et sessions signées.

• Mot de passe : PBKDF2-HMAC-SHA256, sel aléatoire de 16 octets, 260 000
  itérations (au-dessus du minimum de 200 000 exigé).
• Session : identifiant aléatoire de 32 octets + signature HMAC-SHA256 sur
  `sid.payload`, transmise dans un cookie HttpOnly / SameSite=Lax / Path=/,
  valable 12 h. Aucun état serveur : la signature suffit, et le compte est
  revérifié en base à chaque requête (supprimer le compte invalide la session).
• Le secret de signature vit dans var/secret.key (0600, hors dépôt) : il
  survit aux redémarrages, donc les sessions aussi.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from . import db

ITERATIONS = 260_000
SALT_BYTES = 16
SESSION_BYTES = 32
SESSION_TTL = 12 * 3600
COOKIE_NAME = "tablee_session"
SECRET_PATH = db.VAR_DIR / "secret.key"

_secret_cache: bytes | None = None


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def secret_key() -> bytes:
    """Clé HMAC partagée, créée au premier démarrage (fichier 0600)."""
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache
    path = Path(SECRET_PATH)
    if path.exists():
        raw = bytes.fromhex(path.read_text("ascii").strip())
        if len(raw) < 32:
            raise RuntimeError("var/secret.key est trop court : supprimez-le pour le régénérer.")
    else:
        raw = secrets.token_bytes(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw.hex(), "ascii")
        os.chmod(path, 0o600)
    _secret_cache = raw
    return raw


# ── Mots de passe ────────────────────────────────────────────────────────────


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    if not password or len(password) < 8:
        raise ValueError("Mot de passe trop court (8 caractères minimum).")
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64(salt)}${_b64(digest)}"


def verify_password(stored: str, password: str) -> bool:
    """Compare en temps constant ; toute anomalie de format vaut échec."""
    try:
        algo, rounds, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = _unb64(salt_b64)
        expected = _unb64(hash_b64)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(rounds))
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError):
        return False


_dummy_hash: str | None = None


def verify_dummy(password: str) -> bool:
    """Coût équivalent à une vérification réelle, pour un compte inexistant.

    Sans cela, une réponse « identifiants incorrects » arrive plus vite quand
    l'email n'existe pas (aucun PBKDF2 lancé) : le temps de réponse dit quels
    comptes existent. Le résultat est toujours False.
    """
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("compte-inexistant-mot-de-passe", iterations=ITERATIONS)
    verify_password(_dummy_hash, password)
    return False


# ── Sessions ─────────────────────────────────────────────────────────────────


def make_session(email: str, ttl: int = SESSION_TTL) -> str:
    sid = secrets.token_bytes(SESSION_BYTES)
    payload = json.dumps(
        {"sub": email, "iat": int(time.time()), "exp": int(time.time()) + ttl},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    signed = _b64(sid) + "." + _b64(payload)
    sig = hmac.new(secret_key(), signed.encode("ascii"), hashlib.sha256).digest()
    return signed + "." + _b64(sig)


def read_session(token: str | None) -> dict | None:
    """Renvoie la charge utile si la signature et l'expiration sont valides."""
    if not token or token.count(".") != 2:
        return None
    signed, sig_b64 = token.rsplit(".", 1)
    try:
        expected = hmac.new(secret_key(), signed.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig_b64)):
            return None
        sid_b64, payload_b64 = signed.split(".", 1)
        if len(_unb64(sid_b64)) != SESSION_BYTES:
            return None
        payload = json.loads(_unb64(payload_b64))
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    if int(payload.get("exp", 0)) <= int(time.time()):
        return None
    return payload


def set_session_cookie(response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")
