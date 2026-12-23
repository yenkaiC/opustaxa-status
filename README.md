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
_Waiting for the first check. Run it from the Actions tab: Check databases → Run workflow._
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
