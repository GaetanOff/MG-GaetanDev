#!/bin/sh
# Crée le compte PostgreSQL de l'application, sans droits d'administration.
#
# Exécuté seul à la première création de la base. Sur une installation existante, à lancer une fois :
#   docker compose exec db sh /docker-entrypoint-initdb.d/app-role.sh
set -eu

run() { psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$@"; }

run -d postgres -v password="$POSTGRES_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE mgc_app' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mgc_app') \gexec
ALTER ROLE mgc_app LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOREPLICATION PASSWORD :'password';
SQL

# Les bases déjà créées par l'administrateur changent de propriétaire, avec leur contenu.
for base in $(run -d postgres -Atc "SELECT datname FROM pg_database WHERE datname LIKE 'mgc\_%'"); do
  run -d postgres -c "ALTER DATABASE \"$base\" OWNER TO mgc_app"
  run -d "$base" <<'SQL'
ALTER SCHEMA public OWNER TO mgc_app;
SELECT format('ALTER TABLE public.%I OWNER TO mgc_app', tablename)
  FROM pg_tables WHERE schemaname = 'public' \gexec
SQL
done
