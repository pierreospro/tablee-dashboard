#!/usr/bin/env bash
# Déploie Tablée sur un serveur DÉJÀ en service, où Caddy tient le port 443.
#
#   bash deploy/provision-caddy.sh <hôte-public> [--root /srv/tablee]
#
# Différence avec deploy/provision.sh (machine neuve) : on n'installe ni nginx,
# ni certbot, on ne touche pas au pare-feu, et surtout on n'écrase AUCUN site
# Caddy existant — on ajoute un bloc délimité par des marqueurs, remplacé à
# chaque exécution, et on recharge caddy-studio.
#
# Idempotent : relancé, il met à jour le code, réinstalle l'unité, redémarre le
# service et réécrit le bloc Caddy. var/ (base, secret, audit) n'est jamais
# touché : le seed ne tourne que si var/tablee.sqlite3 est absent.
set -euo pipefail

HOSTNAME_PUBLIC="${1:?usage: bash deploy/provision-caddy.sh <hôte-public> [--root …]}"
shift || true
APP_ROOT="/srv/tablee"
REPO="https://github.com/pierreospro/tablee-dashboard.git"
CADDYFILE="/etc/caddy/Caddyfile"
SERVICE="caddy-studio"
MARK_START="# >>> tablee (bloc géré par deploy/provision-caddy.sh) >>>"
MARK_END="# <<< tablee <<<"

while [ $# -gt 0 ]; do
  case "$1" in
    --root) APP_ROOT="$2"; shift 2 ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

say "1/7 · paquets manquants"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3-venv git sqlite3 curl >/dev/null
echo "python3 $(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])') · git $(git --version | awk '{print $3}')"

say "2/7 · utilisateur système et code dans $APP_ROOT"
id -u tablee >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin tablee
mkdir -p "$(dirname "$APP_ROOT")"
if [ -d "$APP_ROOT/.git" ]; then
  git -C "$APP_ROOT" fetch -q origin
  git -C "$APP_ROOT" reset -q --hard origin/main
else
  git clone -q "$REPO" "$APP_ROOT"
fi
mkdir -p "$APP_ROOT/var"
chown -R tablee:tablee "$APP_ROOT"
chmod 700 "$APP_ROOT/var"
echo "révision : $(git -C "$APP_ROOT" log --oneline -1)"

say "3/7 · environnement Python"
[ -d "$APP_ROOT/.venv" ] || sudo -u tablee python3 -m venv "$APP_ROOT/.venv"
sudo -u tablee "$APP_ROOT/.venv/bin/pip" install -q --upgrade pip
sudo -u tablee "$APP_ROOT/.venv/bin/pip" install -q -r "$APP_ROOT/deploy/requirements.txt"
echo "fastapi $(sudo -u tablee "$APP_ROOT/.venv/bin/python" -c 'import fastapi;print(fastapi.__version__)')"

say "4/7 · base de données"
if [ -f "$APP_ROOT/var/tablee.sqlite3" ]; then
  echo "base présente : conservée ($(sudo -u tablee sqlite3 "$APP_ROOT/var/tablee.sqlite3" 'select count(*) from reservations') réservations)"
else
  echo "base absente : initialisation"
  ( cd "$APP_ROOT" && sudo -u tablee .venv/bin/python server/seed_db.py >/dev/null )
  echo "base créée : $(sudo -u tablee sqlite3 "$APP_ROOT/var/tablee.sqlite3" 'select count(*) from reservations') réservations"
fi

say "5/7 · service systemd"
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

say "6/7 · bloc Caddy pour https://$HOSTNAME_PUBLIC"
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

say "7/7 · contrôles locaux à travers Caddy"
for path in /healthz / /admin/; do
  printf '%-12s ' "$path"
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' --resolve "$HOSTNAME_PUBLIC:443:127.0.0.1" "https://$HOSTNAME_PUBLIC$path"
done

say "Terminé"
cat <<EOF
  page publique : https://$HOSTNAME_PUBLIC/
  dashboard     : https://$HOSTNAME_PUBLIC/admin/
  accès de démo : cat $APP_ROOT/var/demo-access.txt
  journal       : journalctl -u tablee -n 50 --no-pager
EOF