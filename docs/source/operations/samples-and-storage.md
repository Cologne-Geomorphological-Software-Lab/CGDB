# Samples and storage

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

## Sample states

A sample has three separate states, each shown as a column with a filter in the sample list:

- The review status (draft, reviewed, accepted, rejected, archived) says whether its data have been checked.
- The preparation state (unprocessed, in preparation, prepared) says what has been done to the material. It is set by hand, on the sample's page or for several samples with the action "Set preparation state…". Moving or shipping a sample does not change it: a prepared sample that comes back from another lab is still prepared.
- The custody status says where the sample is (see Custody history).

The "Analyses" column lists the analysis types a sample has, such as GS for grain size or OSL for luminescence. A label is orange when at least one of its measurements has no raw data attached; the filter "Raw data missing" lists those samples.

A label in the column opens the sample's tab of that type. On the sample's page, each analysis tab shows the sample's number of measurements of its type; the number is orange with a warning sign while some of them have no raw data, and the tab's title is subdued while there are none. When the sample has one measurement of the type, its tab opens it directly; otherwise the tab lists the sample's measurements of that type with their key figures, and adds new ones. The list of all measurements of a type, opened from "Measurements by type" on the start page, shows each row's sample and filters by project.
