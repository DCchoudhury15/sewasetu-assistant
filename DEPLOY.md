# Deploying

A single small server (Ubuntu 22.04 or 24.04; 2 GB RAM, e.g. Azure B1ms, is enough) runs everything
with Docker Compose. Caddy gets an HTTPS certificate by itself.

## 1. The server

Create the server and note its public IP, for example `203.0.113.7`. Without a domain,
use the free name `sewasetu.203-0-113-7.sslip.io` (it points to that IP).

Copy the code to it (from the machine that has the repository):

```
rsync -az --exclude .venv --exclude backups --exclude .env ./ root@203.0.113.7:/opt/sewasetu-assistant/
```

Then on the server:

```
cd /opt/sewasetu-assistant
sh scripts/server_setup.sh                                # Docker, 2 GB swap, firewall (22, 80, 443)
sh scripts/make_env.sh sewasetu.203-0-113-7.sslip.io     # writes .env, prints the admin password
docker compose up -d --build
docker compose logs -f app                                # first start loads the seed: a few minutes
```

The scheme window: `.env` leaves `SCHEME_DEADLINE` empty, which keeps the window in
`config/app.ini`. To extend it by notification, set for example
`SCHEME_DEADLINE=2027-03-31 23:59` and run `docker compose up -d`.

## 2. Accounts

```
docker compose exec app python manage_officers.py add rina.hazarika "Rina Hazarika" Sonari
docker compose exec app python manage_officers.py add assessor "Assessor" Sonari,Rajapara,Namti,Borgaon,Khelua,"Dhemaji Pathar"
```

Each asks for a password. The department administrator is `admin` with the password
from `.env`.

## 3. Check it is up

```
curl -s https://<domain>/.well-known/oauth-protected-resource/mcp/citizen
curl -s -o /dev/null -w "%{http_code}\n" https://<domain>/mcp/citizen     # 401 is right
```

Then sign in from a real client, from any machine:

```
claude mcp add --transport http sewasetu https://<domain>/mcp/citizen
claude          # then /mcp, pick sewasetu, Authenticate; OTP from https://<domain>/__gateway/
```

And run the evals against the live address (from the machine with the repository;
the runner reads the server's database over ssh):

```
cd evals
../.venv/bin/python run_evals.py --base https://<domain> --remote "ssh root@203.0.113.7" \
    --compose-dir /opt/sewasetu-assistant --officer-password <rina's password> --label live
rsync -az ../app/eval_results/ root@203.0.113.7:/opt/sewasetu-assistant/app/eval_results/
```

The results folder is mounted into the portal, so `/eval-dashboard` shows them as soon
as they are copied.

## 4. Keeping it running

- Every service restarts by itself (`restart: unless-stopped`), also after a reboot.
- Logs are capped at 30 MB per service.
- Nightly backup, kept 14 days: `crontab -e` and add
  `30 3 * * * /opt/sewasetu-assistant/scripts/backup.sh`
- Updating: copy the code again (step 1) and `docker compose up -d --build`.
  Migrations run by themselves.
