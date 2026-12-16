#!/usr/bin/env bash
# Remplace la base par une sauvegarde : scripts/restore.sh backups/mgc_live_20261216-120000.dump
# Pour un fichier .gpg, indiquez aussi BACKUP_PASSPHRASE_FILE.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

file=${1:?"Indiquez le fichier de sauvegarde"}
[ -f "$file" ] || { echo "Fichier introuvable : $file" >&2; exit 1; }
mode=$(basename "$file" | cut -d_ -f2)
case "$mode" in demo | live) ;; *) echo "Nom de fichier inattendu : $file" >&2; exit 1 ;; esac

read -r -p "Remplacer toutes les données de la base mgc_${mode} ? Tapez oui : " answer
[ "$answer" = oui ] || { echo "Annulé."; exit 1; }

if [[ "$file" == *.gpg ]]; then
  clear=$(mktemp)
  trap 'rm -f "$clear"' EXIT
  gpg --batch --yes --quiet --pinentry-mode loopback \
    --passphrase-file "${BACKUP_PASSPHRASE_FILE:?"Indiquez le fichier de phrase secrète"}" \
    --output "$clear" --decrypt "$file"
  file=$clear
fi
docker compose exec -T db pg_restore --list < "$file" > /dev/null
docker compose stop app
docker compose exec -T db dropdb -U mgc --if-exists --force "mgc_${mode}"
docker compose exec -T db createdb -U mgc -O mgc_app "mgc_${mode}"
docker compose exec -T db pg_restore -U mgc --no-owner --role=mgc_app --exit-on-error -d "mgc_${mode}" < "$file"
docker compose up -d
echo "Restauration terminée."
