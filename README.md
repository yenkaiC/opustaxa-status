# OpusTaxa database status

![databases](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/yenkaiC/opustaxa-status/main/badges/overall.json)
![tool versions](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/yenkaiC/opustaxa-status/main/versions/badge.json)

This page shows whether the reference databases and services that
[OpusTaxa](https://github.com/yenkaiC/OpusTaxa) downloads from are still up.
A GitHub Actions job checks each one every morning. It asks for the first byte
of every file only, so nothing large is downloaded.

When a database is unreachable two days in a row it turns 🔴 and an issue is
opened in this repo. The issue closes itself when the database comes back.

The tool versions table comes from OpusTaxa's own weekly version check, which
opens its update issues in the OpusTaxa repo.

<!-- STATUS:START -->
_Last checked 2026-12-23 00:42 UTC · runs daily · [run history](../../actions/workflows/check-databases.yml)_

**14 of 16 online**

| | Database | Used for | Size | Details |
|---|---|---|---|---|
| 🟢 | NoHuman HPRC.r2 | Host removal | 4.4 GB |  |
| 🟢 | MetaPhlAn mpa_vJan25_CHOCOPhlAnSGB_202503 | Taxonomic profiling | 37.4 GB | ℹ️ newer release upstream: mpa_vJan26_CHOCOPhlAnSGB_202611 |
| 🟢 | Kraken2 PlusPF-16 (2025-10-15) | Taxonomic profiling | 11.2 GB | ℹ️ newer release upstream: k2_pluspf_16_GB_20261022.tar.gz |
| 🟢 | SingleM metapackage | Taxonomic profiling | 36.9 GB |  |
| 🟠 | Sylph GTDB-R232 + taxonomy | Taxonomic profiling | 5.2 MB | faust.compbio.cs.cmu.edu/sylph-stuff/gtdb-r232-c200-dbv1.syldb: timed out after 30s |
| 🟠 | Sylph UHGV (viral) + taxonomy | Taxonomic profiling | 4.0 MB | faust.compbio.cs.cmu.edu/sylph-stuff/uhgv_c100_dbv1.syldb: timed out after 30s |
| 🟢 | Sylph strain (GTDB 99%) | Taxonomic profiling | 26.6 GB |  |
| 🟢 | HUMAnN ChocoPhlAn | Functional profiling | — |  |
| 🟢 | HUMAnN UniRef90 | Functional profiling | — |  |
| 🟢 | HUMAnN utility mapping | Functional profiling | — |  |
| 🟢 | CARD + WildCARD (latest) | Resistome (RGI) | 1.7 GB |  |
| 🟢 | antiSMASH 8.0.4 databases | Biosynthetic gene clusters | 1.1 GB |  |
| 🟢 | geNomad database | Virus and plasmid detection | — |  |
| 🟢 | ENA file report API | SRA download (validation) | 186 B |  |
| 🟢 | NCBI SRA (E-utilities) | SRA download | — |  |
| 🟢 | NCBI Datasets API | Custom host depletion | — |  |

🟢 online · 🟠 unreachable today, a mirror down, or the file changed upstream · 🔴 offline two days running, or the md5 no longer matches
<!-- STATUS:END -->

## Adding or changing a database

Edit [`databases.yaml`](databases.yaml). Values in `{braces}` are read from
OpusTaxa's `config/config.yaml` on every run, so changing a pinned database
there needs no change here. Anything OpusTaxa downloads that is not in
`databases.yaml` is listed under "URLs in OpusTaxa that are not monitored"
above.

## Badges for other pages

Each database has its own badge. Swap `kraken2` for any id in `databases.yaml`:

```markdown
![Kraken2](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/yenkaiC/opustaxa-status/main/badges/kraken2.json)
```
