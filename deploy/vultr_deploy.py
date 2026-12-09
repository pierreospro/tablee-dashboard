#!/usr/bin/env python3
"""Crée l'instance Vultr qui héberge Tablée, puis imprime son IP publique.

Utilisation :
    VULTR_API_KEY=... python3 deploy/vultr_deploy.py
    VULTR_API_KEY=... python3 deploy/vultr_deploy.py --region cdg --dry-run

Le script est idempotent : s'il existe déjà une instance étiquetée `tablee-prod`,
il ne crée rien et réaffiche son IP. `--dry-run` montre ce qu'il ferait en
interrogeant l'API (régions, plans, images) sans rien créer.

Aucun secret n'est écrit sur disque : la clé est lue dans l'environnement, et le
résultat (identifiant d'instance, IP) va dans deploy/vultr-instance.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.vultr.com/v2"
ROOT = Path(__file__).resolve().parent.parent
SSH_PUB = Path("/root/.ssh/gcp_seinely.pub")
LABEL = "tablee-prod"
STATE = ROOT / "deploy" / "vultr-instance.json"
# Ubuntu 24.04 LTS x64 — l'image sur laquelle le reste du parc a été validé.
OS_NAME_HINT = "Ubuntu 24.04"


def key() -> str:
    k = os.environ.get("VULTR_API_KEY", "").strip()
    if not k:
        sys.exit(
            "VULTR_API_KEY absent de l'environnement.\n"
            "Créez une clé API (panel Vultr → Account → API → Personal Access Token,\n"
            "portée limitée à « Instances » si proposé), puis :\n"
            "    export VULTR_API_KEY=…   # ou ajoutez-la à ~/.hermes/.env\n"
            "Le script ne stocke ni n'affiche la clé."
        )
    return k


class Vultr:
    def __init__(self, token: str) -> None:
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                payload = json.loads(raw)
            except Exception:
                payload = raw[:300]
            raise SystemExit(f"Vultr {method} {path} → HTTP {e.code} · {payload}") from None

    def paged(self, path: str) -> list:
        out, cursor = [], ""
        while True:
            sep = "&" if "?" in path else "?"
            q = f"{path}{sep}per_page=100" + (f"&cursor={cursor}" if cursor else "")
            _, body = self.call("GET", q)
            out.extend(body.get("plans") or body.get("regions") or body.get("os") or [])
            cursor = (body.get("meta") or {}).get("links", {}).get("next", "")
            if not cursor:
                return out


def choose_plan(plans: list[dict], region: str) -> dict:
    """Le plus petit plan cloud qui tient l'app : 1 vCPU, ≥ 1 Go de RAM, ≥ 25 Go SSD."""
    ok = [
        p for p in plans
        if p.get("type") in ("vc2", "vhp")
        and int(p.get("ram") or 0) >= 1024
        and int(p.get("disk") or 0) >= 25
        and region in (p.get("locations") or [])
    ]
    if not ok:
        raise SystemExit(f"Aucun plan éligible dans la région {region}.")
    ok.sort(key=lambda p: (int(p["ram"]), float(p["monthly_cost"]), int(p["vcpu_count"])))
    return ok[0]


def ensure_ssh_key(api: Vultr) -> str:
    pub = SSH_PUB.read_text().strip()
    _, body = api.call("GET", "/ssh-keys")
    for k in body.get("ssh_keys", []):
        if k.get("ssh_key", "").strip() == pub:
            print(f"clé SSH déjà présente (id {k['id']})")
            return k["id"]
    _, created = api.call("POST", "/ssh-keys", {"name": "seinely-tablee", "ssh_key": pub})
    print(f"clé SSH enregistrée (id {created['ssh_key']['id']})")
    return created["ssh_key"]["id"]


def find_instance(api: Vultr) -> dict | None:
    _, body = api.call("GET", "/instances?per_page=100")
    for inst in body.get("instances", []):
        if inst.get("label") == LABEL:
            return inst
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="cdg", help="région Vultr (cdg = Paris)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    api = Vultr(key())

    existing = find_instance(api)
    if existing:
        print(f"instance déjà créée : {existing['id']} · {existing['main_ip']} · {existing['status']}")
        STATE.write_text(json.dumps({
            "id": existing["id"], "ip": existing["main_ip"], "region": existing["region"],
            "plan": existing["plan"], "status": existing["status"],
        }, indent=2), "utf-8")
        return 0

    plans = api.paged("/plans")
    plan = choose_plan(plans, args.region)
    images = [o for o in api.paged("/os")
              if o.get("family") == "ubuntu" and OS_NAME_HINT in o.get("name", "")
              and not o.get("arch") or o.get("arch") == "x64"]
    if not images:
        raise SystemExit(f"image {OS_NAME_HINT} introuvable")
    image = images[0]
    print(f"plan   : {plan['id']} · {plan['vcpu_count']} vCPU · {plan['ram']} Mo · "
          f"{plan['disk']} Go · {plan['monthly_cost']} $/mois")
    print(f"image  : {image['id']} · {image['name']}")

    if args.dry_run:
        print("--dry-run : rien n'a été créé.")
        # On ne demande pas la clé SSH en simulation : elle serait créée pour rien.
        return 0

    key_id = ensure_ssh_key(api)
    body = {
        "region": args.region,
        "plan": plan["id"],
        "os_id": int(image["id"]),
        "label": LABEL,
        "hostname": "reservation",
        "sshkey_id": [key_id],
        "enable_ipv6": True,
        "backups": "disabled",
    }
    _, created = api.call("POST", "/instances", body)
    inst = created["instance"]
    print(f"instance créée : {inst['id']} — attente de l'IP…")

    ip = ""
    for _ in range(60):  # ~5 min
        time.sleep(5)
        _, got = api.call("GET", f"/instances/{inst['id']}")
        cur = got["instance"]
        if cur.get("main_ip") and cur["main_ip"] != "0.0.0.0":
            ip = cur["main_ip"]
            if cur["status"] == "active":
                break
    if not ip:
        raise SystemExit("l'instance n'a pas obtenu d'IP dans le délai imparti")

    STATE.write_text(json.dumps({
        "id": inst["id"], "ip": ip, "region": args.region,
        "plan": plan["id"], "monthly_cost": plan["monthly_cost"], "status": "active",
    }, indent=2), "utf-8")
    print(f"\nINSTANCE PRÊTE\n  id  : {inst['id']}\n  ip  : {ip}")
    print(f"  état: {STATE}")
    print("\nÉtape suivante : creuser l'enregistrement DNS A reservation.seinely.com → "
          f"{ip}, puis bash deploy/provision.sh {ip}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())