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
5. **The model.** On the computer with the model, install cloudflared once
   (`winget install --id Cloudflare.cloudflared`). Start llama-server (pick a model in
   the local page, `.\scripts\start.ps1`), then:
   ```powershell
   .\scripts\tunnel.ps1 -Site https://<your-site> -ApiKey <TALAO_API_KEY>
   ```
   Later, `.\scripts\tunnel.ps1` alone is enough; the site and key are kept in
   `data\site.json`, which is not committed. The tunnel's address changes on every
   start, and the script registers the new one with the site each time.
6. Open the site, choose **criar conta** with an allowed email, and read an invoice.

## Limits

- Vercel takes requests up to 4.5 MB. The page re-encodes larger photos as JPEG, at
  most 2560 px, before sending them.
- A reading has 60 s (`maxDuration`); readings take 5–25 s.
- Photos are kept in Postgres, at about 300 KB each. Neon's free 0.5 GB holds about
  1500 readings.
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
