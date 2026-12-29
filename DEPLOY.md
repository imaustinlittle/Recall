# Deploy runbook

How Recall is built and deployed, plus rollback and backup/restore. Tailored to
the homelab setup: Dockhand on Polaris, GitOps from Gitea, images from GHCR.

---

## How it flows

```
push to main (Gitea) ──> mirror to GitHub ──> GitHub Actions builds backend + frontend images
                                                        │
                                                        ▼
                                              GHCR (:main, :sha-…, digests)
                                                        │
 homelab-stacks (Gitea): stacks/recall/compose.yaml ────┘
   pins the backend image by digest ──> Dockhand git stack "recall" ──> redeploy on Polaris
```

- **Source of truth is Gitea** (`imaustin/Recall`). GitHub (`imaustinlittle/recall`)
  is a backup mirror. It is also where CI runs, because the image workflow in
  `.github/workflows/publish.yml` builds on GitHub and pushes to GHCR.
- **Code** ships as images. The backend bakes the Whisper model, so never build
  it on the host.
- **Deploy config does not live in this repo.** The running stack is the
  Dockhand git stack `recall`, which reads `stacks/recall/compose.yaml` from the
  `imaustin/homelab-stacks` repo. `docker-compose.prod.yml` here is a generic
  reference for people running Recall elsewhere; changing it does not change
  what runs on Polaris.
- **Secrets** are never committed. The stack reads them from an env file
  rendered by OpenBao on the host. `.env.example` in this repo only documents
  the variable names.
- **Auth:** the stack runs with `AUTH_MODE=proxy`. Authentik forward-auth sits in
  front of the frontend, and the API is not exposed on the Traefik network, so
  it is reachable only through the frontend.

---

## What is pinned and what is not

| Service | Image reference | What it means |
|---|---|---|
| `api`, `worker`, `beat` | `…/recall/backend@sha256:…` | Pinned by digest. A new build does nothing until the digest is bumped. |
| `frontend` | `…/recall/frontend:main` | Floating tag. It changes whenever the image is re-pulled. |
| `postgres`, `redis`, `db-backup` | Version tags | Change only when you edit the compose file. |

Because the backend is pinned and the frontend floats, a re-pull of the stack can
put a new frontend in front of an old API. Always bump the backend digest and
redeploy together.

Auto-update and webhooks are off for this stack, so nothing deploys by itself.

---

## Deploying a change

1. **Merge to `main` in Gitea.** The mirror pushes it to GitHub and Actions builds
   new backend and frontend images. Wait for the workflow to finish and note the
   backend image digest (GHCR package page, or the workflow's build summary).
2. **Bump the digest in `homelab-stacks`.** In `stacks/recall/compose.yaml`, set the
   new `sha256:` on `api`, `worker` and `beat` (all three share one image), and
   update the trailing comment (commit short SHA and date). Commit to `main`.
3. **Redeploy in Dockhand.** Open the `recall` stack, sync from git, and redeploy
   with **re-pull images** on so the floating frontend tag refreshes too.
4. **Env or secret change only:** change it in OpenBao, re-render the env file,
   and redeploy the stack. No code push needed.

To pin the frontend as well, replace `:main` with a digest or `sha-…` tag in the
same commit.

### Migrations run automatically
The `api` container runs `alembic upgrade head` on every start. A normal deploy
applies new migrations. Watch the `api` logs on first boot after a schema change.
The `worker` starts at the same time, so if a migration is slow, expect a brief
window where the worker fails and retries.

---

## Rollback

Rollback is a git operation in **`homelab-stacks`**, not this repo:

```bash
git revert <bad-bump-commit>    # restores the previous backend digest
git push
```

Then sync and redeploy the `recall` stack in Dockhand. If the frontend is on
`:main`, pin it to the previous build as well, or it will keep running the new UI.

> ⚠️ A revert rolls back **code and schema expectations, not data** a migration
> already transformed. If a migration changed or destroyed data, restore from a
> backup (below) rather than relying on revert. Additive migrations (a new
> nullable column, for example) are safe to leave in place when rolling back.

---

## Backups (the real safety net)

The `db-backup` service (`prodrigestivill/postgres-backup-local`) runs `pg_dump`
on a schedule with rotation, writing gzipped SQL to the `pg_backups` volume.

Defaults (override in stack env):

| Var | Default | Meaning |
|---|---|---|
| `BACKUP_SCHEDULE` | `@daily` | cron or `@daily`/`@hourly` |
| `BACKUP_KEEP_DAYS` | `7` | daily dumps kept |
| `BACKUP_KEEP_WEEKS` | `4` | weekly dumps kept |
| `BACKUP_KEEP_MONTHS` | `6` | monthly dumps kept |

**Keep backups off this host.** The `db-backup` service writes to a bind mount on
Polaris. Make sure that path is covered by the offsite backup job, otherwise a
host loss takes the dumps with it. In the generic `docker-compose.prod.yml` the
volume is `pg_backups`; to move it, change `- pg_backups:/backups` to a NAS path
such as `- /mnt/nas/recall-backups:/backups`.

### Inspect backups
```bash
docker exec recall-db-backup ls -lh /backups/daily
```

### Restore
Media files live in the media directory mounted at `/data/media` and are **not** in
the DB dump. They survive a DB restore as long as that directory is intact.

```bash
# 1. Stop the app so nothing writes during restore (keep postgres running)
docker stop recall-api recall-worker recall-beat recall-frontend

# 2. Restore a chosen dump (gunzip, then psql)
gunzip -c /path/to/pg_backups/daily/recall-YYYYMMDD-HHMMSS.sql.gz \
  | docker exec -i recall-postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"

# 3. Start the app back up
docker start recall-api recall-worker recall-beat recall-frontend
```

Test a restore at least once so you know it works *before* you need it.

---

## Post-deploy verification

1. App loads at `https://recall.localgrouplabs.com` and you can sign in.
2. **Settings → Diagnostics → Run tests** - Database, Redis, Worker, Ollama,
   HuggingFace (if used), Storage should all be green.
3. For schema changes, confirm the `api` logs show migrations applied with no error.
