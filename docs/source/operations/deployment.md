# Deployment

CGDB is a research data framework. A production deployment needs at least the following.

## Settings

Configure `prototype/local_settings.py`:

- Set a strong `SECRET_KEY`, for example from an environment variable.
- Set `ALLOWED_HOSTS` to your domain.
- Set `DEBUG = False`. CGDB then refuses to start unless `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` and `SECURE_HSTS_SECONDS` are set, so it has to be served over HTTPS.
- Use separate, strong database credentials.

## Server

- Serve Django with a WSGI server such as Gunicorn, uWSGI or Apache with mod_wsgi, not with `runserver`.
- Put a reverse proxy (nginx or Apache) in front of it, with TLS certificates.
- Keep uploads and backups out of every directory the web server serves; see [Protected files](protected-files.md).
- Assign every staff user a role group; see [Roles and projects](roles-and-projects.md).

## Security and operation

- The REST API is rate-limited (`REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`). The counters live in the database cache, so they hold across all server processes. The admin login has its own limit there (`admin_login`).
- The limits for logins and anonymous requests count per client address. Set `API_NUM_PROXIES` in `local_settings.py` to the number of reverse proxies that append the client address to `X-Forwarded-For`: `0` (the default) for Apache with mod_wsgi and nothing in front of it, `1` for nginx or Apache in front of Gunicorn or uWSGI. If it is too low, all clients share one limit; if it is too high, clients can evade it.
- Set up monitoring and logging.
- Apply security updates regularly.
- Back up the database regularly. The backup maintenance job does this on demand; see [Data orchestration](orchestration.md).
- For heavy analytical workloads, consider running Dagster on a separate server, using read replicas or a separate OLAP database, and avoiding heavy jobs during peak hours.

See also Django's [deployment checklist](https://docs.djangoproject.com/en/stable/howto/deployment/checklist/).

(deploying-updates)=
## Deploying updates

`python manage.py deploy` needs `sudo` (it backs up the database and restarts services) and covers everything **after** getting the new code onto the server. `git pull` is a separate, manual step first, run as yourself with your own git credentials, so `root` never needs git access of its own:

```bash
git pull --ff-only
sudo python manage.py deploy
```

`manage.py deploy` runs, in order:

1. a clean-working-tree check
2. a database backup before migrating (SQLite copy or `pg_dump`, whichever is active)
3. `uv sync`, on the Python interpreter the deployment already uses (see below)
4. `npm ci && npm run build`, which compiles the map dashboard's frontend to `static/dist/` and exits (see [Frontend](../getting-started/installation.md#frontend-map-dashboard))
5. `migrate`
6. `move_protected_media`, which moves uploads and backups left under `MEDIA_ROOT` by versions before 2.0.2 (see [Protected files](protected-files.md))
7. `collectstatic`
8. a restart of both services, followed by a check that each is `active` afterwards, not only that the restart command succeeded

`.python-version` sets the interpreter for CI and development, not for the server. `manage.py deploy` keeps the one it was started with, because mod_wsgi only works with the Python version it was built for. To change it, install a mod_wsgi built for the new version, rebuild the virtual environment, and then deploy from it:

```bash
sudo UV_PYTHON=/usr/bin/python3.15 uv sync
sudo python manage.py deploy
```

Always set `UV_PYTHON` when you run `uv sync` by hand on the server; without it, uv follows `.python-version`. If `UV_PYTHON` is set when `manage.py deploy` runs, the command uses that value instead.

Started through `sudo uv run`, the command may run on root's own uv-managed Python under `/root/.local`. A virtual environment built on it does not start: the service user cannot enter `/root`, and systemd reports `203/EXEC`. When `deploy` runs as root without `UV_PYTHON` on an interpreter that not every user can reach, it therefore stops before the backup and names the interpreter it found. Set `UV_PYTHON` to the system interpreter:

```bash
sudo UV_PYTHON=/usr/bin/python3 uv run python manage.py deploy
```

On a failed migration, the error message names the backup's path so you can decide whether to restore it; nothing is rolled back automatically. Before the confirmation prompt, the command lists staff users without a role group, who can't see any project data (see [Roles and projects](roles-and-projects.md)).

The command needs a person at the keyboard: it asks for confirmation (skip with `--yes`), and no cron job, webhook or CI step starts it. `--dry-run` prints every step without executing anything, for example to review it before the first real run on a server. The implementation is in `prototype/management/commands/deploy.py`.
