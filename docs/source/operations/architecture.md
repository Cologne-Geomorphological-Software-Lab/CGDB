# System architecture

CGDB is one Django application with a spatial database and a directory for protected files. Maintenance jobs can run through Dagster, which is optional.

```{figure} ../_static/diagrams/architecture.svg
:alt: Browsers and scripts reach the Django application through a web server over HTTPS. Django uses the database and the protected files and starts Dagster jobs. These use the database and write result files. The browser loads base maps from external services.
:width: 696px
```

- **Web server:** nginx or Apache handles TLS and serves the static files, among them the built map frontend. It passes everything else to Django over WSGI; with nginx, Gunicorn or uWSGI sits in between. See [Deployment](deployment.md).
- **Admin and map:** the admin is at `/` and the map dashboard at `/map/`. The map loads its data from the REST API and saves edits through it.
- **REST API:** scripts log in with a token, the browser uses the admin session. See [REST API](../reference/rest-api.md).
- **File access:** downloads of uploads, backups and exports go through `/files/`, where Django checks role and project first. The web server can send the file after that check. See [Protected files](protected-files.md).
- **Database:** PostgreSQL with PostGIS in production. SpatiaLite is enough for local development.
- **Dagster:** runs database backups, DuckDB exports and integrity checks in their own process. See [Data orchestration](orchestration.md).
- **External map services:** the browser loads base maps and place search results directly from their providers. Only feature queries on WMS layers go through Django, which passes them on to whitelisted hosts.

Which records a request may see depends on the user's role and projects in all three entry points; see [Roles and projects](roles-and-projects.md).
