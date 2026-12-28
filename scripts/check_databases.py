#!/usr/bin/env python3
"""Check that every database OpusTaxa downloads is still reachable.

Run daily by .github/workflows/check-databases.yml. For each database in
databases.yaml it requests the first byte of every file (nothing large is
downloaded), then writes:

  badges/<id>.json     a shields.io endpoint badge (green / amber / red)
  badges/overall.json  "databases: 15/16 online"
  state/status.json    memory between runs (failed days, file sizes, issues)
  README.md            the status table, between the STATUS markers

and opens a GitHub issue when a database turns red, closing it again when the
database is back.

Usage:
  python scripts/check_databases.py --opustaxa opustaxa [--dry-run] [--no-issues]
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "opustaxa-status/1.0 (+https://github.com/yenkaiC/OpusTaxa)"
GREEN, AMBER, RED = "green", "amber", "red"
BADGE_COLOUR = {GREEN: "brightgreen", AMBER: "orange", RED: "red"}
EMOJI = {GREEN: "🟢", AMBER: "🟠", RED: "🔴"}
ISSUE_LABEL = "database-offline"
SIZE_CHANGE_DAYS = 7  # how long a changed file size stays amber


# --------------------------------------------------------------------------
# Reading OpusTaxa's pins
# --------------------------------------------------------------------------

def load_opustaxa_values(opustaxa_dir, config_path):
    """Values for {key} and {env:tool} placeholders."""
    values = {}
    cfg = Path(opustaxa_dir) / config_path
    if cfg.exists():
        data = yaml.safe_load(cfg.read_text()) or {}
        values.update({k: v for k, v in data.items() if not isinstance(v, (dict, list))})
    env_dir = Path(opustaxa_dir) / "Workflow" / "envs"
    for env in env_dir.glob("*.yaml"):
        deps = (yaml.safe_load(env.read_text()) or {}).get("dependencies", [])
        for dep in deps:
            if isinstance(dep, str):
                m = re.match(r"^([A-Za-z0-9_.\-]+)\s*==?\s*([^\s=<>]+)$", dep.strip())
                if m:
                    values.setdefault("env:" + m.group(1), m.group(2))
    return values


def fill(text, values):
    def sub(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"placeholder {{{key}}} not found in OpusTaxa config or envs")
        return str(values[key])
    return re.sub(r"\{([A-Za-z0-9_:\-]+)\}", sub, text) if isinstance(text, str) else text


def fill_all(obj, values):
    if isinstance(obj, dict):
        return {k: fill_all(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill_all(v, values) for v in obj]
    return fill(obj, values)


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------

CURL_ERRORS = {6: "could not resolve host", 7: "could not connect", 28: "timed out",
               35: "TLS handshake failed", 52: "empty reply", 56: "connection reset",
               60: "TLS certificate problem"}
RETRY_CODES = {None, 408, 425, 429, 500, 502, 503, 504}
_local = threading.local()  # per-thread log and deadline


def log(msg):
    getattr(_local, "lines", []).append(msg)


def http_get(url, timeout, first_byte_only=True, max_bytes=5_000_000):
    """One request through curl, which enforces a hard total time limit.

    Returns dict(ok, code, size, body, error, seconds).
    """
    with tempfile.TemporaryDirectory() as tmp:
        hdr, body_path = os.path.join(tmp, "h"), os.path.join(tmp, "b")
        cmd = ["curl", "-sS", "-L", "--max-redirs", "10",
               "--max-time", str(timeout), "--connect-timeout", str(min(15, timeout)),
               "-A", USER_AGENT, "-D", hdr, "-o", body_path, "-w", "%{http_code}"]
        if first_byte_only:
            # A ranged GET works on presigned S3/figshare links, where HEAD is refused.
            # --max-filesize stops a server that ignores the range from sending the
            # whole file: curl aborts as soon as it sees the size.
            cmd += ["-r", "0-0", "--max-filesize", "1048576"]
        else:
            cmd += ["--max-filesize", str(max_bytes)]
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd + [url], capture_output=True, text=True, timeout=timeout + 15)
            exit_code, out = proc.returncode, proc.stdout.strip()
        except subprocess.TimeoutExpired:
            exit_code, out = 28, ""
        seconds = time.monotonic() - start
        code = int(out) if out.isdigit() and out != "000" else None
        headers = {}
        if os.path.exists(hdr):
            blocks = [b for b in open(hdr, errors="replace").read().replace("\r", "").split("\n\n") if b.strip()]
            if blocks:
                for line in blocks[-1].splitlines()[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        headers[k.strip().lower()] = v.strip()
        body = open(body_path, "rb").read(max_bytes) if os.path.exists(body_path) else b""

    size = None
    m = re.search(r"/(\d+)$", headers.get("content-range", ""))
    if m:
        size = int(m.group(1))
    elif code == 200 and headers.get("content-length", "").isdigit():
        size = int(headers["content-length"])

    if code == 416:  # range not satisfiable: the file exists but is empty
        return {"ok": True, "code": 416, "size": 0, "body": b"", "error": None, "seconds": seconds}
    if code in (200, 206) and exit_code in (0, 63):  # 63: stopped early by --max-filesize
        return {"ok": True, "code": code, "size": size, "body": body, "error": None, "seconds": seconds}
    if code and code >= 400:
        error = f"HTTP {code}"
    elif exit_code:
        error = CURL_ERRORS.get(exit_code, f"curl error {exit_code}")
        if exit_code == 28:
            error += f" after {timeout}s"
    else:
        error = f"unexpected HTTP {code}"
    return {"ok": False, "code": code, "size": None, "body": b"", "error": error, "seconds": seconds}


def fetch(url, settings, first_byte_only=True):
    """Retry a request; return the last result plus how many tries it took.

    Only timeouts, connection failures and 5xx/429 answers are retried: a 404
    will not change in a minute. Nothing is tried once the database's time
    limit has passed.
    """
    attempts = settings.get("attempts", 3)
    waits = settings.get("retry_wait", [10, 30])
    deadline = getattr(_local, "deadline", float("inf"))
    res = {"ok": False, "code": None, "size": None, "body": b"", "seconds": 0,
           "error": "not checked: this database hit its time limit"}
    tries = 0
    for i in range(attempts):
        if time.monotonic() >= deadline:
            break
        res = http_get(url, settings.get("timeout", 30), first_byte_only)
        tries = i + 1
        if res["ok"] or res["code"] not in RETRY_CODES:
            break
        wait = waits[min(i, len(waits) - 1)]
        if i < attempts - 1 and time.monotonic() + wait < deadline:
            time.sleep(wait)
    res["tries"] = tries
    state = f"ok {res['code']}" if res["ok"] else f"FAIL {res['error']}"
    size = f", {human(res['size'])}" if res.get("size") else ""
    log(f"  {state}{size} in {res['seconds']:.1f}s"
        f"{f' (try {tries})' if tries > 1 else ''}  {short(url)}")
    return res


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def check_url(url, ep, settings, prev_sizes, today, notes):
    """Check one URL. Returns (status, reason, size)."""
    text_mode = "expect_text" in ep
    res = fetch(url, settings, first_byte_only=not text_mode)
    if not res["ok"]:
        return RED, f"{short(url)}: {res['error']}", None
    if text_mode and ep["expect_text"].encode() not in res["body"]:
        return RED, f"{short(url)}: answered, but without the expected content", None

    size = res["size"]
    prev = prev_sizes.get(url) or {}
    if size:
        if prev.get("size") and prev["size"] != size:
            if ep.get("changes_expected"):
                notes.append(f"{short(url)} has a new upstream release "
                             f"({human(prev['size'])} → {human(size)})")
                prev_sizes[url] = {"size": size}
            else:
                prev_sizes[url] = {"size": size, "changed_on": today, "was": prev["size"]}
        elif not prev:
            prev_sizes[url] = {"size": size}
    entry = prev_sizes.get(url, {})
    if entry.get("changed_on"):
        days = (dt.date.fromisoformat(today) - dt.date.fromisoformat(entry["changed_on"])).days
        if days < SIZE_CHANGE_DAYS:
            return AMBER, (f"{short(url)} changed size upstream on {entry['changed_on']} "
                           f"({human(entry['was'])} → {human(entry['size'])}); "
                           "check that OpusTaxa still expects this file"), size
        prev_sizes[url] = {"size": entry["size"]}
    status, reason = GREEN, None
    if res["tries"] > 1:
        notes.append(f"{short(url)} answered on try {res['tries']}")
    return status, reason, size


def check_zenodo(z, settings):
    """Confirm the file is listed in the Zenodo record with the pinned md5."""
    res = fetch(f"https://zenodo.org/api/records/{z['record']}", settings, first_byte_only=False)
    if not res["ok"]:
        return RED, f"Zenodo record {z['record']}: {res['error']}"
    try:
        files = json.loads(res["body"]).get("files", [])
    except ValueError:
        return AMBER, f"Zenodo record {z['record']}: could not read the record"
    match = [f for f in files if f.get("key") == z["file"]]
    if not match:
        return RED, f"Zenodo record {z['record']} no longer lists {z['file']}"
    checksum = match[0].get("checksum", "").replace("md5:", "")
    if z.get("md5") and checksum and checksum != z["md5"]:
        return RED, f"{z['file']}: md5 on Zenodo ({checksum}) differs from OpusTaxa's pin ({z['md5']})"
    return GREEN, None


def check_genomad(package_version, settings):
    base = "https://portal.nersc.gov/genomad/__data__/"
    res = fetch(base + "releases.txt", settings, first_byte_only=False)
    if not res["ok"]:
        return RED, f"geNomad releases.txt: {res['error']}", None
    minor = package_version.rsplit(".", 1)[0] if package_version.count(".") >= 2 else package_version
    db_version = None
    for line in res["body"].decode(errors="replace").splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2 and parts[1] == minor:
            db_version = parts[0]
    if not db_version:
        return RED, f"geNomad lists no database for geNomad {minor}", None
    url = f"{base}genomad_db_v{db_version}.tar.gz"
    res = fetch(url, settings)
    if not res["ok"]:
        return RED, f"{short(url)}: {res['error']}", None
    return GREEN, None, url


def check_latest(latest, settings):
    """Return a note if upstream has a newer release than the pinned one."""
    if not latest:
        return None
    kind, pinned = latest["type"], latest.get("pinned")
    try:
        if kind == "zenodo_latest":
            res = fetch(f"https://zenodo.org/api/records/{latest['record']}/versions/latest",
                        settings, first_byte_only=False)
            if not res["ok"]:
                return None
            data = json.loads(res["body"])
            newest = str(data.get("id"))
            if newest and newest != str(latest["record"]):
                title = data.get("metadata", {}).get("version") or data.get("metadata", {}).get("title", "")
                return f"newer release on Zenodo: record {newest} {title}".strip()
            return None
        res = fetch(latest["url"], settings, first_byte_only=False)
        if not res["ok"]:
            return None
        body = res["body"].decode(errors="replace")
        if kind == "text":
            newest = body.strip().splitlines()[0].strip() if body.strip() else ""
            newest = newest.split("=")[-1].strip()
        elif kind == "toml_key":
            m = re.search(rf'^{re.escape(latest["key"])}\s*=\s*"([^"]+)"', body, re.M)
            newest = m.group(1) if m else ""
        elif kind == "s3_prefix":
            keys = re.findall(r"<Key>([^<]+)</Key>", body)
            newest = max(keys) if keys else ""
        else:
            return None
        if newest and newest != pinned:
            return f"newer release upstream: {newest.split('/')[-1]}"
    except Exception:
        return None
    return None


def run_check(db, settings, state, today):
    """Check one database in a worker thread; return (result, log lines)."""
    _local.lines = []
    _local.deadline = time.monotonic() + settings.get("db_time_limit", 300)
    start = time.monotonic()
    try:
        result = check_database(db, settings, state, today)
    except Exception as e:  # a bug in one check must not stop the others
        result = error_result(db, f"check crashed: {type(e).__name__}: {e}")
    lines = [f"{EMOJI[result['status']]} {db['id']} ({time.monotonic() - start:.0f}s): "
             f"{result['message']}"] + _local.lines
    return result, lines


def error_result(db, problem):
    return {"id": db["id"], "name": db["name"], "module": db.get("module", ""),
            "status": AMBER, "message": "check error", "problems": [problem],
            "notes": [], "latest": None, "size": None, "down_since": None,
            "last_ok": None, "urls": [], "installed": db.get("installed")}


def check_database(db, settings, state, today):
    prev = state[db["id"]]
    sizes = prev.setdefault("sizes", {})
    notes, problems, worst = [], [], GREEN
    total_size = 0
    size_incomplete = False  # a file could not be reached, so its size is unknown
    checked_urls = []

    def worse(a, b):
        order = [GREEN, AMBER, RED]
        return a if order.index(a) >= order.index(b) else b

    for ep in db["endpoints"]:
        if "genomad_release" in ep:
            status, reason, url = check_genomad(str(ep["genomad_release"]), settings)
            if url:
                checked_urls.append(url)
        elif "any_of" in ep:
            results = []
            for url in ep["any_of"]:
                checked_urls.append(url)
                results.append(check_url(url, ep, settings, sizes, today, notes))
            up = [r for r in results if r[0] != RED]
            if not up:
                size_incomplete = True
                status = RED
                reason = "all mirrors down: " + "; ".join(r[1] for r in results)
            elif len(up) < len(results):
                status = AMBER
                down = [r[1] for r in results if r[0] == RED]
                reason = "a mirror is down, another still works (" + "; ".join(down) + ")"
            else:
                status, reason = worst_of(results)
            total_size += max((r[2] or 0) for r in results)
        else:
            url = ep["url"]
            checked_urls.append(url)
            status, reason, size = check_url(url, ep, settings, sizes, today, notes)
            total_size += size or 0
            if status == RED:
                size_incomplete = True
            if status != RED and ep.get("zenodo"):
                z_status, z_reason = check_zenodo(ep["zenodo"], settings)
                if z_status != GREEN:
                    status, reason = worse(status, z_status), z_reason
        if reason:
            problems.append((status, reason))
        worst = worse(worst, status)

    latest_note = check_latest(db.get("latest"), settings)

    # A failure has to last `red_after_days` days before it is called offline:
    # academic servers often drop out for an hour.
    hard_fail = any(s == RED for s, _ in problems)
    md5_fail = any("md5" in r or "no longer lists" in r for s, r in problems if s == RED)
    if hard_fail:
        if prev.get("last_fail_date") != today:
            prev["fail_days"] = prev.get("fail_days", 0) + 1
            prev["last_fail_date"] = today
        prev.setdefault("down_since", today)
        if prev["fail_days"] < settings.get("red_after_days", 2) and not md5_fail:
            worst = AMBER
    else:
        prev["fail_days"] = 0
        prev.pop("last_fail_date", None)
        prev.pop("down_since", None)
        prev["last_ok"] = today

    if worst == GREEN:
        message = "online"
    elif worst == RED:
        message = "md5 mismatch" if md5_fail else "offline"
    elif hard_fail:
        message = "unreachable today"
    elif any("changed size" in r for r in (p for _, p in problems)):
        message = "changed upstream"
    elif any("mirror" in r for r in (p for _, p in problems)):
        message = "mirror down"
    else:
        message = "degraded"

    return {
        "id": db["id"], "name": db["name"], "module": db.get("module", ""),
        "status": worst, "message": message,
        "problems": [r for _, r in problems], "notes": notes,
        "latest": latest_note, "size": None if size_incomplete else (total_size or None),
        "installed": db.get("installed"),
        "down_since": prev.get("down_since"), "last_ok": prev.get("last_ok"),
        "urls": checked_urls,
    }


def futures_in_completion_order(futures):
    from concurrent.futures import as_completed
    return as_completed(futures)


def worst_of(results):
    for level in (RED, AMBER):
        for status, reason, _ in results:
            if status == level:
                return status, reason
    return GREEN, None


# --------------------------------------------------------------------------
# Unmonitored URLs in OpusTaxa
# --------------------------------------------------------------------------

def find_unmonitored(opustaxa_dir, monitored, ignore):
    found = set()
    url_re = re.compile(r"(?:https?|ftp)://[^\s\"'<>)}\]]+")
    for sub in ("Workflow/rules", "Workflow/scripts", "config", "Snakefile"):
        path = Path(opustaxa_dir) / sub
        files = [path] if path.is_file() else list(path.rglob("*")) if path.exists() else []
        for f in files:
            if not f.is_file() or f.suffix in (".png", ".gz"):
                continue
            for line in f.read_text(errors="replace").splitlines():
                stripped = line.strip()
                for url in url_re.findall(line):
                    url = url.rstrip(".,;:")
                    if "{" in url:
                        continue
                    found.add(url)
    monitored_norm = {norm(u) for u in monitored}
    out = []
    for url in sorted(found):
        if norm(url) in monitored_norm:
            continue
        if any(url.startswith(i) for i in ignore):
            continue
        if any(m.startswith(norm(url)) for m in monitored_norm):  # a base of a monitored URL
            continue
        if re.search(r"(doi\.org|github\.com|readthedocs|wiki|docs?\.)", url):
            continue
        out.append(url)
    return out


def norm(url):
    return url.split("?")[0].rstrip("/").replace("http://", "https://")


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def write_badges(results, outdir):
    outdir.mkdir(exist_ok=True)
    for r in results:
        badge = {"schemaVersion": 1, "label": r["name"],
                 "message": r["message"], "color": BADGE_COLOUR[r["status"]]}
        (outdir / f"{r['id']}.json").write_text(json.dumps(badge, indent=2) + "\n")
    up = sum(r["status"] == GREEN for r in results)
    reds = sum(r["status"] == RED for r in results)
    colour = "brightgreen" if up == len(results) else "red" if reds else "orange"
    (outdir / "overall.json").write_text(json.dumps(
        {"schemaVersion": 1, "label": "databases", "message": f"{up}/{len(results)} online",
         "color": colour}, indent=2) + "\n")


def render_table(results, unmonitored, now, versions):
    lines = [f"_Last checked {now:%Y-%m-%d %H:%M} UTC · runs daily · "
             f"[run history](../../actions/workflows/check-databases.yml)_", ""]
    up = sum(r["status"] == GREEN for r in results)
    lines += [f"**{up} of {len(results)} online**", "",
              "| | Database | Used for | Download | Installed | Details |", "|---|---|---|---|---|---|"]
    for r in results:
        details = []
        if r["status"] == RED and r["down_since"]:
            details.append(f"down since {r['down_since']}")
        details += r["problems"]
        if r["latest"]:
            details.append("ℹ️ " + r["latest"])
        details += ["ℹ️ " + n for n in r["notes"] if "new upstream release" in n]
        cell = "<br>".join(escape(d) for d in details) or ""
        download = human(r["size"]) if r["size"] and r["size"] > 1_000_000 else "—"
        lines.append(f"| {EMOJI[r['status']]} | {escape(r['name'])} | {escape(r['module'])} "
                     f"| {download} | {r.get('installed') or '—'} | {cell} |")
    lines += ["", "Download is the compressed size the server reports today; Installed is "
              "the size on disk after unpacking and indexing.", "",
              "🟢 online · 🟠 unreachable today, a mirror down, or the file changed upstream · "
              "🔴 offline two days running, or the md5 no longer matches"]
    if versions:
        lines += ["", "## Tool versions", "",
                  f"_Checked {versions.get('checked', '?')} by OpusTaxa's weekly version check_", "",
                  "| | Tool | Pinned | Latest | Where |", "|---|---|---|---|---|"]
        vemoji = {"current": "🟢", "update": "🟡", "unknown": "⚪", "mismatch": "🟠"}
        for t in versions.get("tools", []):
            lines.append(f"| {vemoji.get(t['state'], '⚪')} | {escape(t['name'])} | {t['pinned']} "
                         f"| {t.get('latest') or '—'} | {escape(t.get('where', ''))} |")
        lines += ["", "🟢 current · 🟡 newer release available · "
                  "🟠 conda env and container pin different versions · ⚪ could not check"]
    if unmonitored:
        lines += ["", "<details><summary>URLs in OpusTaxa that are not monitored "
                  f"({len(unmonitored)})</summary>", "",
                  "Add them to `databases.yaml`, or to `drift_ignore` if they are not downloads.", ""]
        lines += [f"- {u}" for u in unmonitored]
        lines += ["", "</details>"]
    return "\n".join(lines)


def update_readme(path, table):
    start, end = "<!-- STATUS:START -->", "<!-- STATUS:END -->"
    text = path.read_text() if path.exists() else f"# OpusTaxa database status\n\n{start}\n{end}\n"
    if start not in text:
        text += f"\n{start}\n{end}\n"
    before, rest = text.split(start, 1)
    _, after = rest.split(end, 1)
    path.write_text(f"{before}{start}\n{table}\n{end}{after}")


def write_summary(results, unmonitored):
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    lines = ["| | Database | Status | Details |", "|---|---|---|---|"]
    for r in results:
        detail = "<br>".join(escape(d) for d in r["problems"] + r["notes"] + ([r["latest"]] if r["latest"] else []))
        lines.append(f"| {EMOJI[r['status']]} | {escape(r['name'])} | {r['message']} | {detail} |")
    if unmonitored:
        lines += ["", "**Not monitored:** " + ", ".join(unmonitored)]
    text = "\n".join(lines) + "\n"
    if target:
        with open(target, "a") as fh:
            fh.write(text)
    else:
        print(text)


# --------------------------------------------------------------------------
# Issues
# --------------------------------------------------------------------------

def gh(*args, dry_run=False):
    if dry_run:
        print("[dry-run] gh", " ".join(args))
        return ""
    out = subprocess.run(["gh", *args], capture_output=True, text=True)
    if out.returncode != 0:
        print(f"warning: gh {args[0]} {args[1]} failed: {out.stderr.strip()}", file=sys.stderr)
    return out.stdout


def sync_issues(results, state, dry_run, today):
    gh("label", "create", ISSUE_LABEL, "--color", "d73a4a", "--force",
       "--description", "A database OpusTaxa downloads is offline", dry_run=dry_run)
    # Issues already open (in case state/status.json was lost or edited)
    open_issues = {}
    if not dry_run:
        listing = gh("issue", "list", "--label", ISSUE_LABEL, "--state", "open",
                     "--json", "number,title", "--limit", "100")
        for issue in json.loads(listing or "[]"):
            open_issues[issue["title"]] = issue["number"]
    for r in results:
        prev = state[r["id"]]
        number = prev.get("issue") or next(
            (n for t, n in open_issues.items() if t.startswith(f"🔴 {r['name']} is ")), None)
        if r["status"] == RED and not number:
            body = (f"**{r['name']}** ({r['module']}) has failed the daily check "
                    f"since {r['down_since']}.\n\n"
                    + "\n".join(f"- {p}" for p in r["problems"])
                    + "\n\nURLs checked:\n" + "\n".join(f"- {u}" for u in r["urls"])
                    + "\n\nThis issue closes itself when the database is reachable again.")
            out = gh("issue", "create", "--title", f"🔴 {r['name']} is {r['message']}",
                     "--label", ISSUE_LABEL, "--body", body, dry_run=dry_run)
            m = re.search(r"/issues/(\d+)", out)
            if m:
                prev["issue"] = int(m.group(1))
        elif r["status"] != RED and number:
            note = "back online" if r["status"] == GREEN else f"reachable again ({r['message']})"
            gh("issue", "close", str(number), "--comment",
               f"🟢 {r['name']} is {note} as of {today}.", dry_run=dry_run)
            prev.pop("issue", None)
        elif number:
            prev["issue"] = number


# --------------------------------------------------------------------------

def human(n):
    if not n:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def short(url):
    return re.sub(r"^https?://", "", url.split("?")[0])


def escape(text):
    return str(text).replace("|", "\\|")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--opustaxa", required=True, help="path to a checkout of OpusTaxa")
    ap.add_argument("--config", default=ROOT / "databases.yaml", type=Path)
    ap.add_argument("--only", help="comma-separated database ids to check")
    ap.add_argument("--dry-run", action="store_true", help="print issue actions, do not run them")
    ap.add_argument("--no-issues", action="store_true", help="skip opening and closing issues")
    args = ap.parse_args()

    spec = yaml.safe_load(args.config.read_text())
    settings = spec.get("settings", {})
    values = load_opustaxa_values(args.opustaxa, spec["opustaxa"]["config"])

    state_path = ROOT / "state" / "status.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date().isoformat()

    jobs, results_by_id = [], {}
    for db in spec["databases"]:
        if args.only and db["id"] not in args.only.split(","):
            continue
        state.setdefault(db["id"], {})
        try:
            jobs.append(fill_all(db, values))
        except KeyError as e:
            results_by_id[db["id"]] = error_result(db, str(e))

    # Databases are checked in parallel; each one's log is printed as it finishes.
    with ThreadPoolExecutor(max_workers=settings.get("workers", 8)) as pool:
        futures = [pool.submit(run_check, db, settings, state, today) for db in jobs]
        for future in futures_in_completion_order(futures):
            result, lines = future.result()
            results_by_id[result["id"]] = result
            print("\n".join(lines), flush=True)
    results = [results_by_id[db["id"]] for db in spec["databases"] if db["id"] in results_by_id]

    monitored = [u for r in results for u in r["urls"]]
    unmonitored = find_unmonitored(args.opustaxa, monitored, spec.get("drift_ignore", []))

    versions_path = ROOT / "versions" / "versions.json"
    versions = json.loads(versions_path.read_text()) if versions_path.exists() else None

    write_badges(results, ROOT / "badges")
    update_readme(ROOT / "README.md", render_table(results, unmonitored, now, versions))
    write_summary(results, unmonitored)
    if not args.no_issues:
        sync_issues(results, state, args.dry_run, today)

    state_path.parent.mkdir(exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")

    reds = [r["name"] for r in results if r["status"] == RED]
    print(f"{len(results) - len(reds)}/{len(results)} not offline" + (f"; offline: {', '.join(reds)}" if reds else ""))


if __name__ == "__main__":
    sys.exit(main())
