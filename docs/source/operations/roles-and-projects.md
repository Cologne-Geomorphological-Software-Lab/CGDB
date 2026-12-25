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

## Storage locations

Storage locations (admin: Laboratory › Storage locations) record where samples and cores are kept: buildings, rooms, cabinets, shelves and freezers, and the boxes, core trays and bags inside them. They belong to the institution, not to a project. Every user with a role sees them; users in the domain group "Laboratory" add and change them. After upgrading to the version that introduces them, run `python manage.py create_permission_groups` once, so that the role groups receive the new permissions.

Each location has a short code for labels, made of upper-case letters and digits without 0, O, 1, I and L. A place cannot be inside a box, tray or bag; a box can be inside another container. A location that contains others cannot be deleted. Locations that are no longer in use are set inactive instead.

## Drilling methods and core sections

Drilling methods (admin: Field data › Drilling methods) are a list that superusers maintain; no entries ship with CGDB. Every role sees them and can choose them on a borehole. A method that cannot drill with a closed liner does not allow "Liner" on the borehole.

Core sections are the kept parts of a borehole's core. They belong to the borehole's project: members see and edit them like the borehole's layers, and the "Field Data" domain group includes them. A sample taken in the field keeps pointing to its location only; a sample taken later from kept core material also points to its section.

## Custody history

Samples, core sections and containers (boxes, core trays, bags) have a custody history: a list of events such as stored, moved, shipped to or received from an organisation, consumed or disposed. Each event records when it happened, which can lie in the past, and who did it; CGDB also records who entered it. The page of a sample lists its events, newest first, in the tab "Custody" together with its current storage and custody status; the page of a core section or container lists them in the tab "Custody history". The list of all events is under Laboratory › Custody events.

Where a sample or core section is now, and its custody status, follow from the event with the latest date, not from the one entered last. A backdated event therefore does not overwrite a newer one. Events cannot be changed or deleted. To correct a mistake, record a new event. Once an object has been consumed, disposed or split, a further event needs a reason in its note.

Events are recorded with the actions "Move to…", "Mark consumed" and "Mark disposed" on the sample and core section lists, and with "Move to…" on the storage location list for containers. Whoever may change a sample or core section may record events for it; for containers, the "Laboratory" group does. Moving a box moves its contents: they keep the box as their location. A new subsample starts where its parent is, and "Split into halves" puts both halves where the whole section was.

The page of a storage location lists the samples and core sections stored directly there. Those of projects the user cannot see are only counted.

## Orders

Orders (admin: Laboratory › Orders) record how samples change hands. An internal handover gives samples to someone in the institution, such as a student assistant, for preparation or measurement. An outgoing order sends samples to an external lab, which must be named as the organisation. An incoming service order covers samples an external client sends to be measured; it belongs to a service project.

Every order has a reference such as "2026-031", a responsible researcher, the researchers who do the work, a status and optionally a due date and a billing reference from the finance system. CGDB stores no prices. The status is draft, open, completed or cancelled for every direction. Shipping and receiving are recorded as custody events, which can name the order they belong to.

The samples of an order are listed on its page with the external lab's or client's number. To fill an order from a filtered sample list, select the samples and use the action "Add to order…". A sample can be in only one open outgoing order at a time.

Internal and outgoing orders can be changed by anyone who may change the projects of all their samples. Incoming service orders can be changed by the principal investigators of the service project. An order is visible to everyone who can see a project of its samples, and to its responsible researcher, its assignees and its creator.

### Working on the samples of an order

The assignees of an open order work on its samples even if they are not members of the samples' projects. An assignee needs a user account linked to their researcher entry and a role, usually "Researcher"; the role still decides what they may do. On each sample of the order they can:

- see the sample with its project and location by name, its material, depths, storage location and preparation state. Coordinates, the location's page, the project's page and the other samples of the project stay hidden;
- set the preparation state, on the sample's page or with the action on the sample list, and record custody events with the custody actions;
- add subsamples with the link "Add subsample" on the sample's page. A subsample takes project, location, layer and core section from its parent and joins the parent's open orders;
- add measurements of the sample and change the ones they made. Raw measurements take their project from the selected samples, which must all belong to one project; assignees see only raw measurements whose samples are all samples of their open orders.

They cannot delete samples or measurements, and table imports stay with project members. The access ends when every order holding the sample is completed or cancelled; a draft order gives no access yet.

The role "Researcher" without any project grants no access to project data. Literature locations are readable for every role, as before, and only superusers change them.

### Service orders

```{figure} ../_static/diagrams/service-order.svg
:alt: The lab creates the order and receives the samples the client sends. The assignees prepare and measure them. The lab exports the results for the client, returns the samples and completes the order.
:width: 696px
```

Labs measure samples for clients at other institutions. Such an incoming service order names the lab that does the work, a research group with a head, and the client. The client is a researcher with the position "External" and an organisation, and needs no user account; the order takes the client's organisation unless another one is given. Set the head on each lab's research group before its first service order.

When the order is saved without a project, CGDB creates a service project for it: one per order, never public, led by the head of the lab, with the head and the responsible person as members if they have a login. Student assistants work on its samples as assignees of the order. Because each order has its own project, a client can send "S1" again in a later order without a clash, and the identifiers stay as the client wrote them.

Three actions on the order list handle the rest:

- "Receive samples…" creates the samples from the client's identifiers, pasted one per line or uploaded as a text or CSV file whose first column is read. Each sample joins the order with the identifier as external number and gets a "received" custody event naming the client's organisation and the storage location you choose. Identifiers already in the project are skipped and listed.
- "Return samples to client" records "returned to owner" for every sample of the order that was not returned, consumed, disposed or split before.
- "Export for client…" downloads the samples and all their measurements, one table each, as a ZIP of CSV files or as an Excel workbook.

The order list filters by client and by lab, so repeat orders of a client are easy to find.

### Outgoing orders

The diagram shows one order from start to end. Material and results can also come back separately.

```{figure} ../_static/diagrams/outgoing-order.svg
:alt: Your institution creates the order and ships the samples. The external lab numbers and measures them and sends back material and results. Your institution sets the lab numbers, records the returned material, imports the results and completes the order.
:width: 696px
```

An outgoing order sends samples to an external lab for a measurement CGDB cannot do in house, for example a radiocarbon date. Three actions on the order list follow the samples there and back:

- "Ship samples" records a "shipped" custody event naming the lab for each sample of an open order. The samples then show as being at an external organisation. Samples already there, returned, consumed, disposed or split are skipped and listed.
- "Set lab numbers…" stores the numbers the lab gave the samples. Paste one sample per line, its identifier and the lab's number separated by a tab, a semicolon or a comma; two columns copied from a spreadsheet work as they are. Identifiers that are not in the order, or that two samples of the order share, are listed and left alone.
- "Record returned material…" lists the samples of the order that are at the lab, all selected. Untick those still missing, choose the storage location and record. Each selected sample gets a "received" event and is in storage again.

When the results arrive, import them on the radiocarbon list with "Import" and choose the order under "Match lab numbers of order". Each row's `lab_id` is then looked up among the lab numbers of the order and the row goes to that sample; a `sample` column is ignored. A number that is not in the order stops the import with an error on its row. Rows without a `lab` take the order's lab if it is one of the labs on offer, otherwise "Other", and new dates start as "pending". The confirmed import marks each matched item done. Without an order, the import works as before.

The column "Open items" on the order list counts the samples not yet done, failed or not measurable. An order can be completed only when that count is zero. On the order's page, set the items first and save, then set the order to completed and save again; failed or unmeasurable samples are set as such, not left open. Cancelling an order is always possible.

## Project kinds

A project is of the kind research, service or shared. Service projects are created with incoming service orders, as above, and cannot be made public. A shared project holds locations that several projects use, such as weather stations; it replaces the earlier convention of a project named "Shared Resources", which the upgrade marks as shared.

## Sample states

A sample has three separate states, each shown as a column with a filter in the sample list:

- The review status (draft, reviewed, accepted, rejected, archived) says whether its data have been checked.
- The preparation state (unprocessed, in preparation, prepared) says what has been done to the material. It is set by hand, on the sample's page or for several samples with the action "Set preparation state…". Moving or shipping a sample does not change it: a prepared sample that comes back from another lab is still prepared.
- The custody status says where the sample is (see Custody history).

The "Analyses" column lists the analysis types a sample has, such as GS for grain size or OSL for luminescence. A label is orange when at least one of its measurements has no raw data attached; the filter "Raw data missing" lists those samples.

A label in the column opens the sample's tab of that type. On the sample's page, each analysis tab shows the sample's number of measurements of its type; the number is orange with a warning sign while some of them have no raw data, and the tab's title is subdued while there are none. When the sample has one measurement of the type, its tab opens it directly; otherwise the tab lists the sample's measurements of that type with their key figures, and adds new ones. The list of all measurements of a type, opened from "Measurements by type" on the start page, shows each row's sample and filters by project.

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
