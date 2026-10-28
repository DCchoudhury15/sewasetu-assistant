#!/bin/sh
# Write .env for a server reachable at a domain, with new random secrets.
#   sh scripts/make_env.sh sewasetu.203-0-113-7.sslip.io
# Prints the admin password once; it is also in .env (never committed).
set -e
DOMAIN="$1"
if [ -z "$DOMAIN" ]; then
    echo "usage: sh scripts/make_env.sh <domain>"
    exit 1
fi
if [ -f .env ]; then
    echo ".env already exists; remove it first if you mean to replace it"
    exit 1
fi
SECRET_KEY=$(openssl rand -base64 48 | tr -d '\n/+=')
ADMIN_PASSWORD=$(openssl rand -base64 18 | tr -d '\n/+=')
cat > .env <<ENV
PUBLIC_BASE_URL=https://$DOMAIN
SITE_ADDRESS=$DOMAIN
ADMIN_USERNAME=admin
ADMIN_PASSWORD=$ADMIN_PASSWORD
SECRET_KEY=$SECRET_KEY
AGENT_PILOT_BLOCKS=Sonari,Rajapara,Namti
# Scheme window end, IST, YYYY-MM-DD HH:MM. Empty = config/app.ini (2026-10-31 23:59).
SCHEME_DEADLINE=
ENV
chmod 600 .env
echo "wrote .env for https://$DOMAIN"
echo "admin password: $ADMIN_PASSWORD"
