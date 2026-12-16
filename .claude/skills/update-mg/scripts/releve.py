#!/usr/bin/env python3
"""Relève les nouveautés de l'intégration MG depuis le dernier passage. Lecture seule.

    releve.py             affiche les nouveautés
    releve.py --marquer   enregistre l'état actuel comme déjà vu

Bibliothèque standard seulement, et aucun secret : PyPI et GitHub sont lus anonymement, ou avec
GH_TOKEN s'il est défini.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[4]
SUIVI = Path(__file__).resolve().parents[1] / "suivi.json"
PAQUET = "saic-ismart-client-ng"
CLIENT = "SAIC-iSmart-API/saic-python-client-ng"
DEPOTS = {
    CLIENT: "le client embarqué",
    "SAIC-iSmart-API/saic-python-mqtt-gateway": "même équipe, voit les changements de MG en premier",
    "tanguymossion/saic_ismart": "référence MG3 Hybrid, en Dart",
    "townsmcp/mg-saic-ha": "Home Assistant, retours de propriétaires",
    "townsmcp/saic-python-client-ng": "variante du client, utilisée par Home Assistant",
}
MOTS = ("MG3", "ZP22", '"Hybrid+"')
PREMIER_PASSAGE = timedelta(days=30)
MAX_LIGNES = 25

# Le Python de python.org arrive sans certificats racine sur macOS : on prend ceux du système.
CERTIFICATS = Path("/etc/ssl/cert.pem")

echecs: list[str] = []


def contexte_tls() -> ssl.SSLContext:
    contexte = ssl.create_default_context()
    if not contexte.get_ca_certs() and CERTIFICATS.exists():
        contexte.load_verify_locations(CERTIFICATS)
    return contexte


TLS = contexte_tls()


def lire(url: str) -> Any:
    entetes = {"User-Agent": "update-check", "Accept": "application/json"}
    jeton = os.environ.get("GH_TOKEN")
    if jeton and url.startswith("https://api.github.com/"):
        entetes["Authorization"] = f"Bearer {jeton}"
    requete = urllib.request.Request(url, headers=entetes)
    with urllib.request.urlopen(requete, timeout=20, context=TLS) as reponse:
        return json.load(reponse)


def essayer(quoi: str, url: str) -> Any | None:
    try:
        return lire(url)
    except (urllib.error.URLError, TimeoutError, ValueError) as erreur:
        echecs.append(f"{quoi} : {erreur}")
        return None


def github(quoi: str, chemin: str, **params: str) -> Any | None:
    suite = f"?{urllib.parse.urlencode(params)}" if params else ""
    return essayer(quoi, f"https://api.github.com/{chemin}{suite}")


def ligne(texte: str) -> str:
    """Première ligne, courte et sans caractère de contrôle : ce texte vient d'inconnus."""
    propre = "".join(c for c in texte.split("\n", 1)[0] if c.isprintable())
    return propre[:140]


def version_epinglee() -> str:
    projet = tomllib.loads((RACINE / "backend/pyproject.toml").read_text())["project"]
    for dependance in projet["dependencies"]:
        trouve = re.fullmatch(rf"{PAQUET}==([\w.]+)", dependance.replace(" ", ""))
        if trouve:
            return trouve[1]
    sys.exit(f"{PAQUET} n'est plus épinglé avec == dans backend/pyproject.toml")


def ordre(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def est_stable(version: str) -> bool:
    return re.fullmatch(r"[\d.]+", version) is not None


def afficher(elements: list[str]) -> None:
    for element in elements[:MAX_LIGNES]:
        print(f"- {element}")
    if len(elements) > MAX_LIGNES:
        print(f"- … et {len(elements) - MAX_LIGNES} de plus")


def releve_paquet() -> None:
    actuelle = version_epinglee()
    print(f"## {PAQUET}\n\nÉpinglée : {actuelle}")
    donnees = essayer("PyPI", f"https://pypi.org/pypi/{PAQUET}/json")
    if donnees is None:
        return
    versions = {v: f for v, f in donnees["releases"].items() if f}
    if all(fichier.get("yanked") for fichier in versions.get(actuelle, [{}])) and actuelle in versions:
        print(f"ATTENTION : {actuelle} a été retirée de PyPI par ses auteurs.")
    neuves = sorted(
        (v for v in versions if est_stable(v) and ordre(v) > ordre(actuelle)), key=ordre
    )
    if not neuves:
        print("Aucune version plus récente.")
        return
    derniere = neuves[-1]
    print(f"Dernière : {derniere}. À examiner :")
    afficher([f"{v}, publiée le {versions[v][0]['upload_time'][:10]}" for v in neuves])
    print(f"Diff : https://github.com/{CLIENT}/compare/{actuelle}...{derniere}")
    print(f"Python requis : {donnees['info']['requires_python']}")
    print(f"Dépendances : {', '.join(donnees['info']['requires_dist'] or [])}")


def commits_recents(depot: str, principale: str, depuis: str) -> list[str]:
    """Sur toutes les branches de travail : les dépôts SAIC préparent leurs versions sur develop."""
    branches = github(f"{depot}, branches", f"repos/{depot}/branches", per_page="100") or []
    noms = {b["name"] for b in branches} & {principale, "develop", "dev", "beta"}
    vus: dict[str, str] = {}
    for branche in sorted(noms):
        page = github(
            f"{depot}, commits de {branche}",
            f"repos/{depot}/commits",
            sha=branche,
            since=depuis,
            per_page="100",
        )
        for c in page or []:
            titre = ligne(c["commit"]["message"])
            robot = "[bot]" in ((c.get("author") or {}).get("login") or "")
            # Fusions et mises à jour automatiques ne disent rien de MG.
            if not robot and not titre.startswith(("Merge ", "Bump ", "chore(deps")):
                vus.setdefault(titre, f"{c['sha'][:8]} {titre}")
    return list(vus.values())


def releve_depot(depot: str, role: str, depuis: str) -> None:
    print(f"\n## {depot}\n\n{role}. Depuis le {depuis[:10]} :")
    fiche = github(depot, f"repos/{depot}")
    if fiche is None:
        print("- SOURCE EN ÉCHEC")
        return
    if fiche["archived"]:
        print("- ATTENTION : dépôt archivé, plus maintenu")
    if fiche["full_name"].lower() != depot.lower():
        print(f"- ATTENTION : dépôt déplacé vers {ligne(fiche['full_name'])}")

    publications = github(f"{depot}, versions", f"repos/{depot}/releases", per_page="100") or []
    neuves = [p for p in publications if (p["published_at"] or "") > depuis]
    # Une seule de chaque sorte : les notes d'une version reprennent celles de ses préversions.
    for essai in (False, True):
        sorte = [p for p in neuves if p["prerelease"] is essai]
        if sorte:
            nom = "préversion" if essai else "version"
            autres = f" (et {len(sorte) - 1} avant elle)" if len(sorte) > 1 else ""
            print(f"- {nom} {ligne(sorte[0]['tag_name'])}{autres} : {sorte[0]['html_url']}")

    titres = commits_recents(depot, fiche["default_branch"], depuis)
    if titres:
        print("\nCommits :")
        afficher(titres)
    if not neuves and not titres:
        print("- rien")

    recherche = f"repo:{depot} updated:>{depuis} ({' OR '.join(MOTS)})"
    tickets = github(f"{depot}, tickets", "search/issues", q=recherche, per_page="20", sort="updated")
    if tickets and tickets["items"]:
        print("\nTickets MG3 actifs :")
        afficher(
            [
                f"#{t['number']} ({t['state']}) {ligne(t['title'])} : {t['html_url']}"
                for t in tickets["items"]
            ]
        )


def main() -> None:
    maintenant = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if sys.argv[1:] == ["--marquer"]:
        SUIVI.write_text(json.dumps({"vu_le": maintenant, "client": version_epinglee()}, indent=2) + "\n")
        print(f"Passage enregistré : {maintenant}")
        return
    if sys.argv[1:]:
        sys.exit(__doc__)
    if SUIVI.exists():
        depuis = json.loads(SUIVI.read_text())["vu_le"]
    else:
        depuis = (datetime.now(UTC) - PREMIER_PASSAGE).strftime("%Y-%m-%dT%H:%M:%SZ")
        print(f"Premier passage : {PREMIER_PASSAGE.days} derniers jours.\n")
    releve_paquet()
    for depot, role in DEPOTS.items():
        releve_depot(depot, role, depuis)
    if echecs:
        print("\n## Sources en échec\n")
        afficher(echecs)
        sys.exit(1)


if __name__ == "__main__":
    main()
