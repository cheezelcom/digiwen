#!/usr/bin/env bash
# Lance Claude Code dans le dépôt avec les seules variables dont les MCP de .mcp.json ont besoin.
set -euo pipefail
ENV=/srv/paprika/private/secrets/.env.master
cd "$(dirname "$0")/.."
for v in HOSTINGER_API_TOKEN AIRTABLE_API_KEY; do
  val=$(grep -E "^${v}=" "$ENV" | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true)
  if [ -n "$val" ]; then export "$v=$val"; else echo "· $v absent de $ENV : le MCP correspondant ne démarrera pas" >&2; fi
done
exec claude "$@"
