# talão site (Next.js, for Vercel)

The talão views online, with accounts: read an invoice from the phone anywhere, and
keep each person's history and spending apart. The model still runs on the
computer at home; the site reaches it through a tunnel.

```
browser ──► site (Vercel, Next.js) ──► Postgres (Neon): accounts, readings, photos
                    │
                    └──► tunnel (Cloudflare) ──► this computer: talão --api-only (port 8791)
                                                          └──► llama-server (the model)
```

- `src/app` – pages (`/`, `/historico`, `/despesas`, `/lote`, `/definicoes`, `/entrar`)
  and the API the pages call (`/api/...`, the same routes as the local app).
- `src/components`, `src/context`, `src/lib`, `src/styles` – the views, copied from
  `../web/src` (only the router import and a few site-only texts differ).
- `src/server` – Postgres (`store.ts`, the same behaviour as `app/store.py`),
  accounts (`auth*.ts`, better-auth), the model's computer (`model.ts`).
- `scripts/migrate.mts` – creates the tables.

Only the emails in `TALAO_ALLOWED_EMAILS` can create an account. Every reading,
photo and export belongs to one account; no account sees another's.

## Deploy

1. **Database.** Create a Postgres database (Neon's free plan is enough) and copy its
   pooled connection string.
2. **Tables.** Here, copy `.env.example` to `.env.local`, fill in `DATABASE_URL`, then:
   ```powershell
   npm install
   npm run db:migrate
   ```
3. **Secrets.** Make two long random values, one for `BETTER_AUTH_SECRET` and one for
   `TALAO_API_KEY`:
   ```powershell
   -join ((1..48) | ForEach-Object { '{0:x2}' -f (Get-Random -Maximum 256) })
   ```
4. **Vercel.** Import the GitHub repository, set **Root Directory** to `site`, and add
   the environment variables from `.env.example`:
   - `DATABASE_URL`
   - `BETTER_AUTH_SECRET`
   - `BETTER_AUTH_URL` (the site's address, e.g. `https://talao.vercel.app`)
   - `TALAO_ALLOWED_EMAILS`
   - `TALAO_API_KEY`
   - optional: `TALAO_REGISTER_KEY`, `TALAO_MODEL_HOSTS`, `TALAO_MODEL_URL`,
     `TALAO_USER_QUOTA_MB` (see [Tunnel registration](#tunnel-registration) and
     [Limits](#limits))
5. **The model.** On the computer with the model, install cloudflared once
   (`winget install --id Cloudflare.cloudflared`), then run the line below. When the
   app is not running it opens `.\scripts\start.ps1` in its own window (the app and
   the model used last; `-Model <id>` picks one) and waits for the model:
   ```powershell
   .\scripts\tunnel.ps1 -Site https://<your-site>
   ```
   The script takes the key from `$env:TALAO_API_KEY` (and `$env:TALAO_REGISTER_KEY`
   when set), or asks for it without echoing it; `-ApiKey` still works but leaves the
   key in the PowerShell history. Later, `.\scripts\tunnel.ps1` alone is enough; the
   site and key are kept in `data\site.json` (the key encrypted for your Windows
   user), which is not committed. The tunnel's address changes on every
   start, and the script registers the new one with the site each time.
6. Open the site, choose **criar conta** with an allowed email, and read an invoice.

## Updating

`npm run db:migrate` is safe to run again, and a new version may need it. **Run it
against the production database before deploying a version that changes
`scripts/migrate.mts`**, then deploy straight away. This one does:

- adds `readings.search_text` (what the history search looks in: the seller, the
  tax IDs, the invoice number, the item lines, the file name and the category,
  without accents or case) and fills it for the readings already there. The site
  works with or without it: before the migration, saves leave it out and the search
  works as before; rows it is still empty for are searched the old way. Running
  `npm run db:migrate` again after the deploy fills the rows saved in between;
- adds the `readings_list` index (the lists' order, the day newest first) and drops
  `readings_user_date` and `readings_user_hidden_date`, which it replaces;

- adds `readings.hidden` (the repeated-invoice flag, kept up to date on every
  save and delete), fills it with the same rules as before, indexes it with the
  user and date, and drops the `unique_ids` / `unique_photos` views it replaces.
  Between the migration and the deploy, the old version's history and totals fail
  (the views are gone), so keep that gap short;
- creates better-auth's `rateLimit` table (sign-in and sign-up limits are now
  counted in Postgres, not in each server instance's memory).

## Tunnel registration

`scripts/tunnel.ps1` registers the quick tunnel's address with
`POST /api/model/register`, and the site then sends every photo there with
`TALAO_API_KEY`. So that a leaked key cannot send everyone's photos elsewhere:

- `TALAO_REGISTER_KEY` (optional) is the only key that can register an address.
  Unset, `TALAO_API_KEY` registers too, as before. When you set it, give the same
  value to `tunnel.ps1` (it sends it when it has one). Setting it is safer:
  `TALAO_API_KEY` passes through Cloudflare on every call.
- The site never follows a redirect from the model's computer (it answers 502), so
  a redirect cannot lead the photos and `TALAO_API_KEY` past these checks.
- `TALAO_MODEL_HOSTS` lists the hosts an address may have, comma-separated, with
  `*.` for any name under a domain. Default: `*.trycloudflare.com`. Only https on
  the default port is taken; IP addresses, `localhost` and local network names are
  refused. An address stored earlier that fails these checks is ignored.
- `TALAO_MODEL_URL` (a named tunnel of yours, or `http://127.0.0.1:8791` in
  development) is not checked; a registered address still wins over it.

## Limits

- Vercel takes requests up to 4.5 MB. The page re-encodes larger photos as JPEG, at
  most 2560 px, before sending them.
- A reading has 60 s (`maxDuration`); readings take 5–25 s. The site waits for the
  model at most 55 s (and stops 2 s before the 60 s run out), then answers 504
  "O modelo demorou demasiado a responder."
- Photos are kept in Postgres, at about 300 KB each. Neon's free 0.5 GB holds about
  1500 readings.
- Each account has `TALAO_USER_QUOTA_MB` (default 200 MB) for its readings, photos
  and thumbnails, the repeated readings too (`GET /api/storage` answers `bytes`
  and `quota_bytes`); past it, a save answers 413, except an edit that does not
  make a reading larger. A saved photo must be a JPEG, a thumbnail a JPEG, PNG or
  WebP data URL of at most 100 KB.
- A reading is kept with the keys the pages send only (others are dropped), at most
  200 item lines and 64 KB of JSON (413 past that).
- Signing in with a password: at most 10 tries in 15 minutes per address; creating an
  account: at most 5 an hour (429 past that).
- Postgres: a connection that does not open in 8 s, a statement in a transaction
  that runs over 15 s (`SET LOCAL statement_timeout`; Neon's pooler refuses it as a
  connection option) and any query with no answer in 20 s fail with a server error.
- History lists carry no thumbnails (`has_thumb`, then
  `GET /api/readings/{id}/thumb`), and the CSV and JSON exports are streamed without
  thumbnails or photos, so neither runs into Vercel's 4.5 MB answer limit.
- Saving a reading needs `Content-Type: application/json` (the pages send it).
- Quick tunnels (`trycloudflare.com`) have no uptime guarantee. For a fixed address,
  use a named Cloudflare tunnel on your own domain and set `TALAO_MODEL_URL`.
- The site reads invoices only while that computer is on, with `tunnel.ps1` running.
  The history and spending views work without it.
- There is no email verification and no password reset; there is no email service.
  An account can be removed in the database (`DELETE FROM "user" WHERE email = ...`
  also deletes its readings).

## Develop

```powershell
npm run dev          # http://localhost:3000, with .env.local
npm run build        # what Vercel runs (types included)
```

For a local model, set `TALAO_MODEL_URL=http://127.0.0.1:8791`. Then, in another
window, run the API-only app with the same key:
`$env:TALAO_API_KEY='<key>'; .venv\Scripts\python.exe app\server.py --port 8791 --api-only`
