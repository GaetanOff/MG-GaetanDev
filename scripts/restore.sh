#!/usr/bin/env bash
# Remplace la base par une sauvegarde : scripts/restore.sh backups/mgc_live_20261216-120000.dump
set -euo pipefail
cd "$(dirname "$0")/.."

file=${1:?"Indiquez le fichier de sauvegarde"}
[ -f "$file" ] || { echo "Fichier introuvable : $file" >&2; exit 1; }
mode=$(basename "$file" | cut -d_ -f2)
case "$mode" in demo | live) ;; *) echo "Nom de fichier inattendu : $file" >&2; exit 1 ;; esac

read -r -p "Remplacer toutes les données de la base mgc_${mode} ? Tapez oui : " answer
[ "$answer" = oui ] || { echo "Annulé."; exit 1; }

docker compose exec -T db pg_restore --list < "$file" > /dev/null
docker compose stop app
docker compose exec -T db dropdb -U mgc --if-exists --force "mgc_${mode}"
docker compose exec -T db createdb -U mgc "mgc_${mode}"
docker compose exec -T db pg_restore -U mgc --no-owner --exit-on-error -d "mgc_${mode}" < "$file"
docker compose up -d
echo "Restauration terminée."
