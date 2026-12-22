#!/usr/bin/env sh
# Legt eine .env mit zufälligen Geheimnissen an. Eine vorhandene Datei bleibt unverändert.
set -eu
cd "$(dirname "$0")/.."

if [ -e .env ]; then
  echo ".env ist bereits vorhanden und bleibt unverändert."
  exit 0
fi

random() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

umask 077
sed -e "s/^SECRET_KEY=.*/SECRET_KEY=$(random 32)/" \
    -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(random 24)/" .env.example > .env
echo ".env angelegt. API-Schlüssel kannst du dort jederzeit nachtragen."
echo "Weiter mit: docker compose up -d --build"
