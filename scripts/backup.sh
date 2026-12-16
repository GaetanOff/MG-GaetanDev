#!/usr/bin/env bash
# Sauvegarde la base du mode actif dans backups/, et garde les 14 dernières.
# La clé MASTER_KEY n'y est pas : conservez votre .env ailleurs, sinon les identifiants MG
# sauvegardés resteront illisibles.
#
# Le fichier contient tout l'historique de vos positions. Pour le chiffrer, indiquez un fichier de
# phrase secrète : BACKUP_PASSPHRASE_FILE=/chemin/phrase ./scripts/backup.sh
set -euo pipefail
# Lisible par vous seul.
umask 077
cd "$(dirname "$0")/.."

mode=$(docker compose exec -T app printenv APP_MODE)
mkdir -p backups
chmod 700 backups
file="backups/mgc_${mode}_$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$file.part" "$file.gpg.part"' EXIT

docker compose exec -T db pg_dump -U mgc --format=custom "mgc_${mode}" > "$file.part"
# Une sauvegarde illisible ne vaut rien : on vérifie son sommaire avant de la garder.
docker compose exec -T db pg_restore --list < "$file.part" > /dev/null
if [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" \
    --symmetric --cipher-algo AES256 --output "$file.gpg.part" "$file.part"
  rm -f "$file.part"
  file="$file.gpg"
fi
mv "$file.part" "$file"
echo "Sauvegarde : $file"

ls -1t "backups/mgc_${mode}_"*.dump* | tail -n +15 | while read -r old; do rm -- "$old"; done
