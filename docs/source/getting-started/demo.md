# Try the demo

With Docker installed, one command starts CGDB with a PostGIS database and synthetic data. No local Python, GDAL or Node setup is needed. Run it in a clone of the repository:

```bash
docker compose -f compose.demo.yml up
```

The first start builds the image and takes a few minutes. Then open <http://localhost:8000> and log in:

| Account | Password | Role |
|---|---|---|
| `demo_pi` | `demo` | Principal Investigator: can view and edit the demo project |
| `demo_viewer` | `demo` | Viewer: can only view it |

```{figure} ../_static/screenshots/map.jpg
:alt: The map dashboard with the demo locations, study area and transect.
```

```{figure} ../_static/screenshots/grain-size.png
:alt: The page of a grain size analysis of a demo sample: clay, silt, sand and gravel, the distribution with its cumulative curve, and the eight fractions.
```

The demo project has a fictional study area with 8 locations, 24 samples and grain size, luminescence, radiocarbon, pollen and geochemistry data. The map at `/map/` shows the locations, the study area and a transect. The six rectangular landform regions are only in the API and the vector tiles; the map no longer has a landform layer. The API documentation is at `/api/v1/schema/swagger-ui/`. All data is invented, including the landform regions.

Maintenance runs (backup, DuckDB export, integrity check) are open to superusers only. To try them, create one:

```bash
docker compose -f compose.demo.yml exec web python manage.py createsuperuser
```

## Not a production setup

The demo runs Django's development server with `DEBUG` on, the accounts have a known password, and the port is bound to `127.0.0.1` only. Use another password with `CGDB_DEMO_PASSWORD=... docker compose -f compose.demo.yml up`. The base maps, the place search and the optional WMS overlays load from external servers and need internet access.

## Stopping and resetting

Stopping and starting keeps the data. To remove the containers and all data:

```bash
docker compose -f compose.demo.yml down -v
```

To run the same checks as CI against a running demo: `bash docker/smoke_test.sh`. Outside Docker, `python manage.py load_demo_data` loads the same data into a development database. It refuses to run unless `DEBUG` is on, and `--reset` recreates the data.
