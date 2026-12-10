"""Application FastAPI de Tablée : API JSON, page publique, dashboard connecté.

Un seul processus, même origine, aucun CORS :
    /            page publique de réservation
    /annulation  page publique d'annulation (référence + téléphone)
    /admin/      dashboard existant (même interface) en mode connecté
    /api/*       API JSON
    /healthz     {"ok": true}

Sécurité : cookie de session HttpOnly/SameSite=Lax, CSP restrictive, en-têtes
anti-sniffing, écritures réservées au staff, rate limit sur la création.
"""

from __future__ import annotations

import logging
import mimetypes
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, booking, db
from .models import AnnulationIn, ClientIn, LoginIn, ParametresIn, ReservationIn, TransitionIn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tablee")

ROOT = Path(__file__).resolve().parent.parent

# StaticFiles s'appuie sur mimetypes : sans cet enregistrement, un .woff2
# part en application/octet-stream (certains proxies le refusent).
mimetypes.add_type("font/woff2", ".woff2")

# Entrée de démonstration sans mot de passe : chemin secret, seulement si la
# variable est posée dans l'environnement du service (jamais dans le dépôt).
# Vide = comportement de production normal (login obligatoire).
DEMO_PATH = (os.environ.get("TABLEE_DEMO_PATH") or "").strip().strip("/")
PUBLIC_INDEX = ROOT / "public" / "index.html"
ANNULATION_PAGE = ROOT / "public" / "annulation.html"
LOGIN_PAGE = ROOT / "admin" / "connexion.html"

CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "object-src 'none'"
)


def build_admin_shell() -> str:
    """Sert le dashboard existant sur /admin/ sans en dupliquer le HTML.

    Les chemins d'assets deviennent absolus (le document vit dans /admin/) et
    `data-api="live"` force le mode connecté dans `js/store.js`. Le fichier
    index.html du dépôt reste, lui, strictement inchangé pour GitHub Pages.
    """
    html = (ROOT / "index.html").read_text("utf-8")
    if 'href="./css/app.css"' not in html or 'src="./js/app.js"' not in html or "<body>" not in html:
        raise RuntimeError("index.html a changé de structure : adaptation de /admin/ à revoir.")
    html = html.replace('href="./css/app.css"', 'href="/css/app.css"')
    html = html.replace('src="./js/app.js"', 'src="/js/app.js"')
    return html.replace("<body>", '<body data-api="live">', 1)


ADMIN_SHELL = build_admin_shell()


# ── Application ─────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Vérifie le schéma au démarrage (l'ancien `@app.on_event` est déprécié).

    La base n'est pas créée ici : `server/run.sh` lance `server/seed_db.py`
    quand elle manque. On se contente de garantir les tables et de prévenir
    clairement si l'établissement n'est pas amorcé.
    """
    with db.session() as conn:
        db.init_schema(conn)
        if not db.is_seeded(conn):
            log.warning("Base vide : lancez `python3 server/seed_db.py` avant d'utiliser l'API.")
    yield


app = FastAPI(
    title="Tablée — réservation et dashboard",
    version="0.4.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Referrer-Policy"] = "no-referrer"
    headers["X-Frame-Options"] = "DENY"
    headers["Content-Security-Policy"] = CSP
    headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if request.url.path.startswith("/api/"):
        headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(booking.ApiError)
async def api_error_handler(request: Request, exc: booking.ApiError):
    payload: dict[str, Any] = {"erreur": exc.message}
    for key, value in exc.extra.items():
        if key != "retryAfter":
            payload[key] = value
    headers = {}
    if exc.status == 429:
        headers["Retry-After"] = str(exc.extra.get("retryAfter", 60))
    return JSONResponse(payload, status_code=exc.status, headers=headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    location = ""
    if errors:
        # Seuls les noms de champs sont repris : sur un JSON malformé, Pydantic
        # renvoie un index numérique (« 1 »), qui ne désigne aucun champ et
        # n'aiderait pas le client.
        location = ".".join(
            str(part) for part in errors[0].get("loc", []) if isinstance(part, str) and part not in ("body", "query", "path")
        )
    suffix = f" (champ « {location} »)" if location else ""
    return JSONResponse(
        {"erreur": f"Requête illisible{suffix} : vérifiez les données envoyées."},
        status_code=422,
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api/"):
        messages = {
            401: "Authentification requise.",
            404: "Ressource inconnue.",
            405: "Méthode non autorisée sur cette route.",
            429: "Trop de demandes.",
        }
        return JSONResponse(
            {"erreur": messages.get(exc.status_code, str(exc.detail))},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )
    return PlainTextResponse(str(exc.detail), status_code=exc.status_code)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    log.exception("Erreur non gérée sur %s", request.url.path)
    return JSONResponse({"erreur": "Erreur interne du serveur. Réessayez dans un instant."}, status_code=500)


# ── Garde-fous ──────────────────────────────────────────────────────────────


TRUSTED_PROXIES = {
    ip.strip()
    for ip in (os.environ.get("TABLEE_TRUSTED_PROXIES") or "").split(",")
    if ip.strip()
}


def client_ip(request: Request) -> str:
    """Adresse utilisée comme clé de rate limit.

    `X-Forwarded-For` n'est lu que si la connexion vient d'un proxy déclaré
    (`TABLEE_TRUSTED_PROXIES`, liste d'IP séparées par des virgules). Sinon un
    client peut envoyer un en-tête différent à chaque requête et obtenir un
    compteur neuf à chaque fois : le limiteur ne limite plus rien.

    Derrière un proxy unique, c'est le **dernier** maillon qui fait foi : Caddy
    ajoute l'adresse du pair qu'il voit en fin de liste, donc les valeurs
    fournies par le client restent à sa gauche et ne peuvent pas être choisies.
    """
    peer = (request.client.host if request.client else "") or "inconnu"
    if peer not in TRUSTED_PROXIES:
        return peer[:64]
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        last = forwarded.split(",")[-1].strip()
        if last:
            return last[:64]
    return peer[:64]


_HITS: dict[str, deque[float]] = {}
# Plafond de seaux conservés : sans purge, un afflux d'adresses (même limité
# aux pairs réels) ferait croître le dictionnaire indéfiniment.
_HITS_MAX_CLIENTS = 10_000


def rate_limit(request: Request, limit: int = 10, window: float = 60.0, scope: str = "resa") -> None:
    key = f"{scope}:{client_ip(request)}"
    now = time.monotonic()
    if len(_HITS) >= _HITS_MAX_CLIENTS:
        for stale in [name for name, hits in _HITS.items() if not hits or now - hits[-1] > window]:
            _HITS.pop(stale, None)
    bucket = _HITS.setdefault(key, deque())
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= limit:
        retry = max(1, int(window - (now - bucket[0])) + 1)
        raise booking.ApiError(
            429,
            "Trop de demandes envoyées depuis cet appareil. Réessayez dans une minute.",
            extra={"retryAfter": retry},
        )
    bucket.append(now)


def is_https(request: Request) -> bool:
    """Vrai si la requête arrive réellement en HTTPS (directement ou via proxy de confiance)."""
    if request.url.scheme == "https":
        return True
    peer = (request.client.host if request.client else "") or ""
    if peer not in TRUSTED_PROXIES:
        return False
    proto = request.headers.get("x-forwarded-proto", "").split(",")[-1].strip().lower()
    return proto == "https"


def staff_from_request(request: Request) -> dict[str, Any] | None:
    payload = auth.read_session(request.cookies.get(auth.COOKIE_NAME))
    if not payload:
        return None
    with db.session() as conn:
        row = db.one(conn, "SELECT email, nom FROM staff WHERE email = ?", (payload["sub"],))
    return {"email": row["email"], "nom": row["nom"]} if row else None


def require_staff(request: Request) -> dict[str, Any]:
    staff = staff_from_request(request)
    if not staff:
        raise booking.ApiError(401, "Session requise : connectez-vous sur /admin/connexion.")
    return staff


# ── API publique ────────────────────────────────────────────────────────────


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.get("/api/restaurant")
def api_restaurant(response: Response) -> dict[str, Any]:
    with db.session() as conn:
        body = booking.get_restaurant(conn)
    response.headers["Cache-Control"] = "public, max-age=60"
    return body


@app.get("/api/disponibilites")
def api_disponibilites(date: str = Query(default=""), couverts: str = Query(default="2")) -> dict[str, Any]:
    date_iso = booking.parse_date(date) if date else booking.today_iso()
    try:
        party = int(str(couverts).strip())
    except (TypeError, ValueError) as exc:
        raise booking.ApiError(422, "Le nombre de couverts doit être un nombre entier.") from exc
    if not 1 <= party <= booking.MAX_COUVERTS:
        raise booking.ApiError(422, f"Le nombre de couverts doit être compris entre 1 et {booking.MAX_COUVERTS}.")
    with db.session() as conn:
        return booking.availability(conn, date_iso, party)


@app.post("/api/reservations", status_code=201)
def api_create_reservation(request: Request, response: Response, payload: ReservationIn = Body(...)) -> dict[str, Any]:
    rate_limit(request, limit=10, window=60.0, scope="resa")
    with db.session() as conn:
        status, body = booking.create_reservation(conn, payload)
        restaurant = booking.get_restaurant(conn)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    if status == 201:
        booking.audit("resa.en_ligne", body["id"], "site public", f"{body['reference']} {body['date']} {body['heure']}")
    return {**body, "restaurant": restaurant["nom"]}


@app.post("/api/annulation/verification")
def api_annulation_verification(
    request: Request, response: Response, payload: AnnulationIn = Body(...)
) -> dict[str, Any]:
    """Récapitulatif en lecture seule : rien n'est annulé à ce stade.

    Même limiteur que la création (10/min/IP) : un attaquant ne peut pas
    énumérer des références au-delà d'une rafale, et le couple
    référence/téléphone doit de toute façon correspondre.
    """
    rate_limit(request, limit=10, window=60.0, scope="annulation")
    with db.session() as conn:
        body = booking.cancel_lookup(conn, payload)
    response.headers["Cache-Control"] = "no-store"
    return body


@app.post("/api/annulation")
def api_annulation(request: Request, response: Response, payload: AnnulationIn = Body(...)) -> dict[str, Any]:
    rate_limit(request, limit=10, window=60.0, scope="annulation")
    with db.session() as conn:
        body = booking.cancel_booking(conn, payload)
    response.headers["Cache-Control"] = "no-store"
    return body


# ── Authentification ────────────────────────────────────────────────────────


@app.post("/api/auth/login", status_code=204)
def api_login(request: Request, response: Response, payload: LoginIn = Body(...)):
    rate_limit(request, limit=8, window=60.0, scope="login")
    email = (payload.email or "").strip().lower()
    password = payload.motdepasse or ""
    with db.session() as conn:
        row = db.one(conn, "SELECT * FROM staff WHERE lower(email) = ?", (email,))
    if row:
        matched = auth.verify_password(row["password_hash"], password)
    else:
        # Même coût de calcul qu'une vérification réelle : la durée de la
        # réponse ne doit pas révéler quels emails existent en base.
        matched = auth.verify_dummy(password)
    if not row or not matched:
        booking.audit("auth.echec", "-", email or "-", client_ip(request))
        raise booking.ApiError(401, "Identifiants incorrects.")
    auth.set_session_cookie(response, auth.make_session(row["email"]), is_https(request))
    booking.audit("auth.connexion", "-", row["email"], client_ip(request))
    response.status_code = 204
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/auth/logout", status_code=204)
def api_logout(request: Request, response: Response):
    staff = staff_from_request(request)
    auth.clear_session_cookie(response)
    if staff:
        booking.audit("auth.deconnexion", "-", staff["email"], client_ip(request))
    response.status_code = 204
    return response


@app.get("/api/auth/moi")
def api_moi(staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    return {"email": staff["email"], "nom": staff["nom"]}


# ── API staff ───────────────────────────────────────────────────────────────


@app.get("/api/admin/etat")
def api_admin_state(staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    with db.session() as conn:
        return booking.dashboard_state(conn)


@app.get("/api/admin/reservations")
def api_admin_reservations(
    filtre: str = Query(default="toutes"),
    statut: str = Query(default=""),
    q: str = Query(default=""),
    page: int = Query(default=1),
    staff: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    with db.session() as conn:
        return booking.admin_reservations(conn, filtre=filtre, statut=statut, q=q, page=page)


@app.get("/api/admin/reservations/{resa_id}")
def api_admin_reservation(resa_id: str, staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    with db.session() as conn:
        return booking.resa_detail(conn, resa_id)


@app.patch("/api/admin/reservations/{resa_id}")
def api_admin_patch_reservation(
    resa_id: str,
    payload: TransitionIn = Body(...),
    staff: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    with db.session() as conn:
        return booking.transition(conn, resa_id, payload.action, payload.motif, staff["email"])


@app.get("/api/admin/clients")
def api_admin_clients(staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    with db.session() as conn:
        return booking.clients_list(conn)


@app.patch("/api/admin/clients/{client_id}")
def api_admin_patch_client(
    client_id: str,
    payload: ClientIn = Body(...),
    staff: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    with db.session() as conn:
        return booking.update_client(conn, client_id, payload, staff["email"])


@app.get("/api/admin/stats")
def api_admin_stats(jours: int = Query(default=30), staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    with db.session() as conn:
        return booking.stats(conn, jours)


@app.get("/api/admin/parametres")
def api_admin_parametres(staff: dict[str, Any] = Depends(require_staff)) -> dict[str, Any]:
    with db.session() as conn:
        return booking.get_restaurant(conn)


@app.patch("/api/admin/parametres")
def api_admin_patch_parametres(
    payload: ParametresIn = Body(...),
    staff: dict[str, Any] = Depends(require_staff),
) -> dict[str, Any]:
    with db.session() as conn:
        return booking.update_restaurant(conn, payload, staff["email"])


# ── Pages ───────────────────────────────────────────────────────────────────


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, must-revalidate"


@app.get("/", response_class=HTMLResponse)
def page_publique(response: Response):
    no_store(response)
    return FileResponse(PUBLIC_INDEX, media_type="text/html; charset=utf-8")


@app.get("/annulation", response_class=HTMLResponse)
def page_annulation(response: Response):
    no_store(response)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return FileResponse(ANNULATION_PAGE, media_type="text/html; charset=utf-8", headers=dict(response.headers))


@app.get("/espace-restaurant")
def espace_restaurant(request: Request):
    """Cible du lien « Espace du restaurant » de la page publique.

    - Mode démonstration ouverte (`TABLEE_DEMO_PATH` défini) : on renvoie vers le
      chemin secret, qui ouvre une session sans mot de passe.
    - Sinon : page de connexion habituelle.
    """
    if DEMO_PATH:
        return RedirectResponse(f"/{DEMO_PATH}", status_code=303)
    return RedirectResponse("/admin/connexion", status_code=303)


if DEMO_PATH:
    @app.get("/" + DEMO_PATH, include_in_schema=False)
    def demo_entree(request: Request):
        """Entrée de démonstration : ouvre une session réelle, sans mot de passe.

        Volontairement limité à un chemin non devinable, porté par une variable
        d'environnement (jamais commitée). L'API n'est pas contournée pour
        autant : c'est une vraie session signée qui est émise, donc tout le code
        d'authentification et d'audit reste sur le chemin. Retirer la variable
        et redémarrer le service referme l'accès immédiatement.
        """
        with db.session() as conn:
            row = db.one(conn, "SELECT email FROM staff ORDER BY email LIMIT 1")
        if not row:
            raise booking.ApiError(503, "Aucun compte staff : démonstration indisponible.")
        resp = RedirectResponse("/admin/", status_code=303)
        auth.set_session_cookie(resp, auth.make_session(row["email"]), is_https(request))
        booking.audit("auth.demo", "-", row["email"], client_ip(request))
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp


@app.get("/admin", include_in_schema=False)
def admin_redirect():
    return RedirectResponse("/admin/", status_code=307)


@app.get("/admin/", response_class=HTMLResponse)
def page_admin(request: Request, response: Response):
    if not staff_from_request(request):
        return RedirectResponse("/admin/connexion?suite=/admin/", status_code=303)
    no_store(response)
    return HTMLResponse(ADMIN_SHELL, headers=dict(response.headers))


@app.get("/admin/connexion", response_class=HTMLResponse)
def page_connexion(request: Request, response: Response):
    if staff_from_request(request):
        return RedirectResponse("/admin/", status_code=303)
    no_store(response)
    return FileResponse(LOGIN_PAGE, media_type="text/html; charset=utf-8", headers=dict(response.headers))


# ── Statique (montages explicites : var/ n'est jamais servi) ────────────────


@app.get("/robots.txt")
def robots() -> Response:
    """Règles d'indexation du site connecté.

    Le fichier existe à la racine du dépôt (pour GitHub Pages) mais le serveur
    FastAPI ne sert que les montages déclarés : sans cette route, `/robots.txt`
    répondait 404 et les moteurs n'avaient aucune consigne.
    """
    return FileResponse(
        ROOT / "robots.txt",
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# Une sonde de supervision interroge souvent l'URL en HEAD : FastAPI ne
# rattache pas HEAD à une route GET, ces réponses explicites évitent un 405
# trompeur (« service indisponible ») sur les pages et la santé.
def _head_only(media_type: str) -> Response:
    return Response(status_code=200, media_type=media_type, headers={"Cache-Control": "no-store"})


@app.head("/healthz", include_in_schema=False)
def head_healthz() -> Response:
    return _head_only("application/json")


@app.head("/", include_in_schema=False)
def head_root() -> Response:
    return _head_only("text/html; charset=utf-8")


@app.head("/annulation", include_in_schema=False)
def head_annulation() -> Response:
    return _head_only("text/html; charset=utf-8")


@app.head("/robots.txt", include_in_schema=False)
def head_robots() -> Response:
    return _head_only("text/plain; charset=utf-8")


app.mount("/css", StaticFiles(directory=ROOT / "css"), name="css")
app.mount("/js", StaticFiles(directory=ROOT / "js"), name="js")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.mount("/data", StaticFiles(directory=ROOT / "data"), name="data")
app.mount("/public", StaticFiles(directory=ROOT / "public"), name="public")
