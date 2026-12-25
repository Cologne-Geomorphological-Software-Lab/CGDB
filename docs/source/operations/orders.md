# Orders

Orders (admin: Laboratory › Orders) record how samples change hands. An internal handover gives samples to someone in the institution, such as a student assistant, for preparation or measurement. An outgoing order sends samples to an external lab, which must be named as the organisation. An incoming service order covers samples an external client sends to be measured; it belongs to a service project.

Every order has a reference such as "2026-031", a responsible researcher, the researchers who do the work, a status and optionally a due date and a billing reference from the finance system. CGDB stores no prices. The status is draft, open, completed or cancelled for every direction. Shipping and receiving are recorded as custody events, which can name the order they belong to.

The samples of an order are listed on its page with the external lab's or client's number. Each row also shows the sample's project, preparation state, custody status and storage location, and the labels of its analyses, which open the sample's tabs; "Add…" lists the measurement types the user may add to the sample and opens the form. Samples of projects the user cannot see show only their identifier. To fill an order from a filtered sample list, select the samples and use the action "Add to order…". A sample can be in only one open outgoing order at a time.

Internal and outgoing orders can be changed by anyone who may change the projects of all their samples. Incoming service orders can be changed by the principal investigators of the service project. An order is visible to everyone who can see a project of its samples, and to its responsible researcher, its assignees and its creator.

The assignees of an open order may work on its samples without being members of their projects; what they may do, and when that ends, is described under [Working on the samples of an order](roles-and-projects.md#working-on-the-samples-of-an-order). External clients and labs get no access through an order: only its assignees do, through the user account linked to their researcher entry. A client therefore needs no account and receives the results as an export.

## Internal handovers

An internal handover gives samples to a student assistant or a colleague who is not a member of the samples' projects:

1. Create the order with the direction "Internal handover", the responsible researcher and the assignees. Each assignee needs a user account linked to their researcher entry and a role, usually "Researcher". The order starts as a draft, which gives no access yet.
2. Filter the sample list, select the samples and add them with the action "Add to order…".
3. Set the order to open. The assignees now see the samples of the order, set their preparation state, record custody events, add subsamples and enter measurements.
4. When the work is done, set each sample of the order to done, failed or not measurable, save, then complete the order with "Complete" at the top of its page. The assignees' access to the samples ends with it.

## Service orders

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

## Outgoing orders

The diagram shows one order from start to end. Material and results can also come back separately.

```{figure} ../_static/diagrams/outgoing-order.svg
:alt: Your institution creates the order and ships the samples. The external lab numbers and measures them and sends back material and results. Your institution sets the lab numbers, records the returned material, imports the results and completes the order.
:width: 696px
```

An outgoing order sends samples to an external lab for a measurement CGDB cannot do in house, for example a radiocarbon date. Three actions on the order list follow the samples there and back:

- "Ship samples" records a "shipped" custody event naming the lab for each sample of an open order. The samples then show as being at an external organisation. Samples already there, returned, consumed, disposed or split are skipped and listed.
- "Set lab numbers…" stores the numbers the lab gave the samples. Paste one sample per line, its identifier and the lab's number separated by a tab, a semicolon or a comma; two columns copied from a spreadsheet work as they are. Identifiers that are not in the order, or that two samples of the order share, are listed and left alone.
- "Record returned material…" lists the samples of the order that are at the lab, all selected. Untick those still missing, choose the storage location and record. Each selected sample gets a "received" event and is in storage again.

When the results arrive, import them on the radiocarbon list with "Import" and choose the order under "Match lab numbers of order". Each row's `lab_id` is then looked up among the lab numbers of the order and the row goes to that sample; a `sample` column is ignored. A number that is not in the order stops the import with an error on its row. Rows without a `lab` take the order's organisation, and new dates start as "pending". The confirmed import marks each matched item done. Without an order, the import works as before.

The lab of a radiocarbon date is an organisation. The form offers the organisations of kind "Laboratory" and the lab already set; a new lab is added under Users & groups › Organisations. In the table import and export, the column `lab` holds the organisation's name, and an empty cell means the lab is unknown. The API returns the name too. The upgrade turned the old labs "Poznań" and "Beta Analytics" into organisations of these names, using an organisation that already had the name, and left the lab empty where it was "Other". Rename them to the labs' full names as needed.

A cosmogenic nuclide dating has a lab in the same way: the form offers the organisations of kind "Laboratory" and the lab already set, the list filters by lab, and the export and the API give the lab's name. Its results are not matched to an order; set the order's items done by hand.

The column "Open items" on the order list counts the samples not yet done, failed or not measurable. An order can be completed only when that count is zero. On the order's page, set the items first and save, then use "Complete" at the top of the page; failed or unmeasurable samples are set as such, not left open. "Cancel" cancels a draft or an open order. Both buttons ask for confirmation, appear only for those who may change the order, and record no custody event. On the order list, the actions "Complete orders" and "Cancel orders" do the same for several orders at once and name each order they leave unchanged. The status field on the form still allows every change, for example to reopen an order.
