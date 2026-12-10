# Polices auto-hébergées

Duo typographique « startup-taste » du dashboard :

| Rôle | Famille | Graisses | Fichiers |
|---|---|---|---|
| Titres (`h1`–`h4`) | **Clash Display** | 400 / 500 / 600 | `clash-display-*.woff2` |
| Texte et UI | **Satoshi** | 400 / 500 / 700 | `satoshi-*.woff2` |

Chaque graisse existe en deux découpes, `latin` et `latin-ext`, déclarées avec
`unicode-range` dans `css/fonts.css` : le navigateur ne télécharge que la
coupure nécessaire (le dashboard ne charge en pratique que `latin`, plus
`latin-ext` pour les `œ` des titres).

## Licence

Clash Display et Satoshi sont distribués par [Fontshare](https://www.fontshare.com)
(Indian Type Foundry) sous **ITF Free Font License** : usage personnel et
commercial, incorporation dans un site, auto-hébergement autorisés. Aucun
fichier n'est servi depuis un CDN : tout est dans ce dossier.

## Origine et reconstruction

Les woff2 viennent de l'API Fontshare (`api.fontshare.com/v2/css`,
`f[]=clash-display@400,500,600` et `f[]=satoshi@400,500,700`), puis sont
découpés localement. `tools/build_fonts.py` refait toute la chaîne :
téléchargement, contrôle de la signature `wOF2`, réparation de la table `name`
(Fontshare y laisse des chaînes `false`), découpe `pyftsubset`, écriture ici.

```bash
python3 -m pip install fonttools brotli
python3 tools/build_fonts.py
```

Ne pas éditer les `.woff2` à la main : relancer le script.
