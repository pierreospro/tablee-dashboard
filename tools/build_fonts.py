#!/usr/bin/env python3
"""Reconstruit les polices auto-hébergées de Tablée (Clash Display + Satoshi).

Source : API Fontshare, ITF Free Font License (auto-hébergement autorisé).
Le script télécharge les woff2, vérifie la signature « wOF2 », répare la table
`name` (Fontshare y laisse des chaînes « false » qui perturbent
CSS.getPlatformFontsForNode), découpe en latin / latin-ext et écrit les
fichiers dans static/fonts.

    python3 -m pip install fonttools brotli
    python3 tools/build_fonts.py
"""

from __future__ import annotations

import io
import pathlib
import re
import subprocess
import sys
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
API = "https://api.fontshare.com/v2/css?f[]={fam}@{weights}&display=swap"
FAMILIES = {
    "clash-display": ("Clash Display", [400, 500, 600]),
    "satoshi": ("Satoshi", [400, 500, 700]),
}
SUB_FAMILY = {400: "Regular", 500: "Medium", 600: "Semibold", 700: "Bold"}
# Découpage identique à Google Fonts (latin puis latin-ext).
RANGES = {
    "latin": ("U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, "
              "U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+2074, U+20AC, "
              "U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"),
    "latin-ext": ("U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, "
                  "U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, "
                  "U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF"),
}
OUT = pathlib.Path(__file__).resolve().parent.parent / "static" / "fonts"


def fetch_css(fam: str, weights: list[int]) -> str:
    url = API.format(fam=fam, weights=",".join(map(str, weights)))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode()


def woff2_urls(fam: str, weights: list[int]) -> dict[int, str]:
    css = fetch_css(fam, weights)
    found = {}
    for block in re.findall(r"@font-face\s*\{[^}]*\}", css):
        weight = re.search(r"font-weight:\s*(\d+)", block)
        src = re.search(r"url\('(//cdn\.fontshare\.com[^']+\.woff2)'\)", block)
        if not weight or not src:
            continue
        found[int(weight.group(1))] = "https:" + src.group(1)
    missing = set(weights) - set(found)
    if missing:
        raise SystemExit(f"{fam}: poids absents de la réponse Fontshare {sorted(missing)}")
    return found


def download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    if data[:4] != b"wOF2":
        raise SystemExit(f"pas un woff2 (magic {data[:4]!r}) : {url}")
    return data


def fix_names(data: bytes, family: str, weight: int) -> bytes:
    """Réécrit les noms internes (« false » chez Fontshare)."""
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data))
    sub = SUB_FAMILY.get(weight, str(weight))
    values = {
        1: family, 2: sub, 4: f"{family} {sub}",
        6: f"{family.replace(' ', '')}-{sub}", 16: family, 17: sub,
    }
    for rec in list(font["name"].names):
        if rec.nameID in values and rec.platformID == 3:
            rec.string = values[rec.nameID].encode("utf-16-be")
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def subset(data: bytes, rng: str, out: pathlib.Path) -> None:
    src = out.with_suffix(".src.woff2")
    src.write_bytes(data)
    subprocess.run([
        sys.executable, "-m", "fontTools.subset", str(src), f"--output-file={out}",
        "--flavor=woff2", f"--unicodes={rng}", "--layout-features=*",
        "--name-IDs=*", "--name-legacy", "--notdef-outline",
    ], check=True, stdout=subprocess.DEVNULL)
    src.unlink()
    if out.read_bytes()[:4] != b"wOF2":
        raise SystemExit(f"sortie invalide : {out}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for slug, (family, weights) in FAMILIES.items():
        urls = woff2_urls(slug, weights)
        for weight in weights:
            data = fix_names(download(urls[weight]), family, weight)
            for suffix, rng in RANGES.items():
                out = OUT / f"{slug}-{weight}-{suffix}.woff2"
                subset(data, rng, out)
                print(f"{out.relative_to(OUT.parent.parent)} {out.stat().st_size} o")


if __name__ == "__main__":
    main()
