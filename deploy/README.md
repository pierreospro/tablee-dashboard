# Mise en ligne — mode opératoire

Deux chemins, selon ce qui existe déjà :

| Situation | Script | Ce qu'il fait |
|---|---|---|
| Machine neuve (Ubuntu 24.04, rien dessus) | `deploy/provision.sh <IP>` | nginx + certbot + TLS Let's Encrypt + pare-feu |
| **Serveur déjà en service avec Caddy sur :443** | `deploy/provision-caddy.sh <hôte>` | ajoute un bloc Caddy marqué, sans toucher aux sites existants |

C'est le second qui a servi le 9 décembre 2026 sur `192.248.172.80` (la machine du studio :
ComfyUI derrière `https://192.248.172.80` en basic auth, llama-server en 8090, nginx portfolio
en 8080). Le bloc Tablée est délimité par `# >>> tablee …` / `# <<< tablee <<<`, remplacé à
chaque exécution, et le reste du `Caddyfile` est sauvegardé avant modification
(`Caddyfile.bak-<horodatage>`).

`--ref <révision git>` déploie autre chose que `origin/main` (branche de correctif, étiquette) :

```bash
bash deploy/provision-caddy.sh reservation-192-248-172-80.sslip.io --ref origin/v0.3-annulation
```

## 0. Prérequis

| Élément | Où |
|---|---|
| Clé SSH privée + publique | `/root/.ssh/gcp_seinely` et `.pub` (déjà utilisées sur les autres machines) |
| Zone DNS `seinely.com` | panel IONOS → DNS (à faire avant le TLS si l'on veut le vrai nom) |
| Clé API Vultr (seulement pour créer une machine) | `~/.hermes/.env` → `VULTR_API_KEY=…` |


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

## Bascule vers `reservation.seinely.com`

Dès que l'enregistrement `A reservation → 192.248.172.80` existe chez IONOS :

```bash
dig +short reservation.seinely.com          # doit renvoyer 192.248.172.80
ssh -i /root/.ssh/gcp_seinely root@192.248.172.80 \
  'bash /root/provision-caddy.sh reservation.seinely.com'
```

Le script remplace le bloc marqué : l'ancien nom (sslip.io) disparaît, le nouveau certificat
est demandé automatiquement par Caddy au premier accès. Rien d'autre à changer — les deux
noms pointent vers la même instance, seule l'adresse publique change.

Le nom `reservation-192-248-172-80.sslip.io` a servi de premier essai : `sslip.io` résout
n'importe quelle IP écrite dans le nom, ce qui permet d'avoir un vrai certificat Let's Encrypt
sans toucher au DNS. C'est une solution d'attente, pas une adresse à montrer à un client.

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
