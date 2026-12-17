# MG Companion

*Your MG, Your Control.* Une application web pour suivre et commander une MG3 Hybrid+, installable sur
iPhone et hébergée chez vous.

- État de la voiture : autonomie, carburant, kilométrage, portes, pneus, batterie 12 V
- Commandes : verrouillage, climatisation, sièges chauffants, feux, avec suivi jusqu'à la confirmation
- Chauffage programmé, au besoin seulement quand la météo prévoit du froid
- Siri et l'app Raccourcis : « Dis Siri, verrouille la voiture », avec une clé limitée aux actions choisies
- Statistiques, trajets et consommation estimée, déduits de vos propres relevés
- Alertes et démarrages signalés par MG, oubli de verrouillage, notifications sur le téléphone, avec
  le nombre de non lues sur l'icône
- Dernière position connue et journal
- Validation en deux étapes, avec Microsoft Authenticator, Google Authenticator, Bitwarden ou une
  autre application d'authentification
- Mode démo complet, sans compte MG

## Démarrer

```bash
cp .env.example .env
docker compose build
docker compose run --rm --no-deps app mgc gen-keys   # recopiez le résultat dans .env
docker compose up -d
```

La démo s'ouvre sur `http://localhost:8080`. Pour votre voiture et votre reverse proxy, suivez
[Installation et exploitation](docs/03-exploitation.md).

## À savoir avant de s'y fier

**L'intégration MG a été essayée sur une vraie MG3 Hybrid+**, en décembre 2026 : tout fonctionne. Elle
s'appuie sur un client communautaire maintenu, et ses tests rejouent le protocole de MG avec une passerelle
simulée. Sur une autre voiture, la commande `mgc saic-probe` montre ce qu'elle transmet, sans rien lui
envoyer.

- L'API n'est pas officielle : MG peut la changer ou la fermer.
- MG n'accepte qu'une session par compte. L'application officielle et celle-ci se déconnectent l'une
  l'autre. MG Companion lui laisse la place pendant 15 minutes.
- MG ne fournit ni trajets ni consommation. L'historique commence à la première synchronisation.
- Sur les MG3 en logiciel 25.5, le chauffage et la climatisation à distance ont un défaut connu, que
  l'application contourne.

Le détail est dans l'[étude de faisabilité](docs/01-faisabilite-saic.md).

## Documentation

| Document | Contenu |
|---|---|
| [Faisabilité](docs/01-faisabilite-saic.md) | Ce que l'API permet sur MG3 Hybrid+, preuves et limites |
| [Architecture](docs/02-architecture.md) | Découpage, décisions, sécurité |
| [Exploitation](docs/03-exploitation.md) | Installation, proxy, sauvegarde, mise à jour, dépannage |
| [iPhone](docs/04-iphone-pwa.md) | Installation, notifications et limites de Safari |

## Développer

Il faut Python 3.13 avec [uv](https://docs.astral.sh/uv/), Node 24 et Docker.

```bash
docker run -d --name mgc-dev-db -e POSTGRES_USER=mgc -e POSTGRES_PASSWORD=mgc \
  -p 127.0.0.1:5544:5432 postgres:17-alpine

# API en démo, sur le port 8010
cd backend
export DATABASE_URL=postgresql+asyncpg://mgc:mgc@127.0.0.1:5544/mgc_demo
export PUBLIC_ORIGIN=http://localhost:5173
uv run mgc migrate
uv run uvicorn --factory mgc.main:create_app --port 8010 --reload

# Interface, sur http://localhost:5173
cd frontend
npm install
npm run dev
```

Vérifier :

```bash
cd backend && uv run ruff check . && uv run mypy && uv run pytest
cd frontend && npm test && npm run build && npm run e2e
```

Les tests utilisent la base de développement du port 5544 et créent leurs propres bases
(`mgc_test_*`, `mgc_e2e_*`). Aucun test ne contacte les serveurs MG.

## Licences

Client SAIC : [saic-python-client-ng](https://github.com/SAIC-iSmart-API/saic-python-client-ng), MIT.
Connaissances propres à la MG3 : [saic_ismart](https://github.com/tanguymossion/saic_ismart), MIT.
Carte : OpenFreeMap, © OpenMapTiles, données OpenStreetMap.

L'image de la voiture (`frontend/src/assets/mg3-*.webp`) vient du configurateur de MG Motor France et
lui appartient. Elle convient à un usage privé : **remplacez-la avant de rendre ce dépôt public.**

Projet personnel, sans lien avec SAIC Motor ni MG Motor.
