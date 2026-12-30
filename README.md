# OpusTaxa database status

![databases](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/yenkaiC/opustaxa-status/main/badges/overall.json)

This page shows whether the reference databases and services that
[OpusTaxa](https://github.com/yenkaiC/OpusTaxa) downloads from are still up.
A GitHub Actions job checks each one every morning. It asks for the first byte
of every file only, so nothing large is downloaded.

When a database is unreachable two days in a row it turns 🔴 and an issue is
opened in this repo. The issue closes itself when the database comes back.


<!-- STATUS:START -->
_Last checked 2026-12-30 01:52 UTC · runs daily · [run history](../../actions/workflows/check-databases.yml)_

**15 of 16 online**

| | Database | Used for | Installed | Details |
|---|---|---|---|---|
| 🟢 | NoHuman HPRC.r2 | Host removal | 5.9 GB |  |
| 🟢 | MetaPhlAn mpa_vJan25_CHOCOPhlAnSGB_202503 | Taxonomic profiling | 34 GB | ℹ️ newer release upstream: mpa_vJan26_CHOCOPhlAnSGB_202611 |
| 🟢 | Kraken2 PlusPF-16 (2025-10-15) | Taxonomic profiling | 16 GB | ℹ️ newer release upstream: k2_pluspf_16_GB_20261022.tar.gz |
| 🟢 | SingleM metapackage | Taxonomic profiling | 9.7 GB | ℹ️ newer release on Zenodo: record 24069031 7.5.1 |
| 🟢 | Sylph GTDB-R232 + taxonomy | Taxonomic profiling | 25 GB |  |
| 🟢 | Sylph UHGV (viral) + taxonomy | Taxonomic profiling | 0.4 GB |  |
| 🟢 | Sylph strain (GTDB 99%) | Taxonomic profiling | 27 GB |  |
| 🟢 | HUMAnN ChocoPhlAn | Functional profiling | 16 GB |  |
| 🟢 | HUMAnN UniRef90 | Functional profiling | 34 GB |  |
| 🟢 | HUMAnN utility mapping | Functional profiling | 2.6 GB |  |
| 🟢 | CARD + WildCARD (latest) | Resistome (RGI) | 16 GB |  |
| 🟠 | antiSMASH 8.0.4 databases | Biosynthetic gene clusters | 9.2 GB | ftp.ebi.ac.uk/pub/databases/Pfam/releases/Pfam35.0/Pfam-A.hmm.gz: could not connect |
| 🟢 | geNomad database | Virus and plasmid detection | 1.4 GB |  |
| 🟢 | ENA file report API | SRA download (validation) | — |  |
| 🟢 | NCBI SRA (E-utilities) | SRA download | — |  |
| 🟢 | NCBI Datasets API | Custom host depletion (Deacon) | — |  |

Installed is the size on disk after OpusTaxa has unpacked and indexed the download.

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
