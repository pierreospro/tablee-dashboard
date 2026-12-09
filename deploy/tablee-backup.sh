#!/usr/bin/env bash
# Sauvegarde quotidienne de la base Tablée (SQLite).
#
# `.backup` produit une copie cohérente même si le service écrit pendant la copie
# (contrairement à un simple `cp`, qui peut capturer un fichier à moitié écrit).
# Rétention : 7 fichiers, dans /var/backups/tablee (hors du dépôt et hors de var/).
#
# Installation : /etc/cron.daily/tablee-backup (voir deploy/provision-caddy.sh).
# Restauration : arrêter le service, remplacer /srv/tablee/var/tablee.sqlite3 par
# la copie, redémarrer. Le secret de session (var/secret.key) n'est pas dans la
# sauvegarde : les sessions en cours survivent, ce qui est sans conséquence ici.
set -euo pipefail

DB="${TABLEE_DB:-/srv/tablee/var/tablee.sqlite3}"
DIR="${TABLEE_BACKUP_DIR:-/var/backups/tablee}"
RETENTION_JOURS="${TABLEE_BACKUP_RETENTION:-7}"

mkdir -p "$DIR"
[ -f "$DB" ] || exit 0

OUT="$DIR/tablee-$(date +%F).sqlite3"
sqlite3 "$DB" ".backup '$OUT'"

# Contrôle immédiat : une sauvegarde illisible est pire que pas de sauvegarde.
sqlite3 "$OUT" "pragma integrity_check;" | grep -qx ok
sqlite3 "$OUT" "select count(*) from reservations;" >/dev/null

find "$DIR" -name "tablee-*.sqlite3" -mtime "+$RETENTION_JOURS" -delete
ls -1t "$DIR" | tail -n +$((RETENTION_JOURS + 1)) | while read -r vieux; do rm -f "$DIR/$vieux"; done
