"""Append GitHub traffic statistics (clones and views) to CSV files.

GitHub only keeps the last 14 days of traffic data, so this script is run
regularly by the 'Record traffic stats' workflow. Each run fetches the daily
numbers, merges them with the existing CSV files (newer values replace older
ones for the same day) and writes a short summary.

Environment variables:
    REPO   owner/name of the repository, e.g. dean-nanomol/nanomol
    TOKEN  token with read access to the repository's traffic data
"""

import csv
import json
import os
import urllib.request
from datetime import datetime, timezone

FIELDS = ["date", "count", "uniques"]


def fetch(repo, token, kind):
    """Return the list of daily entries for 'clones' or 'views'."""
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/traffic/{kind}?per=day",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request) as response:
        return json.load(response)[kind]


def merge(path, entries):
    """Merge new daily entries into the CSV at path and return all rows."""
    rows = {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                rows[row["date"]] = row
    for entry in entries:
        date = entry["timestamp"][:10]
        rows[date] = {"date": date, "count": entry["count"], "uniques": entry["uniques"]}
    ordered = [rows[d] for d in sorted(rows)]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(ordered)
    return ordered


def main():
    repo = os.environ["REPO"]
    token = os.environ["TOKEN"]
    lines = [f"# Traffic summary for {repo}", ""]
    for kind in ("clones", "views"):
        rows = merge(f"{kind}.csv", fetch(repo, token, kind))
        total = sum(int(r["count"]) for r in rows)
        daily_uniques = sum(int(r["uniques"]) for r in rows)
        first = rows[0]["date"] if rows else "-"
        lines.append(
            f"- **{kind.capitalize()}** since {first}: {total} total, "
            f"{daily_uniques} daily-unique (sum of unique visitors per day)"
        )
    lines += ["", f"Last updated: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", ""]
    with open("README.md", "w") as f:
        f.write("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
