#!/usr/bin/env bash
# Installe Tablée sur une instance Vultr fraîche (Ubuntu 24.04).
#
#   bash deploy/provision.sh <IP> [--domain reservation.seinely.com] [--no-tls]
#
# Le script est idempotent : relancé sur une machine déjà configurée, il met à
# jour le code, réinstalle les unités et redémarre le service sans casser la
# base. Il ne touche jamais à var/ (base SQLite, secret de session, audit).
#
# Ce qu'il fait, dans l'ordre :
#   1. paquets (nginx, certbot, python3-venv, git, ufw, sqlite3)
#   2. utilisateur système `tablee` (sans shell) + clone du dépôt dans /srv/tablee
#   3. venv + dépendances épinglées (deploy/requirements.txt)
#   4. base de démonstration si absente (server/seed_db.py)
#   5. unité systemd durcie + nginx en reverse-proxy
#   6. pare-feu (22/80/443), certificate TLS Let's Encrypt, redirection 80→443
#
set -euo pipefail

IP="${1:?usage: bash deploy/provision.sh <IP> [--domain …] [--no-tls]}"
shift || true
DOMAIN="reservation.seinely.com"
TLS=1
while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN="$2"; shift 2 ;;
    --no-tls) TLS=0; shift ;;
    *) echo "option inconnue : $1" >&2; exit 2 ;;
  esac
done

SSH_KEY="${SSH_KEY:-/root/.ssh/gcp_seinely}"
SSH_OPTS=(-i "$SSH_KEY" -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10)
LOCAL_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CERT_EMAIL="${CERT_EMAIL:-pierre.quillet@seinely.com}"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
remote() { ssh "${SSH_OPTS[@]}" "root@$IP" "$@"; }

say "1/6 · attente de SSH sur $IP"
for i in $(seq 1 60); do
  # Au premier démarrage le port 22 refuse pendant 1 à 3 minutes.
  if ssh "${SSH_OPTS[@]}" -o BatchMode=yes "root@$IP" true 2>/dev/null; then
    echo "SSH disponible (tentative $i)"; break
  fi
  [ "$i" -eq 60 ] && { echo "SSH injoignable après 5 min" >&2; exit 1; }
  sleep 5
done

say "2/6 · paquets système"
remote 'export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq nginx certbot python3-certbot-nginx python3-venv git sqlite3 ufw >/dev/null'

say "3/6 · utilisateur et code"
remote 'id -u tablee >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin tablee
mkdir -p /srv
if [ -d /srv/tablee/.git ]; then
  cd /srv/tablee && git fetch -q origin && git reset -q --hard origin/main
else
  git clone -q https://github.com/pierreospro/tablee-dashboard.git /srv/tablee
fi
mkdir -p /srv/tablee/var && chown -R tablee:tablee /srv/tablee && chmod 700 /srv/tablee/var
cd /srv/tablee && git log --oneline -1'

say "4/6 · environnement Python et base"
remote 'cd /srv/tablee
[ -d .venv ] || sudo -u tablee python3 -m venv .venv
sudo -u tablee .venv/bin/pip install -q --upgrade pip
sudo -u tablee .venv/bin/pip install -q -r deploy/requirements.txt
if [ ! -f var/tablee.sqlite3 ]; then
  echo "base absente : initialisation"
  sudo -u tablee .venv/bin/python server/seed_db.py
else
  echo "base présente : conservée ($(sudo -u tablee sqlite3 var/tablee.sqlite3 "select count(*) from reservations") réservations)"
fi'

say "5/6 · service systemd et nginx"
remote 'install -m 644 /srv/tablee/deploy/tablee.service /etc/systemd/system/tablee.service
systemctl daemon-reload
systemctl enable -q tablee
systemctl restart tablee
for i in $(seq 1 30); do
  curl -fsS http://127.0.0.1:8800/healthz >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS http://127.0.0.1:8800/healthz >/dev/null && echo "uvicorn répond" || { journalctl -u tablee -n 30 --no-pager; exit 1; }

cat > /etc/nginx/sites-available/tablee <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name '"$DOMAIN"';

    client_max_body_size 1m;

    # Healthcheck non journalisé (utilisé par la supervision).
    location = /healthz {
        proxy_pass http://127.0.0.1:8800/healthz;
        access_log off;
    }

    location / {
        proxy_pass http://127.0.0.1:8800;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 30s;
        proxy_connect_timeout 5s;
    }
}
NGINX
ln -sf /etc/nginx/sites-available/tablee /etc/nginx/sites-enabled/tablee
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx && echo "nginx configuré"

ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null
echo "pare-feu : $(ufw status | head -1)"'

if [ "$TLS" -eq 1 ]; then
  say "6/6 · certificat TLS (Let\'s Encrypt) pour $DOMAIN"
  # certbot échoue si le DNS ne pointe pas encore sur cette IP : le message
  # est alors explicite et la relance est sans risque.
  if remote "certbot --nginx -d $DOMAIN --non-interactive --agree-tos -m $CERT_EMAIL --redirect --keep-until-expiring"; then
    echo "TLS installé"
    remote "systemctl reload nginx; curl -fsS -o /dev/null -w 'https local : %{http_code}\n' https://$DOMAIN/healthz --resolve $DOMAIN:443:127.0.0.1"
  else
    echo "TLS non installé — vérifier que $DOMAIN pointe bien sur $IP (dig +short $DOMAIN)." >&2
    exit 3
  fi
else
  say "6/6 · TLS ignoré (--no-tls)"
fi

say "Terminé"
cat <<EOF
  page publique : http(s)://$DOMAIN/
  dashboard     : http(s)://$DOMAIN/admin/
  santé         : http(s)://$DOMAIN/healthz
  accès de démo : ssh ${SSH_OPTS[*]} root@$IP 'cat /srv/tablee/var/demo-access.txt'
EOF