# Writing

The interface is English, translated through Django.

- Short and factual, sentence case: “Add sample”, “Log in”, “12 samples without raw data”.
- Buttons start with a verb and name the object.
- Units stand in the label (“Depth (cm)”), not in every cell.
- Numbers: thousands separated (“1,284”); ranges with an en dash (“1–100”); dates in ISO form (`2026-12-26`) in `data`.
- Coordinates as degrees and minutes with hemisphere (“18°29′ S”).
- Versions as `v2.2.0 “Arica”`, shown only to superusers; the chip on the login page reads “CGDB 2”.
- Empty values are “—”, never blank and never “N/A”.
- Errors say what happened and what to do next. No exclamation marks, no “please” before every sentence, no blame.
- The same thing has the same name everywhere: “sample”, “location”, “measurement”, “project”, as in the data model.
- No hint texts or links for functions CGDB does not have.
