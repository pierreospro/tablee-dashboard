"""Requêtes SQL directes de contrôle sur var/tablee.sqlite3.

Usage : python3 tools/check_sql.py
Affiche des chiffres bruts comparables aux agrégats de l'API, et les anomalies
éventuelles (réservations orphelines, doublons, occupations incohérentes).
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    TODAY = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
except Exception:  # pragma: no cover
    TODAY = datetime.now().date().isoformat()

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "var" / "tablee.sqlite3"

QUERIES = [
    ("réservations par statut", "SELECT statut, COUNT(*) AS n, SUM(couverts) AS couverts FROM reservations GROUP BY statut ORDER BY statut"),
    ("couverts confirmés (statuts comptés)", "SELECT COUNT(*) AS n, COALESCE(SUM(couverts),0) AS couverts FROM reservations WHERE statut IN ('confirmee','terminee')"),
    (f"couverts du jour ({TODAY}, fuseau restaurant)", f"SELECT COALESCE(SUM(couverts),0) AS couverts FROM reservations WHERE date = '{TODAY}' AND statut IN ('confirmee','terminee')"),
    ("réservations orphelines (client absent)", "SELECT COUNT(*) AS n FROM reservations r LEFT JOIN clients c ON c.id = r.client_id WHERE c.id IS NULL"),
    ("réservations sans aucune table", "SELECT COUNT(*) AS n FROM reservations r WHERE r.statut IN ('attente','confirmee','terminee') AND NOT EXISTS (SELECT 1 FROM resa_tables rt WHERE rt.resa_id = r.id)"),
    ("table occupée deux fois au même créneau", """
        SELECT COUNT(*) AS n FROM (
          SELECT a.resa_id AS r1, b.resa_id AS r2
          FROM resa_tables a
          JOIN reservations ra ON ra.id = a.resa_id
          JOIN resa_tables b ON b.table_id = a.table_id AND b.resa_id > a.resa_id
          JOIN reservations rb ON rb.id = b.resa_id
          WHERE ra.date = rb.date
            AND ra.statut IN ('attente','confirmee','terminee')
            AND rb.statut IN ('attente','confirmee','terminee')
            AND (CAST(substr(ra.heure,1,2) AS INTEGER) * 60 + CAST(substr(ra.heure,4,2) AS INTEGER))
                < (CAST(substr(rb.heure,1,2) AS INTEGER) * 60 + CAST(substr(rb.heure,4,2) AS INTEGER)) + 90
            AND (CAST(substr(rb.heure,1,2) AS INTEGER) * 60 + CAST(substr(rb.heure,4,2) AS INTEGER))
                < (CAST(substr(ra.heure,1,2) AS INTEGER) * 60 + CAST(substr(ra.heure,4,2) AS INTEGER)) + 90
        )"""),
    ("doublons stricts (client/date/heure/couverts identiques)", """
        SELECT COUNT(*) AS n FROM (
          SELECT client_id, date, heure, couverts, COUNT(*) AS c
          FROM reservations WHERE statut != 'annulee'
          GROUP BY client_id, date, heure, couverts HAVING c > 1
        )"""),
    ("références dupliquées", "SELECT COUNT(*) AS n FROM (SELECT reference FROM reservations GROUP BY reference HAVING COUNT(*) > 1)"),
    ("clients", "SELECT COUNT(*) AS n FROM clients"),
    ("tables et places", "SELECT COUNT(*) AS n, SUM(places) AS places FROM tables"),
    ("staff (mots de passe hachés)", "SELECT email, substr(password_hash,1,13) AS algorithme FROM staff"),
]

ANOMALY_KEYS = {
    "réservations orphelines (client absent)",
    "réservations sans aucune table",
    "table occupée deux fois au même créneau",
    "doublons stricts (client/date/heure/couverts identiques)",
    "références dupliquées",
}


def main() -> int:
    if not DB.exists():
        print(f"Base absente : {DB}")
        return 1
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    anomalies = 0
    try:
        for label, sql in QUERIES:
            rows = conn.execute(sql).fetchall()
            if len(rows) == 1 and len(rows[0].keys()) == 1:
                value = rows[0][0]
                print(f"{label:58s} {value}")
                if label in ANOMALY_KEYS and value:
                    anomalies += 1
                continue
            print(f"{label}:")
            for row in rows:
                print("   " + "  ".join(f"{key}={row[key]}" for key in row.keys()))
            if label in ANOMALY_KEYS:
                anomalies += len(rows)
        if len(sys.argv) > 2 and sys.argv[1] == "--reference":
            reference = sys.argv[2]
            print(f"\nDétail de la réservation {reference} :")
            for row in conn.execute(
                """
                SELECT r.reference, r.date, r.heure, r.couverts, r.table_id, r.statut, r.source,
                       c.prenom, c.nom, c.telephone, c.email, r.note, r.cree_le
                FROM reservations r JOIN clients c ON c.id = r.client_id
                WHERE r.reference = ?
                """,
                (reference,),
            ):
                for key in row.keys():
                    print(f"   {key:10s} {row[key]}")
            print("   tables liées :", [r["table_id"] for r in conn.execute(
                "SELECT rt.table_id FROM resa_tables rt JOIN reservations r ON r.id = rt.resa_id WHERE r.reference = ?",
                (reference,),
            )])
    finally:
        conn.close()
    print(f"\nAnomalies détectées : {anomalies}")
    return 0 if anomalies == 0 else 2


if __name__ == "__main__":
    sys.exit(main())