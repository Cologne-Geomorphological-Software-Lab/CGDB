# Changelog

All notable changes to CGDB are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
What counts as a major, minor or patch release, and how major releases are
named, is described under [Versioning](https://cologne-geomorphological-software-lab.github.io/CGDB/development/guide.html#versioning).
Upgrade steps for major versions are in [MIGRATING.md](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/blob/main/MIGRATING.md).

## [Unreleased]

### Changed

- The documentation shows the CGDB mark in its header, which takes the
  token sidebar (#0E1B24) instead of the theme's blue, so every layer of the
  mark keeps at least 5.6:1. The screenshots in the README and
  on the demo page show the new design (#482).
- The access denied page shows a lock above the heading and offers its ways
  back as buttons: "Go back" and "Dashboard", the primary one (#479).
- Start page colours from the design tokens (#477): the share bars of the
  projects use the stage colours, and the sparklines and the bars of the
  measurement list the primary colour. Warnings, such as overdue orders,
  faults in the to-do queue and analyses with raw data missing in the
  sample list and the tab counters, are dark amber on a light amber tint
  instead of Unfold's orange.
- Lists (#478): identifiers of samples, locations, core sections, layers
  and orders are set in Plex Mono. The sample status marks reviewed in the
  primary colour, accepted in green and rejected in red; draft and archived
  are grey, archived no longer orange. An empty list says whether a filter
  or a search is active ("No samples match the filters or the search.") or
  there are no records yet, and offers "Reset filters" only when there is
  something to reset.
- The sidebar follows the design (#480): group titles in Plex Mono capitals,
  items 40 px high, the active item on a light tint of the primary colour in
  both themes. Superusers see the installed version and its codename next to
  "CGDB"; other users and public pages do not.
- CGDB has a new logo: three layers offset along a fault (#450). The admin
  shows it next to "CGDB" in a light and a dark version, the browser tab
  shows it as an SVG favicon with the PNG icons as fallback, and the README
  banner is new. The README states that the logo is not covered by the MIT
  License.
- The admin has the colours and font of the new design (#451): new primary
  and neutral palettes and IBM Plex Sans and Mono, with Inter for
  characters Plex lacks. In dark mode the action bar of a list is a darker
  blue, so that its white text stays readable. `design/tokens.json` holds
  every design value; `static/css/tokens.css` and the palettes in the
  settings repeat those CGDB uses, and a test fails when they disagree.
- The login page shows the illustration of the major version, Morro de
  Arica for CGDB 2, in a day and a night version beside the form, or above
  it on narrow screens (#453). It shows the major version and links to the
  documentation and to GitHub, but not the exact version, which would help
  to find known vulnerabilities of an installation. A wrong password shows
  Django's error text in a red box above the form.

### Added

- The documentation has a section Design (#455): principles, brand,
  colours, type, layout and components, data graphics, the map, the login
  series, accessibility and writing. Every table of values is built from
  `design/tokens.json`, and the build fails if a documented colour pair
  falls below its contrast. The rules apply to new interfaces and to
  components that are rebuilt anyway. The page on upgrading Unfold lists
  where Unfold's markup differs from the design and whether CSS, a setting
  or a template copy closes the gap.
- The location import and export have a `location_type` column (#496). It
  takes the stored values, such as `observation`; an unknown value is an
  error that lists the allowed ones. Without the column, or with an empty
  cell, existing locations keep their type and new ones get
  `sampling_location`. Older versions refuse a file with this column.

### Fixed

- The import template lists the allowed values of columns with grouped
  choices, not the names of the groups (#496).
- The list of codenames for major releases left out Talca, the capital of
  the Maule region (#481). Version 10 is now Talca, and the names after it
  move down one version, up to 17 Punta Arenas.

## [2.2.0] - 2026-12-25 "Arica"

### Added

- A cosmogenic nuclide dating records the lab that measured it, as an
  organisation (#463). The form offers those of kind "Laboratory", the list
  filters by lab, and the export and the API field `lab` give the lab's
  name. Existing datings have no lab.
- The samples tab of an order shows each sample's project, preparation
  state, custody status, storage location and analyses, with links to the
  sample's tabs and an "Add…" menu for the measurements the user may add
  (#414). Samples of projects the user cannot see show only their
  identifier. The order's page has the buttons "Complete" and "Cancel",
  and the order list the actions "Complete orders" and "Cancel orders";
  completing still needs every item done, failed or not measurable.
- The list of locations shows whether samples were taken, derived from the
  recorded samples, and filters by it (#367). The location form no longer
  asks for it.
- The location API returns `has_samples`, derived from the recorded
  samples, and filters by it with `?has_samples=` (#367).
- Measurement fields check their values on entry and in the table import
  (#417): shares in percent lie between 0 and 100, errors and other values
  that cannot be negative are at least 0, and the cosmogenic shielding
  factors lie between 0 and 1. A grain size row imported with fractions but
  without measured data is rejected when they add up to more than 1 % away
  from 100 %. The integrity check reports stored values outside these
  limits.
- The grain size chart shows the cumulative distribution as a second curve
  in its own colour, against a right axis from 0 to 100 %; hovering a bin
  shows its share and the cumulative share (#417).
- Each analysis tab of a sample shows its number of measurements (#219): in
  orange with a warning sign while some have no raw data, with a subdued
  title while there are none. The labels in the "Analyses" column of the
  sample list open these tabs.
- The lists of all analyses show each row's sample, filter by project and
  search by sample identifier (#219).
- Fields of the sample and measurement forms whose label does not say
  enough have a short explanation, and labels name their unit or range
  (#409). A "Field reference" link on each of these forms opens the table
  of its fields in the documentation, which is generated from the same
  texts; "Documentation" in the sidebar opens the whole documentation.
- A saved measurement shows its key figures above the form: ages and doses
  with their errors, the value of a generic measurement, and the pollen
  spectrum of a counting (#409). A grain size analysis shows clay, silt,
  sand and gravel, its distribution as a chart beside the eight DIN EN ISO
  14688-1 fractions, and its statistics, standard and Folk & Ward, as one
  table. Shares are shown to 0.1 % and ages to 0.001 ka,
  rounded half up; stored values keep their precision.
- A campaign can be shared by several projects (#368). Its form lists the
  participating projects next to the lead project. Members of a
  participating project see the campaign and choose it for their locations
  and transects, in the forms, the API and the location import; only
  whoever may change the lead project may change or delete it. The upgrade
  adds a project as participating project to each campaign of another
  project that its locations or transects already use.

### Changed

- The lab of a radiocarbon date is an organisation instead of one of
  "Poznań", "Beta Analytics" and "Other" (#407). A new lab is added as an
  organisation; the form offers those of kind "Laboratory", and the list
  filters by lab. The lab result import of an outgoing order takes the
  order's organisation, which before became "Other" unless it was one of
  the two labs. The table import and export, the API field `lab` and the
  filter `?lab=` keep using the lab's name; an import with "Other" is
  refused, and an empty lab means unknown. The upgrade turns "Poznań" and
  "Beta Analytics" into organisations of these names, using an existing
  organisation of the same name, and empties "Other". In the DuckDB
  export, radiocarbon dates have the column `organisation_id` instead of
  `lab` (`organisation` where the export settings list the fields), and
  the export includes the organisations (#471). The upgrade renames `lab`
  to `organisation` in the export settings of radiocarbon dates.
- Storage, custody and orders have their own documentation pages,
  "Samples and storage" and "Orders", split off "Roles and projects"
  (#369). New are the rules by which a sample's location, layer, core
  section and parent sample must agree, how core sections are split,
  where "samples taken" comes from, and a walkthrough of an internal
  handover.
- The statistics of a grain size analysis are no longer form fields: they
  come from the imported `.$av` file and are shown in the table above the
  form (#417).
- A sample's analysis tab opens the measurement directly when there is
  only one; with several, its list shows their key figures (#417).
- The CI lint job also runs vulture and pylint (duplicate code), like the
  local hooks (#426).
- The "Field reference" link says that it opens a new tab and shows when it
  has the keyboard focus (#417).
- The start page is laid out anew (#404). The totals come first; each
  compares the records new in the last 30 days with the 30 days before and
  shows the new records per month over twelve months as a small line. "To
  do" joins "Needs attention" and "My orders" into one list: overdue orders
  and maintenance faults first and in orange, then the counts, then the
  other open orders. "Projects" shows one segmented bar per project in
  which each sample counts once, as accepted, reviewed, measured or open,
  because a sample can be accepted without an analysis. "New samples per
  month" replaces the line chart with bars split by the same stages.
  "Measurements by type" lists the analysis types, most first, and
  "Locations by type" the share of each type; the split by data source is
  gone. On a phone the rows wrap instead of being cut off.
- On a sample's page, its storage, custody status and history are in the
  tab "Custody" next to "Properties" and "Tags" (#219).
- A sample's analysis tabs have no filters or search; they list only the
  sample's few measurements (#219).
- Every list shows its filters the same way: above the list, as dropdowns,
  options or date ranges, applied with a button (#219).
- A measurement added from a sample's tab belongs to that sample: the form
  shows the sample instead of asking for it (#409). Elsewhere the sample and
  the raw data are chosen with a search field on every measurement form,
  instead of a dropdown on some and an ID field on others.
- Field labels and tab names of the measurement forms are uniform, such as
  "Lab ID" for the three lab ID fields and tab names in sentence case
  (#409).
- Fields that belong together, such as a value and its error or top and
  bottom depth, sit side by side on the forms instead of one per row
  (#409).
- The grain size distribution is drawn above the form as a chart that
  follows light and dark mode and shows each bin's share on hover, instead
  of an image in the tab "Plot". The tabs "Plot", "Fractions",
  "Statistics — Standard" and "Statistics — Folk & Ward" are gone (#409).
- Numbers in lists keep their digits aligned from row to row, and values
  with an error use the site's number format (#409).
- The forms of locations, campaigns, core sections and transects choose
  their project, reference, campaign, study area, location and source
  section by name in a search field instead of by database number (#215).
  The search offers only records the form accepts, and campaigns and study
  areas are listed by label. Raw measurements choose their device,
  accessory and researcher the same way, generic measurements their
  measurement series.
- A location uses only a campaign that its project leads or participates
  in, as transects do (#368). The location import looks the campaign up
  among those open to the row's project. Location identifiers are unique
  per project, also within a shared campaign; the database keeps them
  unique per campaign only for literature locations, which have no
  project.

### Deprecated

- `Location.sampling`, entered by hand, is no longer written and will be
  removed in 3.0.0 (#367). Whether samples were taken is derived from the
  recorded samples. The upgrade tags each location marked as sampled
  without a recorded sample "samples not recorded", so these can be
  found and their samples entered.
- The location API field `sampling` and the filter `?sampling=` (#367).
  Until 3.0.0 both are an alias of `has_samples`; the schema marks the
  field as deprecated. Values sent for `sampling` are ignored.
- The column `sampling` of the location table import and export (#367).
  The export writes whether samples are recorded; the import ignores the
  column and warns once after the import. The import template no longer
  lists it.

### Fixed

- Samples, core sections and containers inside a box, core tray or bag
  follow its custody events (#408). Shipping a box used to leave its contents "in
  storage" in a box that was gone. Now each object inside gets the same
  event with the container as its location, and its history links the
  container. A backdated event reaches what was in the container on that
  date; objects consumed, disposed or split are left out. A shipped
  container keeps its last place instead of losing it, has a custody
  status of its own, and the storage location list shows it, filters by
  it and names the organisation after the path. The upgrade brings
  existing data in line: for each container whose latest event is
  "shipped", "returned to owner" or "disposed", it repeats that event for
  what was in the container at the time. Older events of a container are
  not repeated; they do not change where its contents are now.
- A PATCH on a location without `location` gets a 400 with "This field is
  required." instead of a server error (#439).
- mypy and basedpyright pass again. The mypy 2.5 update had made uv fall
  back to django-stubs 1.9.0; django-stubs now needs at least 6.1 and stays
  below 6.1.3, whose stricter types for nullable fields are not handled yet,
  with mypy at 2.4 (#441).
- The landform list of the API leaves out the geometry again after a
  landform's detail has been requested or the API schema generated; until
  the process restarted, it returned the full geometries from then on
  (#438).
- The autocomplete lists for locations, layers and samples page through a
  fixed order, so with more than 20 hits each entry appears exactly once:
  locations and samples by identifier, layers by location and layer number.
  The change lists keep their order, newest first (#428).
- The bulk tag actions of locations and samples take Django 6.1's
  `action_location`, so the admin no longer warns that the old
  `get_actions()` signature is deprecated (#427).
- The local pre-commit hooks run through `uv run` and work on Linux and
  macOS, not only on Windows. They run the same commands as the CI lint
  job; the mypy hook checks the whole project instead of two files, and
  ruff comes from `uv.lock` instead of its own pin. The unused `ty.ini` is
  removed (#426).
- The README shows current screenshots, kept under
  `docs/source/_static/screenshots/` and shown on the demo page too, and no
  longer links to `CONTRIBUTING.md` and `SECURITY.md`, which moved to the
  organisation. The development guide moved from `DEVELOPMENT.md` into the
  documentation, with the apps `geodata` and `raster_data` and the version
  in `pyproject.toml` added to it (#424).
- The custody history of a sample can be opened again, in the tab
  "Custody" of its page (#406, #219).
- The breadcrumbs of a sample's analysis pages name the sample, and the
  total next to a filtered result counts the sample's measurements, not
  all of that type (#219).
- In the lists of luminescence and cosmogenic datings, a value or error of
  0 is shown instead of "—" or being left out (#409).
- The grain size import names the files it reads as Beckman Coulter `.$av`
  files; its error message asked for a Sympatec export (#409).

### Security

- The API lists of samples and layers no longer include those of
  literature locations for users outside their project (#446). Opening
  such a sample returns 404 like any sample of a foreign project, not 403;
  its measurements were already hidden. The literature location itself
  stays visible to every role.

## [2.1.0] - 2026-12-13 "Arica"

### Security

- Editing a project, including its member list, needs the role "Principal
  Investigator" in addition to membership. Other members see the project
  read-only. This also applies to users who created a project: assign them
  the role if they should keep editing it. The role group receives the
  permission on the next `migrate`.
- The admin login accepts 30 attempts per hour and client address, and the
  rate limits no longer trust the `X-Forwarded-For` header by default.
  Behind a reverse proxy that connects over HTTP, such as nginx in front of
  Gunicorn, set `API_NUM_PROXIES = 1` in `local_settings.py` before
  upgrading; otherwise all users share one login limit (#327).
- Adding and deleting samples, layers, sites, photos, pollen counts and
  element maps on their parent's page needs the add or delete permission on
  the project, as on their own pages. Before, the role alone decided, so a
  "Principal Investigator" could delete them there without the delete
  permission, which is granted separately on the project's page.
- The form of a raster dataset offers and accepts only scenes of projects
  the user can view, as the REST API does. Scenes already in a dataset stay
  there. Datasets may combine projects on purpose; list the links between
  projects with `RasterDataset.scenes.through.objects.exclude(
  rasterscene__project=F("rasterdataset__project"))` and remove those that
  should not exist.
- The author page lists existing references read-only, with a link to each.
  Before, anyone whose role can edit references could change or delete them
  there, although only users with the permission on the single reference,
  usually its creator, may do so. New references can still be added on the
  author page (#334).
- "Recompute metadata from file" on raster scenes needs the permission to
  change the scene and reads a relative `corpus_path` below
  `RASTER_CORPUS_ROOT`, as its validation always assumed. Before, it read
  relative to the server's working directory, which could be a file outside
  the corpus. Links that lead out of the corpus are not followed.
- Filters and forms in the admin list and accept only records of projects
  the user can view. Before, they named the projects, campaigns, study
  areas, sites, transects, locations, samples, layers, tags and raw
  measurements of every project. Values a record already has stay
  selectable (#345).

### Added

- A Docker demo: `docker compose -f compose.demo.yml up` starts CGDB with
  PostGIS, the Dagster daemon and synthetic data, without a local Python,
  GDAL or Node setup (#279). See "Try the demo" in the README. It runs with
  `DEBUG` on and a known password and is not meant for production. Release
  tags publish the image to GHCR for amd64.
- `manage.py load_demo_data` creates the demo project, the accounts
  `demo_pi` and `demo_viewer` and six landform regions. It can run
  repeatedly without duplicating data, `--reset` recreates everything, and
  it refuses to run unless `DEBUG` is on.
- Radiocarbon datings have an `age_error` field for the uncertainty the
  laboratory reports, in the same unit as `age`. It is optional, appears in
  the admin, the API, the table import and export, and existing datings
  keep an empty value. A date without its uncertainty could not be
  calibrated or published (#194).
- Researchers have their own given name, family name, email address and
  organisation, so people who never log in, such as external partners,
  former staff or co-authors, can be entered without a user account.
  Organisations (universities, labs, companies) have their own admin page;
  the role groups may view, add and change them. A filled ORCID must be
  unique, and the admin warns when a new researcher has the same name as an
  existing one (#355).
- Storage locations record where samples and cores are kept: buildings,
  rooms, cabinets, shelves and freezers, and the boxes, core trays and bags
  inside them, each with a short code for labels and the full path such as
  "Bldg 13 › Core store › Box 17". Every role sees them in the admin under
  Laboratory and in the read-only API at `/api/v1/storage-locations/`; the
  group "Laboratory" edits them. Run `manage.py create_permission_groups`
  after upgrading so that the groups receive the new permissions. Storage
  locations are the first part of sample logistics; what is stored where
  follows with the custody history (#358).
- Boreholes record how they were drilled. Drilling methods are a list that
  superusers keep in the admin; every role can choose from it. A liner
  requires a method that can drill with one.
- Core sections record the kept parts of a borehole's core: segments and
  their archive and working halves, with drilled depths. The admin action
  "Split into halves" creates both halves and keeps the whole section for
  samples taken before the split. A sample taken from kept core points to
  its section, which must belong to the sample's location and contain its
  depths; a subsample comes from its parent's section or a half of it.
  Locations show whether core material is kept, and the API lists
  sections at `/api/v1/core-sections/` and drilling methods at
  `/api/v1/drilling-methods/`. The DuckDB export includes both. Run
  `manage.py create_permission_groups` after upgrading so that the groups
  receive the new permissions (#359).
- Custody history: samples, core sections and containers carry a list of
  events (stored, moved, shipped, received, returned to owner, consumed,
  disposed, and for core sections split). Each event records when it
  happened, who did it and, for shipments, the organisation. Samples and
  core sections show where they are now and their custody status, as list
  columns, filters and in the API; the storage filter includes everything
  inside the chosen location. The changelist actions "Move to…", "Mark
  consumed" and "Mark disposed" record events for the selected objects,
  and moving a box moves its contents with it. Events cannot be changed or
  deleted; after consumed, disposed or split a further event needs a
  reason in the note. A new subsample starts where its parent is, and
  "Split into halves" puts both halves where the section was. A storage
  location's page lists what is stored there. Run
  `manage.py create_permission_groups` after upgrading so that the role
  groups receive the new permissions (#360).
- Samples have a preparation state: unprocessed, in preparation or
  prepared. It is set by hand, also for many samples at once with the
  action "Set preparation state…", and is separate from the review status
  and from where the sample is kept. The migration sets samples that
  already have a measurement or raw data to prepared. The sample list
  shows preparation state, custody status and an "Analyses" column with
  one label per analysis type, orange where raw data are missing, each
  with a filter (#361).
- Orders record how samples change hands: an internal handover to a student
  assistant, samples sent to an external lab, or samples received from an
  external client as a service. An order has a reference, a direction, a
  responsible person, assignees, a status (draft, open, completed,
  cancelled), a due date and an optional billing reference; its items list
  the samples with the external lab's or client's number. Orders are under
  Laboratory › Orders; the sample list has the action "Add to order…". A
  sample is in at most one open outgoing order. Internal and outgoing
  orders are managed by whoever may change the projects of all their
  samples, incoming service orders by the service project's principal
  investigators. Custody events can name the order item they belong to.
  Run `manage.py create_permission_groups` after upgrading (#362).
- The assignees of an open order work on its samples without being members
  of the samples' projects, for example a student assistant who prepares
  them. They see each sample with its project and location by name, but no
  coordinates and no other samples of the project. They set the
  preparation state, record custody events, add subsamples, which join the
  order, and add measurements and raw measurements; they change only the
  measurements they made and delete nothing. Their role must allow each of
  these. The access ends when every order holding the sample is completed
  or cancelled. The REST API applies the same rules, and sample records
  there name the location (#363).
- Projects have a kind: research, service or shared. An incoming service
  order names the lab doing the work, a research group whose head leads the
  work, and an external client; saving it creates a service project of its
  own, which is never public. The order list can receive samples from a
  list of client identifiers, return them to the client and export their
  samples and measurements as CSV files or an Excel workbook. Set the head
  of each lab's research group before the first service order. The
  upgrade marks a project named "Shared Resources" as shared (#364).
- Outgoing orders track the samples sent to an external lab. The order list
  records the shipment, which puts each sample at the lab, stores the lab's
  numbers from a pasted two-column list, and records which samples came
  back and where they are stored. The radiocarbon import can match rows to
  the samples of an open outgoing order by the lab's number and marks the
  matched items done. The order list shows how many items are still open.
  An order can be completed only when none is open; set the remaining
  items to done, failed or not measurable first (#365).
- The start page shows what needs doing. "Needs attention" counts the
  user's own draft samples, reviewed samples waiting for acceptance in the
  projects a PI leads, samples without analysis, luminescence and
  radiocarbon ages pending review, and for superusers the findings of the
  last integrity check and failed maintenance runs. Each count opens the
  list of those records. "My orders" lists the open orders the user runs
  or works on, with due date, progress and the samples still at an
  external lab, overdue ones first; PIs also see open orders that hold
  samples of their projects. "Project progress" shows the five active
  projects of the user with the most samples not yet accepted, and how
  many samples are measured, reviewed and accepted (#218, #366).
- The luminescence and radiocarbon lists filter by data quality.

### Changed

- The list of maintenance runs opens on the runs that are pending or
  running. The tabs "Finished" and "All" show the other runs (#190).
- The admin speaks one language. Every page title ends in "CGDB" instead
  of "Django site admin", the sidebar says "CGDB", and the dashboard is
  called "Dashboard". Apps, models and fields have readable names in
  sentence case: "Literature" for references, "Maintenance" for maintenance
  runs, "Measurements" for the analysis app, "Projects and people" for
  projects, researchers and organisations, "pollen counting", "pollen
  taxon" and "pollen count" for the pollen models, and "ORCID iD", "ISO
  code" or "number of bands" instead of field names. Units appear in the
  labels, for example "age [ka]". The migrations change display names
  only (#212, #252).
- Dates and times are shown as ISO 8601, for example "2026-11-04 10:51",
  in the time zone Europe/Berlin. The database keeps storing UTC. Date
  fields no longer warn that the user is two hours ahead of the server
  (#212, #274).
- Add forms leave out the ID and the created and modified fields, which
  stay empty until the record is saved (#274).
- The add button says what it adds, for example "+ Add sample", instead
  of showing a bare "+". The add form itself no longer shows it (#274).
- django-unfold may only move within one minor version, now 0.112.
  Dependabot proposes its updates as a pull request of their own, and
  `docs/source/development/unfold.md` lists the templates to compare
  before an upgrade (#213).
- The dashboard tiles count new records, "+24 new in the last 30 days",
  instead of showing an unlabelled percentage (#212).
- A luminescence dating is named by its sample, laboratory ID and mineral,
  for example "S-12, CLL-1, Quartz", instead of "ID-1 Unknown" (#212).
- django-import-export is installed with its xlsx extra, which adds
  openpyxl. Besides the order export, the import and export pages of
  the admin now offer Excel files too (#364).
- "Liner" can only be set on boreholes. Locations of other exposure types
  or without one that have it set fail on their next save: list them with
  `manage.py list_misplaced_liners` before upgrading and give them the
  borehole exposure type or clear the liner (#359).

- A researcher's name no longer comes from the linked user. The upgrade
  copies first and last name from the user once; later changes to the user
  do not carry over. Researchers without a user, or whose user has no last
  name, get the family name "(unnamed)": list them with
  `manage.py list_unnamed_researchers` and enter their names in the admin.
  If two researchers share an ORCID, `migrate` stops and names it; merge or
  correct the records and run it again. The sidebar shows "Researchers" to
  everyone who may view them, no longer only to those who may view user
  accounts (#355).
- A project no longer needs a research group, and a research group no
  longer needs a head, so service projects and projects led from outside
  need no placeholder group. The field "Principal investigator" on a
  project is now labelled "Project lead" and says that it grants no access;
  saving a project warns about leads who have a user account but are not
  members. The "+" next to it opens a short form with name, position and
  organisation, and academic rank defaults to "unknown" (#356).

- The REST API answers in JSON only. Its browsable HTML pages and their
  login at `/api-auth/` are gone, because their forms listed the records of
  every project. Use Swagger UI at `/api/v1/schema/swagger-ui/` instead
  (#345).
- The DuckDB export writes list and dict values (`GrainSize.classes`,
  `measured_data`) as JSON text and decimal values (`RadiocarbonDating.age`)
  as floats. Before, lists arrived as Python reprs such as `[0.04, 0.05]`
  and decimals as text, which no reader could parse without guesswork.
  `Pollen`, `PollenCount` and `Parameter` are exported as dimension tables,
  so pollen counts and the names of geochemistry parameters can be rebuilt
  from the file; existing installations receive the three table
  configurations on the next `migrate` (#284).
- The code that turns project membership into permissions moved from the
  project admin to `prototype.access.sync_member_permissions`, so other code
  can grant membership the same way. Behaviour is unchanged.
- The documentation moved from the README to a Sphinx site in `docs/`,
  written in Markdown (MyST): getting started, operations, development and a
  reference with the REST API, the data model of every app, this changelog
  and the migration guide. The README is now a short overview with links.
  `myst-parser` is a new dependency.
- The map has no sidebar any more. A "Layers" button in the toolbar opens
  a panel over the map with the basemap, our own layers and the geological
  overlays. The location filter sits under "Locations", because it only
  acts on them, and shows how many filters are active. The panel starts
  open on wide screens and closed on narrow ones; Esc closes it (#341).
- Table imports and exports of locations name the project by its label,
  for example "TOB01", instead of its database ID. Files that still carry
  IDs in the project column are refused with "There is no project with
  label …"; replace the IDs with labels. Exports of luminescence,
  radiocarbon and grain size data have a project column next to the
  sample (#246).
- The totals on the start page link to their lists and count the new
  records of the last 30 days. The measurement total counts every analysis
  type, including cosmogenic nuclides, micro-XRF and pollen counts, and the
  sample and measurement totals include the samples of the user's open
  orders, as the lists do. One chart shows new samples and measurements
  per month instead of three.

### Removed

- The period switch and the "About CGDB" card on the start page.
- The basemaps CartoDB Light and Dark, which only showed an "API key
  required" tile, and Google Satellite, whose tile address is not a public
  API. Esri satellite imagery now goes up to zoom 19 and names its sources
  (#341).
- The Murphy landform layer on the map (#248). The landform data, its API
  and the vector tiles stay for now.

### Fixed

- Table imports read the CSV files a German Excel writes: semicolons or
  commas, UTF-8 or Windows encoding, and decimal commas such as "6,96" in
  semicolon-separated files. Errors say what is wrong in words instead of
  "'InvalidDimensions' encountered while trying to read file". A file with
  unknown or missing columns is refused before the preview, naming them.
  A reference that matches nothing, or more than one record, names the
  value, for example There is no project with label “TOB”, or Sample
  “S-12” exists in BRA01 and TOB01. Add a project column with the project
  label. Lookups
  only consider projects and samples the user may see. Each import page
  offers an Excel template with the columns and, on a second sheet, which
  values each column accepts (#246).
- The map search finds our own locations, study areas and transects by
  name, among the data the map has loaded, so it shows nothing the user may
  not see. Places on OpenStreetMap are searched only on request, and the
  map no longer jumps to the first place found. Choosing a hit zooms to it,
  marks it and opens its popup (#247, #341).
- A study area or transect drawn on the map shows its full popup right
  after saving, with project and admin link, instead of an empty one. A
  notice confirms the save. The dialog for a new feature marks required
  fields, says which one is missing, limits the length to the database
  field, and closes with Esc. A transect's description is optional, as in
  the admin (#266, #341).
- Map controls have names for screen readers: opacity sliders, the search
  field, the filter fields and the legend buttons. Opacity sliders are
  hidden while their layer is off. Coordinates show S and W instead of
  negative values marked N and E (#341).
- A sample refuses a top depth below its bottom depth and a negative
  weight; equal depths stay allowed for literature data with only a
  midpoint. The labels name the units: "depth top [cm]", "depth bottom
  [cm]" and "weight [g]". Samples saved before with such values fail on
  their next save: `manage.py list_inconsistent_samples` and the integrity
  check now list them as V1 and V2. The radiocarbon form warns about
  unsaved changes like the other measurement forms (#340).
- Active and hovered entries are readable in dark mode. Unfold shows them
  in the primary colour, whose middle shade had only 2.5:1 contrast on the
  dark background. In dark mode, `static/css/styles.css` now uses two
  lighter shades of the same palette, with at least 5.6:1 (#339).
- Admin lists show their columns again. The list template was still a
  copy from Unfold 0.99, whose table classes Unfold 0.111 no longer
  ships, so every row ran from the left without columns. The copied
  breadcrumb template is refreshed as well, the unchanged copy of the
  page frame is removed, and the micro-XRF element maps inline uses
  Unfold's inline class, so its `show_title` option applies (#213).
- The sample form's project and location fields work together. Choosing
  a location fills in its project, the location search shows only
  locations of the chosen project, and choosing another project empties
  a location of a different project. The search of every project field
  offers only projects in which the user may add data; before, it also
  offered view-only projects, which the form then refused with "Select a
  valid choice". A refused project or location now says that rights are
  missing (#270).
- "Trigger selected maintenance job(s)" no longer marks runs as failed on
  Windows with a GDAL error. Dagster cannot load GDAL there, because its
  SQLite run storage loads an older `sqlite3.dll` first. The action now
  leaves the runs pending and names the `manage.py run_maintenance_job`
  command for each. On Linux, where CGDB runs, nothing changes; a test in
  CI checks that Dagster loads the jobs there (#250).
- The demo image starts again. Its build context left out the logistics
  app, so the web container stopped with `ModuleNotFoundError` since the
  storage location register (#376). A test now checks that every app of
  the repository is in the image.
- `manage.py deploy` run as root without `UV_PYTHON` stops when its
  interpreter lies where the service user cannot reach it, for example
  root's own uv-managed Python under `/root/.local` after
  `sudo uv run python manage.py deploy`. Before, it rebuilt the virtual
  environment on that interpreter, and the services failed to start with
  systemd error 203/EXEC. The message names the interpreter and says to
  set `UV_PYTHON` to the system interpreter.
- A sample's location, layer, parent sample and project must agree. A layer
  must belong to the sample's location, a subsample must have its parent's
  location, project and layer (or no layer), and a sample cannot be its own
  ancestor. Empty fields are filled from the parent, then from the layer.
  A layer with samples cannot move to another location, and a sample with
  subsamples cannot change location or layer alone: the new action "Move
  with subsamples" moves the whole tree. On a sample's page the layer and
  parent choices show only matching entries. The integrity check reports
  samples that break the rules. Samples saved before can break them and
  fail on their next save: list them with
  `manage.py list_inconsistent_samples` after upgrading and correct them
  in the admin (#357).
- Project members can add, edit and import measurements for samples that have
  a project but no location. The admin now takes the project from the sample,
  as the REST API does, also in lists, on the dashboard and in the project
  filter of raw measurements. Before, such measurements were hidden from
  everyone but superusers (#338).
- `manage.py deploy` keeps the Python interpreter the deployment runs on.
  Before, `uv sync` followed `.python-version`, could rebuild the virtual
  environment on Python 3.13 and left a server whose mod_wsgi uses another
  version answering every request with an error. The deployment guide says
  how to change the interpreter on purpose (#306).
- Project members can add and edit raw measurements in the admin again. The
  form failed with a server error for everyone but superusers. It offers
  only samples of projects the user can view.
- Moving a location on the map asks for confirmation and names the distance;
  "Cancel" puts the marker back. Locations inside a cluster can no longer be
  dragged. Before, dragging a cluster moved one of the hidden locations and
  saved it without notice (#333).
- When saving an edit on the map fails, the location, study area or transect
  returns to its saved geometry. Before, the map kept showing the unsaved one
  until the page was reloaded (#333).
- A page the user may not open shows a styled "Access denied" page inside
  the admin layout, with the sidebar, a way back and a note on what access
  needs (a role group and project membership). Before, it was a bare
  "403 Forbidden" on a white page. The other dead ends from the same
  report, "Delete selected" offered to Viewers and a sidebar link to Data
  Sources that Viewers could not open, were closed by the role groups in
  2.0.2; tests now pin both (#245).
- The radiocarbon dating API now returns `data_quality` and `quality_note`,
  which the admin and the import already had (#283).
- "Save" on a measurement form shows the success message again and returns
  to the sample's tab for that analysis, where the new record is listed.
  Before, it landed on the sample's own tab with no message, as if nothing
  had been saved (#242).
- A `.$av` grain size upload that cannot be parsed is reported as an error
  on the file field and nothing is saved. Before, the admin answered with a
  server error and the form was lost. The file is now parsed while the form
  is validated and no longer passes through a temporary file (#241).
- A location whose coordinates PROJ cannot transform to WGS 84 is reported
  as an error on the coordinate fields instead of a server error. On
  Windows, the OSGeo4W setup now sets `PROJ_DATA` as well as `PROJ_LIB`, so
  a `PROJ_DATA` inherited from another program no longer breaks every
  transform, and a system check tries one UTM transform at startup (#249).
- The analysis tabs (Grain Size, Radiocarbon Dating and so on) appear only
  on pages that belong to one sample. On the sample add form they linked to
  the global measurement lists, and following one discarded the unsaved
  sample (#271).
- `settings.py` now serves the project's `static/` directory and stores
  uploads under `media/` by default, so a `local_settings.py` written after
  the installation guide no longer loses the logo and the stylesheet of the
  geometry widget, which left study areas, transects and landforms without
  a map to draw on (#253, #212). Production settings still override
  `STATIC_ROOT` and `MEDIA_ROOT`.
- The grain size fractions are labelled as what they are, the DIN EN ISO
  14688-1 classes (2 / 6.3 / 20 / 63 / 200 / 630 / 2000 µm), instead of
  "Wentworth". Values are unchanged (#193).
- A reference can be saved with a single author and without an abstract;
  "Second author" and "Abstract" are optional. The form rejects a lead
  author who is also listed as second author, the workaround the old rule
  forced. Existing references may carry that workaround: list them with
  `Reference.objects.filter(second_author=F("lead_author"))` (#243).
- Tags are optional on layers, as on locations and samples, and the layer
  form offers and accepts only tags of the layer content type. Before, a
  layer could not be saved without a tag, and tags made for samples were
  accepted (#251).
- A raw measurement only accepts samples of its own project; the error
  names the samples that belong elsewhere, and the change form offers only
  the project's samples. Existing records are not changed: list them with
  `RawMeasurement.objects.exclude(sample__project=F("project"))` (#244).
- A location identifier must be unique within its project, as the form
  always claimed. Until now only (campaign, identifier) was enforced, so
  locations without a campaign could share an identifier and references
  to it became ambiguous. The rule is validated on every save path, in the
  admin, the table import and scripts; the database constraint follows in
  3.0 (#256).
- A pollen counting accepts each taxon once; a second row for the same
  taxon is rejected in the admin and on save. The constraint and the
  decimal `number` field follow in 3.0 (#285).
- `manage.py check_duplicates` lists the locations and pollen counts that
  already violate these two rules, so they can be resolved before the
  upgrade to 3.0.
- A grain size distribution is checked before the fractions are computed
  from it, in the admin, the API and the table import: `classes` and
  `measured_data` must be lists of numbers of the same length, the classes
  positive and increasing, the values not negative and not all zero.
  Before, lists of different length were truncated silently while the
  percentages were still divided by the sum of the full list, so the
  stored fractions did not add up. One value per class remains the rule
  until #195 settles bin boundaries (#282).

## [2.0.2] - 2026-11-15 "Arica"

### Security

- Working with project data now needs both the permission from the user's
  role group and the permission on the project, in the admin, the REST API,
  table imports, photo downloads, landform tiles and the map dashboard.
  Before this, membership in a project was enough to edit its data, even for
  users in the "Viewer" group, who were also offered "Delete selected" in
  the admin (#245). Staff users without a role group lose access to project
  data: assign each of them "Viewer", "Researcher" or "Principal
  Investigator" before upgrading. `manage.py deploy` names these users
  before it asks for confirmation.
- The admin checked raw measurements against the project of their samples,
  which it could never reach, so only the role decided: a "Researcher" who
  could only view a project could change and delete its raw measurements.
  The admin now uses the measurement's own project, as the REST API does;
  the list shows raw measurements by that project.
- Uploaded files (field photos, raw and processed measurement data, analysis
  scripts, micro-XRF element maps, raster scenes) and maintenance results
  (database backups, DuckDB exports, integrity reports) are no longer stored
  under `MEDIA_ROOT`. Before this, a web server serving `/media/` handed them
  out without any login, including complete database backups under a
  guessable name. They now live under the new setting
  `PROTECTED_MEDIA_ROOT` (default: `protected_media/` in the project
  directory) and reach a browser only through `/files/`, which checks the
  role and project permission like the admin does; backups are for
  superusers only. Optionally, Apache (`X-Sendfile`) or nginx
  (`X-Accel-Redirect`) can send the files, see `PROTECTED_MEDIA_SERVER`.
  `manage.py deploy` moves existing files over with the new command
  `manage.py move_protected_media`, which never overwrites and stops on any
  conflicting file. `manage.py check --deploy` warns while protected files
  remain under `MEDIA_ROOT`.
- A transect's campaign must now belong to the project of its study area,
  in the admin and the REST API. Before this, the API accepted a campaign of
  any project, whose label the map then showed to users of the transect's
  project. Existing transects are not changed.
- The REST API's rate limits now hold across all web server processes. The
  cache that stores their counters was kept per process, so the login limit
  of 10 attempts per hour applied to each process separately and reset on
  every restart. The default cache is now a database table, created by
  `migrate`; a cache configured in `local_settings.py` takes precedence.
- The map's WMS proxy (`/api/wms-proxy`) no longer follows redirects, which
  could lead it away from the allowed host, and passes on only XML/GML
  answers up to 2 MB, marked `nosniff`. Before this, it relayed any content
  type, so an HTML answer would have run in the CGDB site's origin.

### Fixed

- The permission groups now cover cosmogenic nuclide dating, pollen
  counts, micro-XRF element maps, field photos, accessory parameters and
  raster data, with new domain groups "Cosmogenic Nuclides" and "Raster
  Data". Landforms can be viewed by every role. Before this, only
  superusers could open these records. Existing installations get the new
  permissions on the next `migrate` (#245).
- `pyproject.toml` declared version "1" instead of the release version. It
  now matches the release, and a test keeps `pyproject.toml`,
  `CITATION.cff` and this changelog on the same version (#209).
- Test runs no longer write uploaded files into the source tree.

## [2.0.1] - 2026-11-04 "Arica"

### Added

- `CHANGELOG.md`, `MIGRATING.md` and `CITATION.cff` (#210).

### Changed

- Dependency updates: Django 6.0.7, Django REST Framework 3.18.1,
  djangorestframework-gis 1.3.0, Dagster 1.13.23 (#191, #192).
- Frontend build tool Vite 7 → 8; pre-commit-hooks v5 → v6 (#228).

### Fixed

- README: example systemd unit uses placeholders instead of
  deployment-specific paths and users (#189).
- Tests now match per-project `Campaign.label` uniqueness and the
  placeholder returned by `Researcher.__str__` for researchers without a
  user (#227).

### Security

- Admin table imports now follow project permissions: they require the
  model's `add` permission, and each row is checked against the project.
  Staff users without a permission group lose import and export (#280).
- Bulk tag actions require change permission on each record and write to
  the admin log (#280).
- API tokens can be deleted in the admin; URLs use the user ID instead of
  the token key, and the bulk delete action was removed (#280).
- Dependency updates for known vulnerabilities: Django 6.0.10 (now capped
  below 6.1), Django REST Framework 3.18.3, Pillow 13.0.0, urllib3 2.8.0,
  certifi 2026.10.23, filelock 4.2.8, multidict 7.2.1, graphql-core 3.2.13,
  Vite 8.3.5, source-map-js 1.2.2; development tools pylint 4.1.3 and
  virtualenv 21.15.5 (#277).

## [2.0.0] - 2026-08-31 "Arica"

> **Breaking changes.** Dependency management moved from pip to uv,
> Node.js/npm is required to build the frontend, maintenance jobs need a
> running `dagster-daemon`, Python 3.13+ is required, and the permission
> system was rewritten. Follow [MIGRATING.md](https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/blob/main/MIGRATING.md#upgrading-from-1x-to-200)
> before upgrading an existing deployment.

### Added

- Project-based permission system: `Project.members` grant view, add and
  change access automatically; predefined academic and domain permission
  groups, created on `migrate` or with `manage.py create_permission_groups`;
  audit fields `granted_at` / `granted_by` on object permissions (#69, #85).
- Map dashboard at `/map/`, built with Vite and OpenLayers: location,
  study area and transect editors, landform vector tiles, WMS overlays,
  measuring, search, filters and a satellite basemap (#70, #124, #125,
  #143, #176, #179).
- REST API at `/api/v1/` with session and token authentication,
  throttling, an OpenAPI schema and Swagger UI; landform tiles as
  Mapbox Vector Tiles (PostGIS only) (#145, #183).
- `geodata` app with the `Landform` model (Murphy Landform Regions) and the
  `import_landforms` command (#145).
- `raster_data` app for data sources, raster scenes and datasets, with GDAL
  metadata extraction (#171).
- Database maintenance with Dagster: backup, DuckDB export and integrity
  check jobs, run history in the admin, and
  `manage.py run_maintenance_job` as a manual fallback (#88, #126, #127,
  #174).
- `manage.py deploy` for guided server updates, with `--dry-run` and
  `--yes` (#174, #180, #181).
- `CosmogenicNuclideDating` model and admin (#122).
- `data_quality` flag and `quality_note` on luminescence and radiocarbon
  dating (#184).
- Review status on samples: draft, reviewed, accepted, rejected,
  archived (#100).
- `FieldPhoto` model with project-scoped downloads (#92).
- Location GPS accuracy, positioning method and location type; location
  import (#132, #133, #141).
- Grain size: `gravel` and `source` fields, all measurements of a sample
  shown in the sample admin, `.mps` file parser (#114, #174).
- Import/export for lookup tables, analysis and bibliography models; bulk
  tag actions; Munsell colour help on layers (#96, #98, #101, #103).
- `modified_at` timestamp on all models.
- Test suite (SpatiaLite and PostGIS), GitHub Actions CI, Sphinx
  documentation, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` and
  a pull request template.

### Changed

- Dependencies are managed with uv (`pyproject.toml`, `uv.lock`);
  Python 3.13+ is required (#128, #129, #130).
- Dagster runs as a headless `dagster-daemon` instead of `dagster dev`;
  `DAGSTER_HOME` sets the run storage location (#185, #188).
- django-unfold ≥ 0.99, django-guardian ≥ 3.3.2; new dependencies
  django-vite, drf-spectacular, djangorestframework-gis and pandas.
- With `DEBUG = False`, startup fails unless `SECRET_KEY`,
  `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` and
  `SECURE_HSTS_SECONDS` are set (#74).
- Uniqueness is now scoped: `Sample.identifier`, `Campaign.label` and
  `StudyArea.label` per project, `Layer.identifier` per location,
  `Tag.slug` only when set (#75, #79, #82).
- Samples with grain size, micro-XRF or generic measurements can no longer
  be deleted (`on_delete=RESTRICT`).
- `AccessoryParameter.method` is a foreign key to `Method` instead of free
  text.
- `GenericMeasurement.MeasurementSeries` renamed to `measurement_series`
  (the database column is unchanged).
- Object permissions are only stored for projects, researchers, research
  groups and references, no longer for every model.
- Revised admin interfaces for samples, locations, field data,
  luminescence and laboratory data.

### Removed

- `requirements.txt` (replaced by `pyproject.toml`).
- `DAGSTER_URL` setting and the Dagster sidebar link.
- The example Dagster assets and jobs shipped in 1.1.0.

### Fixed

- `Researcher.__str__` failed for researchers without a user (#71).
- Import/export resources referenced wrong or missing fields (#72, #73,
  #76, #142).
- Settings from `local_settings.py` were ignored when one name was
  missing (#74).
- Member permission changes were not atomic (#77).
- Project deadlines could precede the start date (#81).
- Location choices were not restricted to accessible projects (#87).
- Grain size autocomplete (#112), full-width changelists (#113),
  datetime handling, raster admin errors for non-superusers, Dagster backup
  and daemon failures (#185, #187, #188).

### Security

- Sample analysis views accepted analyses belonging to other samples
  (IDOR) (#121).
- Objects could be moved into projects without the required permission
  (IDOR) (#177).
- Bounding-box filter bypass in the API; field photos served only through
  a permission-checked view; API throttling and permission hardening
  (#183).
- Tag admin leaked data through the `Referer` header; case-insensitive
  upload extension check (#121).
- Frontend dependency vulnerability (nanoid) (#188).

## [1.1.0] - 2026-01-05

### Added

- Optional Dagster orchestration (`orchestration` app) with example assets
  and jobs.

### Changed

- Pinned versions in `requirements.txt`.
- Logging instead of `print` statements.

### Security

- Validation of uploaded grain size files: extension, size and integrity.
- Global upload limit of 100 MB (configurable).
- `SECRET_KEY`, SSL redirect and secure cookies are read from
  `local_settings.py`.

## [1.0.0] - 2025-12-09

Initial release, accompanying Handy et al. (2026),
<https://doi.org/10.5194/gi-15-165-2026>.

### Added

- Django/GeoDjango apps `prototype` (projects, researchers, research
  groups), `field_data` (study areas, sites, campaigns, locations, layers,
  samples), `analysis` (luminescence, radiocarbon, grain size, pollen,
  micro-XRF, generic and raw measurements), `bibliography` and
  `laboratory` (devices, methods, calibrations).
- Admin interface based on django-unfold, object-level permissions with
  django-guardian, import/export with django-import-export.

[Unreleased]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v2.2.0...HEAD
[2.2.0]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v2.0.2...v2.1.0
[2.0.2]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v1.1.0...v2.0.0
[1.1.0]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Cologne-Geomorphological-Software-Lab/CGDB/releases/tag/v1.0.0
