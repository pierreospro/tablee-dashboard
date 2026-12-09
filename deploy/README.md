# Mise en ligne sur Vultr — mode opératoire

Objectif : `https://reservation.seinely.com` sert la page publique de réservation et le
dashboard connecté, sur une instance Vultr (Paris), avec TLS Let's Encrypt.

## 0. Prérequis

| Élément | Où |
|---|---|
| Clé API Vultr (portée « Instances » suffit) | `~/.hermes/.env` → `VULTR_API_KEY=…` |
| Clé SSH privée + publique | `/root/.ssh/gcp_seinely` et `.pub` (déjà utilisées sur les autres machines) |
| Zone DNS `seinely.com` | panel IONOS → DNS |

## 1. Créer l'instance

```bash
cd /root/tablee
VULTR_API_KEY=$(grep -m1 '^VULTR_API_KEY=' ~/.hermes/.env | cut -d= -f2-) \
  python3 deploy/vultr_deploy.py            # --dry-run pour voir le plan choisi sans créer
```

Le script choisit le plus petit plan cloud compatible (≥ 1 Go de RAM, ≥ 25 Go SSD) dans la
région `cdg`, réutilise la clé SSH si elle est déjà enregistrée sur le compte, et écrit
`deploy/vultr-instance.json` (id + IP). Relancé, il ne crée pas de doublon.

## 2. DNS

Dans le panel IONOS, zone `seinely.com` : ajouter

```
A     reservation      <IP renvoyée à l'étape 1>      TTL 300
```

Vérifier avant de continuer (le HTTPS échouera si ce n'est pas propagé) :

```bash
dig +short reservation.seinely.com
```

## 3. Provisionner

```bash
bash deploy/provision.sh <IP>            # --no-tls pour tester sans nom de domaine
```

Le script est idempotent et ne touche jamais à `var/` : relancé, il met à jour le code et
redémarre le service, sans perdre la base.

## 4. Contrôles à faire après (sur l'URL publique, pas en local)

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://reservation.seinely.com/healthz
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' https://reservation.seinely.com/admin/
curl -s https://reservation.seinely.com/ | grep -o '<title>[^<]*</title>'
```

Puis dans un navigateur : réserver depuis la page publique (mobile 390 px), se connecter au
dashboard, vérifier que la réservation apparaît et que la confirmation tient après
rechargement. Voir `docs/verification-v2.md` pour la trame de preuves.

## 5. Exploitation

```bash
ssh -i /root/.ssh/gcp_seinely root@<IP> 'systemctl status tablee --no-pager'
ssh -i /root/.ssh/gcp_seinely root@<IP> 'journalctl -u tablee -n 50 --no-pager'
ssh -i /root/.ssh/gcp_seinely root@<IP> 'cat /srv/tablee/var/demo-access.txt'   # accès dashboard
```

- **Sauvegardes** : la base tient dans un fichier SQLite. Copie quotidienne
  `sqlite3 var/tablee.sqlite3 ".backup 'var/backup-$(date +%F).sqlite3'"` par cron, puis
  rapatriement périodique. À mettre en place avant la première vraie donnée client.
- **Mise à jour** : `git push` sur `main`, puis `bash deploy/provision.sh <IP>`.
- **Certificat** : renouvellement automatique par le timer certbot fourni par le paquet.
  Contrôler une fois avec `certbot renew --dry-run`.

## Préparation TLS déjà vérifiée en local

La topologie TLS-terminal (nginx termine le TLS, uvicorn reste sur la boucle locale) a été
rejouée sur cette machine avec un certificat auto-signé, parce que c'est elle qui décide de
l'attribut `Secure` du cookie de session :

- `X-Forwarded-Proto` reçu du client est **écrasé** par nginx (`$scheme`) — c'est voulu,
  sinon un client pourrait se déclarer HTTPS et obtenir un cookie différent ;
- en TLS terminal, `/api/auth/login` renvoie bien `HttpOnly; Secure; SameSite=lax; Max-Age=43200` ;
- `/admin/` redirige vers `https://…/admin/connexion` ;
- une réservation déposée à travers le proxy termine en base (`201`, référence attribuée).

Si un jour un load-balancer ou un CDN s'intercale devant nginx, il faudra lui faire confiance
explicitement (`set_real_ip_from`, `real_ip_header`) — aujourd'hui il n'y en a pas.
