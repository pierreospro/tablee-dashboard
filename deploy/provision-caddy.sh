#!/usr/bin/env bash
# Déploie Tablée sur un serveur DÉJÀ en service, où Caddy tient le port 443.
#
#   bash deploy/provision-caddy.sh <hôte-public> [--root /srv/tablee] [--ref origin/main]
#
# Différence avec deploy/provision.sh (machine neuve) : on n'installe ni nginx,
# ni certbot, on ne touche pas au pare-feu, et surtout on n'écrase AUCUN site
# Caddy existant — on ajoute un bloc délimité par des marqueurs, remplacé à
# chaque exécution, et on redémarre caddy-studio.
#
# `--ref` déploie une révision précise au lieu de `origin/main` (cas d'une
# branche de correctif) ; la valeur est passée telle quelle à `git reset --hard`.
#
# Idempotent : relancé, il met à jour le code, réinstalle l'unité, redémarre le
# service et réécrit le bloc Caddy. var/ (base, secret, audit) n'est jamais
# touché : le seed ne tourne que si var/tablee.sqlite3 est absent.
set -euo pipefail

HOSTNAME_PUBLIC="${1:?usage: bash deploy/provision-caddy.sh <hôte-public> [--root …] [--ref …]}"
shift || true
APP_ROOT="/srv/tablee"
REF="origin/main"
REPO="https://github.com/pierreospro/tablee-dashboard.git"
CADDYFILE="/etc/caddy/Caddyfile"
SERVICE="caddy-studio"
MARK_START="# >>> tablee (bloc géré par deploy/provision-caddy.sh) >>>"
MARK_END="# <<< tablee <<<"

while [ $# -gt 0 ]; do
  case "$1" in
    --root) APP_ROOT="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "1/8 · paquets manquants"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv git sqlite3 curl >/dev/null
echo "python3 $(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])') · git $(git --version | awk '{print $3}')"

say "2/8 · utilisateur système et code dans $APP_ROOT"
id -u tablee >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin tablee
mkdir -p "$(dirname "$APP_ROOT")"
if [ -d "$APP_ROOT/.git" ]; then
  # git tourne en tant que `tablee` : le dépôt lui appartient, et root y verrait
  # une « dubious ownership » (refus de lecture depuis git 2.35).
  sudo -u tablee git -C "$APP_ROOT" fetch -q origin || true
  sudo -u tablee git -C "$APP_ROOT" reset -q --hard "$REF"
else
  git clone -q "$REPO" "$APP_ROOT"
  chown -R tablee:tablee "$APP_ROOT"
fi
mkdir -p "$APP_ROOT/var"
chown -R tablee:tablee "$APP_ROOT"
chmod 700 "$APP_ROOT/var"
echo "révision : $(sudo -u tablee git -C "$APP_ROOT" log --oneline -1)"

say "3/8 · environnement Python"
[ -d "$APP_ROOT/.venv" ] || sudo -u tablee python3 -m venv "$APP_ROOT/.venv"
sudo -u tablee "$APP_ROOT/.venv/bin/pip" install -q --upgrade pip
sudo -u tablee "$APP_ROOT/.venv/bin/pip" install -q -r "$APP_ROOT/deploy/requirements.txt"
echo "fastapi $(sudo -u tablee "$APP_ROOT/.venv/bin/python" -c 'import fastapi;print(fastapi.__version__)')"

say "4/8 · base de données"
if [ -f "$APP_ROOT/var/tablee.sqlite3" ]; then
  echo "base présente : conservée ($(sudo -u tablee sqlite3 "$APP_ROOT/var/tablee.sqlite3" 'select count(*) from reservations') réservations)"
else
  echo "base absente : initialisation"
  ( cd "$APP_ROOT" && sudo -u tablee .venv/bin/python server/seed_db.py >/dev/null )
  echo "base créée : $(sudo -u tablee sqlite3 "$APP_ROOT/var/tablee.sqlite3" 'select count(*) from reservations') réservations"
fi

say "5/8 · service systemd"
# Réglages locaux, hors dépôt : le chemin d'entrée de démonstration est un jeton
# secret, il ne doit pas être versionné (le dépôt est public).
mkdir -p /etc/tablee
chmod 700 /etc/tablee
if [ ! -f /etc/tablee/env ]; then
  JETON="demo-$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  printf '# Réglages de l’instance Tablée (hors dépôt).\n# Supprimer TABLEE_DEMO_PATH puis redémarrer le service referme l’accès de démonstration.\nTABLEE_DEMO_PATH=%s\n' "$JETON" > /etc/tablee/env
  chmod 600 /etc/tablee/env
  echo "jeton de démonstration généré dans /etc/tablee/env"
fi
DEMO_PATH=$(sed -n 's/^TABLEE_DEMO_PATH=//p' /etc/tablee/env)
install -m 644 "$APP_ROOT/deploy/tablee.service" /etc/systemd/system/tablee.service
systemctl daemon-reload
systemctl enable -q tablee
systemctl restart tablee
for _ in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8800/healthz >/dev/null 2>&1 && break
  sleep 1
done
if curl -fsS http://127.0.0.1:8800/healthz >/dev/null; then
  echo "uvicorn répond sur 127.0.0.1:8800"
else
  journalctl -u tablee -n 30 --no-pager
  exit 1
fi

say "6/8 · bloc Caddy pour https://$HOSTNAME_PUBLIC"
cp "$CADDYFILE" "$CADDYFILE.bak-$(date +%Y%m%d-%H%M%S)"
python3 - "$CADDYFILE" "$HOSTNAME_PUBLIC" "$MARK_START" "$MARK_END" <<'PY'
import sys, pathlib, re
path, host, start, end = sys.argv[1:5]
p = pathlib.Path(path)
txt = p.read_text(encoding="utf-8")
# On retire un éventuel bloc précédent (marqueurs), sans toucher au reste.
txt = re.sub(re.escape(start) + r".*?" + re.escape(end) + r"\n?", "", txt, flags=re.S)
bloc = f"""{start}
https://{host} {{
\tencode zstd gzip
\treverse_proxy 127.0.0.1:8800
}}
{end}
"""
txt = txt.rstrip("\n") + "\n\n" + bloc
p.write_text(txt, encoding="utf-8")
print("bloc écrit")
PY
caddy validate --config "$CADDYFILE" --adapter caddyfile 2>&1 | tail -2
systemctl restart "$SERVICE"
sleep 4
systemctl is-active "$SERVICE" || { journalctl -u "$SERVICE" -n 20 --no-pager; exit 1; }

say "7/8 · sauvegarde quotidienne"
# Une sauvegarde par jour, contrôlée à l'écriture, rétention 7 jours. Installée
# ici plutôt que laissée à la main : une base SQLite qui vit sur un seul disque
# sans copie est une panne qui attend son heure.
install -m 750 "$APP_ROOT/deploy/tablee-backup.sh" /usr/local/bin/tablee-backup.sh
ln -sf /usr/local/bin/tablee-backup.sh /etc/cron.daily/tablee-backup
if TABLEE_DB="$APP_ROOT/var/tablee.sqlite3" /usr/local/bin/tablee-backup.sh; then
  echo "première sauvegarde écrite dans /var/backups/tablee"
else
  echo "sauvegarde en échec — à corriger avant la première donnée réelle" >&2
fi
ls -1t /var/backups/tablee 2>/dev/null | head -3

say "8/8 · contrôles locaux à travers Caddy"
for path in /healthz / /admin/; do
  printf '%-12s ' "$path"
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' --resolve "$HOSTNAME_PUBLIC:443:127.0.0.1" "https://$HOSTNAME_PUBLIC$path"
done

say "Terminé"
cat <<EOF
  page publique : https://$HOSTNAME_PUBLIC/
  dashboard     : https://$HOSTNAME_PUBLIC/admin/        (connexion classique)
  démo sans mot de passe : https://$HOSTNAME_PUBLIC/${DEMO_PATH:-—}
  accès de démo : cat $APP_ROOT/var/demo-access.txt
  journal       : journalctl -u tablee -n 50 --no-pager
  sauvegardes   : /var/backups/tablee (cron.daily, rétention 7 jours)
EOF