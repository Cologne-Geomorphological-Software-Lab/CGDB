# Path of a sample

Most work in CGDB follows a sample from the field to its published result. The people in the diagram can be the same person in a small project.

```{figure} ../_static/diagrams/sample-path.svg
:alt: The field team records a sample. The laboratory stores, prepares and measures it. The project team reviews the data, accepts the sample and uses the data.
:width: 696px
```

1. **Record the sample:** enter the location, its layers and the sample. A new sample has the status "draft".
2. **Store it:** "Move to…" on the sample list records where the sample is kept.
3. **Prepare it:** set the preparation state to "in preparation" and then "prepared". It is set by hand.
4. **Measure it:** add the measurements and attach their raw data. The filter "Raw data missing" on the sample list finds samples whose measurements have none.
5. **Review the data:** set the status to "reviewed", or to "rejected" if the data cannot be used.
6. **Accept the sample:** set the status to "accepted". Principal investigators find the reviewed samples of their projects on the start page.
7. **Use the data:** on the map, through the [REST API](../reference/rest-api.md) or as a DuckDB export, which superusers create.

CGDB does not enforce this order. Review status, preparation state and custody status are independent of each other; see [Sample states](../operations/roles-and-projects.md#sample-states).

Samples that leave the institution or come from a client are handled with orders:

- [Outgoing orders](../operations/roles-and-projects.md#outgoing-orders) send samples to an external lab.
- [Service orders](../operations/roles-and-projects.md#service-orders) cover samples an external client sends to be measured.
