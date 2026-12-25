# Deploying CUB Eats (Hetzner, one server)

One small server runs everything with Docker Compose:

| Service | What it does | Reachable from |
| --- | --- | --- |
| `caddy` | HTTPS (Let's Encrypt, automatic), serves the 3 frontends, proxies the API/WebSockets | the internet, ports 80/443 |
| `backend` | Django on Daphne (API, WebSockets, admin) | private network only |
| `sweeper` | order expiry, escalation SMS, payment-hold release, daily data purge | private network only |
| `migrate` | one-shot per deploy: migrations + admin static files | — |
| `postgres` | database | private network only |
| `redis` | cache, throttles, WebSocket tickets, channel layer (password protected) | private network only |

Sites (change in `.env.production` if you want different names):

- `cubeats.de` → student app (share links become `cubeats.de/r/<slug>`)
- `dashboard.cubeats.de` → restaurant dashboard
- `driver.cubeats.de` → driver app
- `api.cubeats.de` → API, WebSockets, Django admin (at a random path), and the signed live-update bundles at `/bundles/`

CI (`Production stack smoke test`) builds and starts this exact stack on every push, so a green run means the images build, the stack boots with production settings and every site answers.

## 1. Buy the pieces (≈ €6/month + domain)

1. **Domain:** register `cubeats.de` (any registrar, or Hetzner's own). A `.de` domain needs a German contact address.
2. **Server:** [Hetzner Cloud](https://console.hetzner.cloud) → new project → **Add server**.
   - Location **Nuremberg or Falkenstein** (Germany), image **Ubuntu 24.04**.
   - Type **CX22** (2 vCPU, 4 GB) is plenty for the pilot.
   - **SSH key:** add your public key (`cat ~/.ssh/id_ed25519.pub`; create one with `ssh-keygen -t ed25519` if needed). Don't use a root password.
   - Tick **Backups** (+20%, daily server snapshots kept 7 days). This is your off-site copy.
   - **Firewalls → create:** inbound TCP 22, TCP 80, TCP 443, UDP 443. Nothing else.
3. **DNS** at your registrar: `A` records (and `AAAA` if you use IPv6) for `cubeats.de`, `dashboard`, `driver` and `api`, all pointing at the server's IP. Wait until `dig +short api.cubeats.de` shows the IP; Caddy can't get certificates before that.

## 2. Harden the server (once)

From your laptop:

```bash
ssh root@<server-ip> 'bash -s' < deploy/server-setup.sh
```

It creates the `cubeats` user, turns off root and password logins, enables the firewall, automatic security updates and fail2ban, and installs Docker. **Before closing anything, check `ssh cubeats@<server-ip>` works in a new terminal.**

## 3. Get the code and secrets onto the server

```bash
ssh cubeats@<server-ip>
git clone https://github.com/AbanoubSeddik/cub-eats.git
cd cub-eats/deploy
cp env.production.example .env.production
./init-secrets.sh
nano .env.production
```

- If the repo is private, use a read-only **deploy key** instead: `ssh-keygen -t ed25519 -f ~/.ssh/cubeats_deploy` on the server, add the `.pub` under GitHub → repo Settings → Deploy keys (read-only), then clone `git@github.com:AbanoubSeddik/cub-eats.git`.
- `init-secrets.sh` generates the Django secret key, the Postgres and Redis passwords, the random admin path and the Web Push keys, and prints the admin URL. Re-running it never changes a value that's already set.
- Fill the rest in `nano`: `ACME_EMAIL`, the Stripe keys, the Twilio keys, `TWILIO_SMS_FROM`, and optionally `ANTHROPIC_API_KEY`. The backend **refuses to start** with missing or placeholder values; that's intended.
- `.env.production` stays on the server only (gitignored, `chmod 600`). Keep a copy in your password manager. Without it, the database backups can't be used with a new server.

## 4. Deploy

```bash
~/cub-eats/deploy/deploy.sh
```

This pulls `main`, backs up the database, builds the images, restarts the stack and waits until it's healthy. The first build takes about 5 minutes; later ones are quicker. Each deploy has about 10–30 seconds of downtime, so deploy outside lunch and dinner.

Check: open `https://cubeats.de`, `https://dashboard.cubeats.de`, and `https://api.cubeats.de/api/health/` (should return 200).

Create your admin login (once):

```bash
cd ~/cub-eats/deploy
docker compose --env-file .env.production -f docker-compose.prod.yml exec backend python manage.py createsuperuser
```

Seed the colleges and drop points (once): same command with `python manage.py seed_locations`.

## 5. Daily backups

```bash
crontab -e
# add:
30 3 * * * /home/cubeats/cub-eats/deploy/backup.sh >> /var/backups/cubeats/backup.log 2>&1
```

- `backup.sh` writes a Postgres dump and a tarball of the uploaded images to `/var/backups/cubeats`, keeps 14 days, and also runs before every deploy.
- The Hetzner **Backups** option copies the whole server, backups included, off the machine daily.
- The dumps contain personal data (phone numbers, orders). Keep them in the EU on storage you control (Hetzner Backups or a Hetzner Storage Box); never put them in a personal cloud drive.

**Test a restore once before the pilot.** On a scratch server, or on this one before real data exists:

```bash
cd ~/cub-eats/deploy
C="docker compose --env-file .env.production -f docker-compose.prod.yml"
$C stop backend sweeper
$C exec -T postgres pg_restore -U cubeats -d cubeats --clean --if-exists < /var/backups/cubeats/db-<timestamp>.dump
docker run --rm -i -v cubeats_media:/media -v cubeats_private_media:/private_media alpine tar -xzf - -C / < /var/backups/cubeats/files-<timestamp>.tar.gz
$C up -d
```

## 6. Stripe and Twilio wiring

- **Stripe webhooks** (Dashboard → Developers → Webhooks): endpoint `https://api.cubeats.de/api/payments/webhook/`.
  - Add one endpoint for your account's events (`payment_intent.succeeded`, `payment_intent.canceled`) and one for **Connected accounts** (`account.updated`).
  - Put their signing secrets in `STRIPE_WEBHOOK_SECRET` and `STRIPE_CONNECT_WEBHOOK_SECRET`, then redeploy.
  - Turn on Radar.
- **Twilio:** turn on Fraud Guard, limit Geo-Permissions to Germany, and set a low spend alert. `OTP_DAILY_GLOBAL_CAP` (default 200) is the app-side cap.

## 7. Before real users

- **Admin:** it lives at the random path `init-secrets.sh` printed, with a lockout after 5 failed logins. Use a long unique password.
- **HSTS:** once HTTPS has worked for a week, raise `DJANGO_SECURE_HSTS_SECONDS` and `HSTS_MAX_AGE` stepwise (86400 → 604800 → 31536000), redeploying each time.
- **Updates:** the OS patches itself. Images update on each deploy (`build --pull`). Deploy at least monthly even without code changes.
- **Logs:** run `docker compose --env-file .env.production -f docker-compose.prod.yml logs -f backend`. Logs rotate at 50 MB per container.
- Remaining items are in the root `HANDOFF.md` §9 (privacy policy, Impressum, native translation review).

## 8. Live updates (native student app)

The native app downloads signed web bundles from `https://api.cubeats.de/bundles/student/`. Caddy serves `deploy/bundles/` read-only (`deploy.sh` creates it; it's gitignored).

- Publish **on your laptop**, which holds the signing key; the server never sees the key. Then rsync the files, and `latest.json` last. The full steps are in the root `HANDOFF.md` "Live updates & feature flags".
- The files are public on purpose: they're the same JS that ships inside the app. Security comes from the app checking the Ed25519 signature and every file's SHA-256, not from this server.
- Serving rules: `latest.json` is `no-cache`, versioned files are cached forever, there's no directory listing, and dot-named temp/staging files are never served.
- Check from your laptop: `curl -sI https://api.cubeats.de/bundles/student/latest.json` should return 200 with `cache-control: no-cache`.
