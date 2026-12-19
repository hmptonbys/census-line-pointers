# Record numbers as line pointers

Tools for the method described in Michael Corva, *Record numbers as line pointers in Ancestry and FamilySearch census indexes* (working paper, version 1, December 2026). DOI: DOI: [10.5281/zenodo.25430856](https://doi.org/10.5281/zenodo.25430856)

**The rule.** In page-based Ancestry indexes, record numbers run down the page, one per line of ink:

    line offset = (record number difference) / stride

The rule holds only within one sheet and one number series. FamilySearch historical-record identifiers (`1:1:` ARKs) decode in base 30 to consecutive numbers within one record or household.

## Tools

| File | What it does |
| --- | --- |
| `rid_audit.py` | Reads a GEDCOM export of **your own** tree, offline, and flags record numbers carried by two people, one person cited on two census sheets in different places, households split across number series, and gaps. It also reports how tightly each collection's numbers cluster on a sheet. |
| `fs_decode.py` | Decodes a FamilySearch record identifier and lists its neighbours. |

    python3 rid_audit.py MyTree.ged out/
    python3 fs_decode.py 6XTT-1NCD --around 2

Both use only the Python 3 standard library. Neither touches the network.

## Use it by hand

A calculated record number or neighbouring identifier is a candidate, not a finding. Open it yourself, through your own account, one record at a time, and check it against the page image.

Do not write scripts that step through record numbers on Ancestry or FamilySearch. Their terms of use forbid automated and bulk access.

## Privacy

The audit's output files contain names from your tree, including living people. Keep them private.

## Where the rule fails

- The 1910 census, where heads of household often carry a separate number series
- Censuses before 1900
- Sheets whose stride is 2 or more
- Indexes built from databases, such as Geneanet, naturalization indexes and obituary indexes

See the paper for details. Reports of hits and misses are welcome as issues.

## Licence

Code: AGPL-3.0. Paper: CC BY-NC 4.0.
