"""Diagnostic : paires de réservations qui se chevauchent sur la même table."""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "var" / "tablee.sqlite3"

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

rows = conn.execute(
    """
    SELECT ra.id AS id_a, ra.date, ra.heure AS heure_a, ra.couverts AS cov_a, ra.statut AS st_a,
           rb.id AS id_b, rb.heure AS heure_b, rb.couverts AS cov_b, rb.statut AS st_b,
           a.table_id
    FROM resa_tables a
    JOIN reservations ra ON ra.id = a.resa_id
    JOIN resa_tables b ON b.table_id = a.table_id AND b.resa_id > a.resa_id
    JOIN reservations rb ON rb.id = b.resa_id
    WHERE ra.date = rb.date
      AND ra.statut IN ('attente','confirmee','terminee')
      AND rb.statut IN ('attente','confirmee','terminee')
    ORDER BY ra.date, ra.heure
    """
).fetchall()

print(f"{len(rows)} paires candidates (même table, même jour)")
shown = 0
for row in rows:
    def minutes(hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)

    start_a, start_b = minutes(row["heure_a"]), minutes(row["heure_b"])
    overlap = start_a < start_b + 90 and start_b < start_a + 90
    if not overlap:
        continue
    shown += 1
    if shown <= 12:
        print(
            f"  {row['date']} {row['heure_a']}–{row['heure_b']} table {row['table_id']} "
            f"| {row['id_a']} ({row['cov_a']}c, {row['st_a']}) ↔ {row['id_b']} ({row['cov_b']}c, {row['st_b']})"
        )
print(f"Chevauchements réels (fenêtre de 90 min) : {shown}")

dups = conn.execute(
    """
    SELECT client_id, date, heure, couverts, COUNT(*) AS n, GROUP_CONCAT(id) AS ids
    FROM reservations WHERE statut != 'annulee'
    GROUP BY client_id, date, heure, couverts HAVING n > 1
    """
).fetchall()
print(f"Doublons stricts : {len(dups)}")
for row in dups:
    print(f"  client {row['client_id']} {row['date']} {row['heure']} {row['couverts']} couv. : {row['ids']}")
conn.close()