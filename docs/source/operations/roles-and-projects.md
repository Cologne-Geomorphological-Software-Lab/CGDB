# Roles and projects

Access to project data needs two permissions:

- a **role group** for what a user may do with each kind of record: "Viewer", "Researcher" or "Principal Investigator", plus optional domain groups such as "Luminescence" or "Pollen";
- **membership in the project** for whose data.

Assign every staff user a role group. Without one, a user can log in but sees no project data. `manage.py deploy` lists such users before it asks for confirmation.

The role groups are created after every `migrate`. To rebuild them, for example after adding a model, run `python manage.py create_permission_groups --reset`.

Project members are managed on the project's admin page. Only project members with the role "Principal Investigator" and superusers can edit it; other members see it read-only. Saving the project grants each member view, add and change permission on the project's data and removes them from former members; delete permission is granted separately. Code that adds members outside the admin calls `prototype.access.sync_member_permissions(project)` for the same effect.

Literature locations (`data_source="literature"`) belong to no project and are visible to every authenticated user. Their layers, samples and the samples' measurements are not: a sample follows its project, wherever it was taken, and the layers of a literature location are shown only to superusers.

A project field in a form, and the search behind it, offers only projects in which the user may add data. Projects the user can only view appear in the lists but not as a choice. On the sample form, choosing a location fills in its project, the location search shows only locations of the chosen project, and choosing another project empties a location of a different project.

## People and user accounts

A researcher is a person who appears in the data: as project lead, as the person who processed a sample or ran a measurement, or as head of a research group. A user account is something else: the login of someone who works in CGDB. A researcher needs a user account only if that person logs in. External partners, former staff and co-authors from other institutes are entered as researchers without one.

Each researcher has their own name. When a user account is linked and the name fields are left empty, the form takes the names from the account once; later changes to the account do not carry over. Researchers from other institutions get an organisation; an empty organisation means the own institution.

After the upgrade to the version with these fields, researchers that had no user account carry the family name "(unnamed)". `python manage.py list_unnamed_researchers` lists them.

## Project lead, PI role and membership

Three things on a project sound alike and do different jobs:

- The **project lead** (`principal_investigator`) records who leads the project, for metadata and exports. It grants no access. Leads can be people without a user account.
- **Membership** (`members`) decides whose data a user may see and edit.
- The **role "Principal Investigator"** allows a member to edit the project itself, including its member list.

A lead who should work in CGDB therefore needs a user account, membership in the project and a role. When a lead has a user account but is not a member, saving the project shows a warning.

A missing person can be added from the "+" next to the project lead field. That short form asks only for name, position and organisation; academic rank, ORCID and the rest can be filled in later on the researcher's page.

Research groups are groups of the own institution. A project needs none: service projects and projects led from outside leave the field empty.

## Working on the samples of an order

The assignees of an open order work on its samples even if they are not members of the samples' projects. An assignee needs a user account linked to their researcher entry and a role, usually "Researcher"; the role still decides what they may do. On each sample of the order they can:

- see the sample with its project and location by name, its material, depths, storage location and preparation state. Coordinates, the location's page, the project's page and the other samples of the project stay hidden;
- set the preparation state, on the sample's page or with the action on the sample list, and record custody events with the custody actions;
- add subsamples with the link "Add subsample" on the sample's page. A subsample takes project, location, layer and core section from its parent and joins the parent's open orders;
- add measurements of the sample and change the ones they made. Raw measurements take their project from the selected samples, which must all belong to one project; assignees see only raw measurements whose samples are all samples of their open orders.

They cannot delete samples or measurements, and table imports stay with project members. The access ends when every order holding the sample is completed or cancelled; a draft order gives no access yet.

The role "Researcher" without any project grants no access to project data. Literature locations are readable for every role, as before, and only superusers change them.

## Project kinds

A project is of the kind research, service or shared. Service projects are created with incoming [service orders](orders.md#service-orders), and cannot be made public. A shared project holds locations that several projects use, such as weather stations; it replaces the earlier convention of a project named "Shared Resources", which the upgrade marks as shared.

## Shared campaigns

A campaign belongs to one lead project. Other projects that take part in it are listed as participating projects on the campaign's form. Members of a participating project see the campaign and choose it for their locations and transects, in the forms, the API and the location import. Only whoever may change the lead project may change or delete the campaign.

A location or transect uses only a campaign that its project leads or participates in. The form refuses to remove a participating project, or to change the lead project, while locations or transects of that project use the campaign. The location import looks a campaign up by label among those open to the project in the row; without a project column, among those open to any of the user's projects.

Location identifiers are unique per project, also within a shared campaign: two projects can each have a location "P1" in it. Literature locations have no project; their identifiers stay unique per campaign.

The upgrade adds a project as participating project to each campaign of another project that its locations or transects already use.

## Help on the forms

Each field of the sample and measurement forms has a short explanation below it. "Field reference" above a form opens the table of its fields in the [data model reference](../reference/models.md#field-reference); "Documentation" in the sidebar opens this documentation. A measurement added from a sample's tab belongs to that sample: the form shows the sample instead of asking for it. On the form of an existing measurement the sample can still be changed, for a measurement filed under the wrong sample.

Fields are checked when a form is saved and when a table is imported: shares in percent, such as the grain size fractions, K and the sample concentration, lie between 0 and 100; errors, the overdispersion, the water content and the β source error are not negative; the shielding factors of a cosmogenic dating lie between 0 and 1. A grain size row imported with its fractions but without measured data is rejected when the fractions add up to more than 1 % away from 100 %. Limits that need a decision by the lab, such as for ages and doses, are not set yet (#255). The integrity check under Maintenance reports values stored before these limits existed.

Above the form of a saved measurement are its key figures: ages and doses with their errors, the value of a generic measurement, and the pollen spectrum of a counting. A grain size analysis shows its clay, silt, sand and gravel, a chart of the share of each measured bin next to the eight fractions of DIN EN ISO 14688-1, and below them its statistics in one table, a column per statistic and a row each for the standard and the Folk & Ward values. A second curve in another colour shows the cumulative share from the finest bin against the right axis; hovering a bin shows its size, share and cumulative share. Shares are shown to 0.1 % and ages to 0.001 ka, rounded half up; the stored values keep their precision. Fractions in other classification systems, such as Udden-Wentworth, are planned with #110.

## Start page

The admin start page answers what is waiting for the user and where their projects stand. Each count opens the list of the records it counts, so the number on the start page and the length of the list agree.

- The totals of projects, locations, samples and measurements come first. Under each, "+4 vs 6" compares the records new in the last 30 days with the 30 days before; the hover text says so. A small line shows the new records per month over the last twelve months, the current month dashed because it is not over. Samples and measurements include those of the user's open orders.
- "To do" is one list of what waits, in this order:
  - overdue orders;
  - for superusers: the maintenance runs that failed in the last 30 days and the findings of the last integrity check;
  - for the role "Principal Investigator": reviewed samples in the projects they are members of, waiting for acceptance;
  - luminescence and radiocarbon ages whose data quality is "pending review", in the projects the user can see;
  - the user's own samples that are still drafts;
  - samples without analysis;
  - the other open orders, by due date.

  Only counts above zero appear. Overdue orders and maintenance faults are orange; the rest of the list is not, because it is routine work.
- Orders need a researcher linked to the user account. The list shows the open orders whose responsible researcher or assignee that researcher is, with their direction, due date and progress; for outgoing orders the progress also says how many samples are at the external lab. Principal investigators also see the open orders that hold samples of their projects, with the assignees. Student assistants with access through an order find their work here.
- "Projects" shows the active projects the user is a member of, at most five, those with the most samples not yet accepted first. For each it shows one bar in which every sample counts once, at the furthest stage it reached: accepted, reviewed, measured (a draft with an analysis) or open. A sample can be accepted without an analysis, for example literature or legacy data, so the stages are not steps that every sample passes. Rejected and archived samples are left out. Superusers see only the projects they are a member of here; the link "All N active" opens the full list.
- "Measurements by type" lists the analysis types with measurements, most first, each with its share of all measurements; a row opens the list of that type.
- "Locations by type" shows the share of each location type, only if there is more than one; beyond four types the rarest are summed as "Other".
- "New samples per month" shows one bar per month, from the first of the last twelve months with samples to the current one, which is paler because it is not over. Each bar is split by the stage its samples reached, as in the project bars; rejected and archived samples are left out. The chart is left out while fewer than three months have samples.

On a phone the blocks stand in one column: totals, to do, projects, measurements, locations, samples per month.

A viewer sees counts and totals only for the projects they are a member of; the draft and acceptance counts stay empty for them.
