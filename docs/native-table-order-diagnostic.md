# Lightweight Table sorting and historic order

ValueTable uses a single stable sort on all platforms. Its text key orders
the 33 Russian letters alphabetically (`Е`, `Ё`, `Ж`), ignores case for
Russian and Latin letters and treats trailing ASCII spaces as ties on
nonblank keys. Canonically accented Latin characters sort with their base
letters, with accents used to break ties between different spellings. BMP
private-use characters follow assigned supplementary characters. This is
not a complete locale collation; emoji rank may differ from 1C.

Rows equal on all requested columns retain input order in either direction.
An explicit secondary column still breaks ties. Single-column sorting
passes its key to Python's `sorted` and replaces rows only after success.
The key does not change row values, BSL string equality or relational
operators.

Blocking `test_native_target_sort` checks all 96 Python orders, record/cell/owner
and metadata preservation, numeric ordering and callback rejection. The readonly
`cells` snapshot contract is checked separately, not excused as collation.

`python -m tests.compatibility_native_table_sort` validates the unchanged fixture
and all 96 actual cases, then reports exact historic ordering differences. The
dedicated **Совместимость с 1С: известные расхождения** job in **Test and build**
publishes the first 10 examples in the run Summary and all differences in a
`compatibility-differences-*` artifact. The Summary shows only text keys for both implementations.
The full artifact adds row IDs to distinguish equal keys. The job is
informational and is not a dependency of the required verdict or release. Missing coverage, fixture/data corruption and execution
errors fail the diagnostic step and are labeled incomplete in the Summary,
not mistaken for zero differences. The job currently lists this exact-order
difference at low priority; it does not suppress other failing tests.

For the strict oracle use
`python -m unittest tests.compatibility_native_table_sort -v`.
It still reports exact historical mismatches; reference bytes are unchanged.

The authenticated Collections replay applies the stable policy only to its
four named ValueTable sort observations. It requires every original row
ID exactly once, success and preserved row identity, and checks the stated
position of the first input row against the output. Distinct observed keys
must have the measured rank on both sides; yadinassi must additionally
preserve the original order of ties. The two emoji IDs in the boundary
probe may move, but the other three IDs must retain their measured order.
All other observations still use their existing comparison rules.

## New Latin diacritics capture (not an oracle yet)

The separate `integrational_tests/manual_probes/value_table_latin_sort.bsl`
probe uses 26 keys, including
`A/a/Á/á`, accent, umlaut, tilde and caron variants, `ł`, `ß/ss`, a bare space
and hyphen, trailing whitespace and precomposed/decomposed `á` and `ä`.
It builds a fresh ValueTable for each order. In addition to ascending and
descending, two ascending passes use opposite explicit ID tie-breakers to
distinguish equal primary sort keys from merely unstable row order.

Run from the repository root in PowerShell. Stage the existing launcher and
this one probe in a temporary directory so no previous output is overwritten:

```powershell
$probe = Join-Path ([IO.Path]::GetTempPath()) ("yadinassi-latin-sort-" + [guid]::NewGuid())
New-Item -ItemType Directory "$probe\tests" -Force | Out-Null
Copy-Item integrational_tests\test_launcher.py $probe
Copy-Item integrational_tests\launcher_1c $probe -Recurse
Copy-Item integrational_tests\manual_probes\value_table_latin_sort.bsl "$probe\tests"
python "$probe\test_launcher.py" --bd "C:\Bases\TestBase" --path-1c "C:\Program Files\1cv8\8.3.27.2342\bin"
```

Keep `$probe\output\value_table_latin_sort.out` along with platform version, OS,
infobase/session locale and compatibility mode. Each record lists original row IDs and
the actual UTF-16 code units in decimal (`7:97+769` is the decomposed form of
`á`, `3:32` is a space). A usable capture ends with `|complete`, contains the
input and four sorted records, each with `|same-rows`, and has no `.err`.
Local yadinassi execution checks the capture shape and row preservation only.
Do not treat its order as native evidence or replace the historical Windows
fixture. The hosted six-scenario native run is unchanged.
