# Data model

The diagrams on this page show how the main models relate. Below each one follow the models of the app, generated from their docstrings. Field definitions are in each app's `models.py`.

## Overview

A project has locations, samples are taken at locations, and results belong to samples. Everything else is attached to this chain.

```{figure} ../_static/diagrams/data-model-overview.svg
:alt: Project, Location, Sample and Results form the main chain. A location can refer to a campaign and has layers. A sample can refer to its location and a layer. Raw measurements belong to samples, and results can refer to a raw measurement. Custody events record where a sample is.
:width: 696px
```

The boxes show selected fields only. "Results" stands for the seven models under [Analyses](#analyses-analysis). A location taken from the literature has a reference instead of a project. A sample can also refer to its project directly.

## Projects and people (`prototype`)

```{figure} ../_static/diagrams/data-model-people.svg
:alt: A researcher can have an organisation and a user account. Researchers lead projects, users are members of projects. Research groups and references are linked to projects. A research group can have a researcher as its head.
:width: 696px
```

The line between researcher and project is the project lead, which grants no access. Access runs through the members of a project, who are users; see [Roles and projects](../operations/roles-and-projects.md). `User` is Django's own model, `Reference` belongs to `bibliography`.

```{eval-rst}
.. automodule:: prototype.models
```

## Field data (`field_data`)

```{figure} ../_static/diagrams/data-model-field.svg
:alt: A project has study areas and campaigns. A study area has sites and transects. A location can refer to a project, a site, a transect and a campaign.
:width: 696px
```

Site, transect and campaign are optional on a location. A campaign has a lead project and can have participating projects; locations and transects use only a campaign open to their project (see [Shared campaigns](../operations/roles-and-projects.md#shared-campaigns)).

```{figure} ../_static/diagrams/data-model-sample.svg
:alt: A location has layers and core sections. A sample can refer to its location, a layer, a core section, a sample type and a parent sample.
:width: 696px
```

A subsample is a `Sample` whose `parent` is the sample it was taken from. A sample needs a project or a location. Core sections exist only for boreholes.

```{eval-rst}
.. automodule:: field_data.models
```

## Analyses (`analysis`)

```{figure} ../_static/diagrams/data-model-measurement.svg
:alt: A raw measurement belongs to one device and to one or more samples. Its processings can refer to an algorithm. Each result belongs to one sample and can refer to a raw measurement.
:width: 696px
```

One raw data file can hold several samples, for example a run with many samples. `MicroXRFMeasurement` is the exception among the results: it has no link to a raw measurement. Its element maps are in `MicroXRFElementMap`, the counts per taxon of a `Counting` in `PollenCount`. `Device` belongs to `laboratory`.

```{eval-rst}
.. automodule:: analysis.models
```

## Field reference

What each field of a sample and of the seven measurement types means, as the forms show it. The tables are generated from the models: the label with its unit, the help text and, for fields with a fixed list, the choices. The "Field reference" link on a form leads to its table.

### Sample

```{model-fields} field_data.Sample
```

### Grain size

```{model-fields} analysis.GrainSize
```

### Luminescence dating

```{model-fields} analysis.LuminescenceDating
```

### Radiocarbon dating

```{model-fields} analysis.RadiocarbonDating
```

### Cosmogenic nuclide dating

```{model-fields} analysis.CosmogenicNuclideDating
```

### Micro-XRF

```{model-fields} analysis.MicroXRFMeasurement
```

### Pollen counting

```{model-fields} analysis.Counting
```

### Generic measurement

```{model-fields} analysis.GenericMeasurement
```

## Laboratory (`laboratory`)

```{eval-rst}
.. automodule:: laboratory.models
```

## Logistics (`logistics`)

```{figure} ../_static/diagrams/data-model-logistics.svg
:alt: Custody events refer to a sample, a storage location, an organisation and an order item. Order items link samples to orders. An order can refer to an organisation. Storage locations can be inside another one.
:width: 696px
```

Each custody event concerns one sample, core section or container. The current storage and custody status of a sample follow from the event with the latest date.

```{eval-rst}
.. automodule:: logistics.models
```

## Bibliography (`bibliography`)

```{eval-rst}
.. automodule:: bibliography.models
```

## Landforms (`geodata`)

```{eval-rst}
.. automodule:: geodata.models
```

## Raster data (`raster_data`)

```{eval-rst}
.. automodule:: raster_data.models
```

## Maintenance (`orchestration`)

```{eval-rst}
.. automodule:: orchestration.models
```
