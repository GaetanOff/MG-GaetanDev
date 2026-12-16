#!/usr/bin/env bash
# Sauvegarde la base du mode actif dans backups/, et garde les 14 dernières.
# La clé MASTER_KEY n'y est pas : conservez votre .env ailleurs, sinon les identifiants MG
# sauvegardés resteront illisibles.
set -euo pipefail
cd "$(dirname "$0")/.."

mode=$(docker compose exec -T app printenv APP_MODE)
mkdir -p backups
file="backups/mgc_${mode}_$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$file.part"' EXIT

docker compose exec -T db pg_dump -U mgc --format=custom "mgc_${mode}" > "$file.part"
# Une sauvegarde illisible ne vaut rien : on vérifie son sommaire avant de la garder.
docker compose exec -T db pg_restore --list < "$file.part" > /dev/null
mv "$file.part" "$file"
echo "Sauvegarde : $file"

ls -1t "backups/mgc_${mode}_"*.dump | tail -n +15 | while read -r old; do rm -- "$old"; done
