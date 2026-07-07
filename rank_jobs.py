#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path


def load_ranked(profile: str) -> list[dict]:
    """Return the profile's scored listings (from *_match.json), best score first.

    Pure read: globs resumes/<profile>/*/match.json, parses each, and sorts by
    score descending. Makes no Claude/network calls. Shared by the CLI and the
    web app.
    """
    match_dir = Path("resumes") / profile
    match_files = sorted(match_dir.glob("*/match.json"))
    entries = [json.loads(p.read_text(encoding="utf-8")) for p in match_files]
    entries.sort(key=lambda e: e["score"], reverse=True)
    return entries


def main():
    parser = argparse.ArgumentParser(
        description="List job listings scored for a profile (via add_job_listing.py), sorted best match first."
    )
    parser.add_argument("--profile", required=True, help="Profile name")
    args = parser.parse_args()

    entries = load_ranked(args.profile)
    if not entries:
        print(f"No scored job listings found for profile '{args.profile}'. Run add_job_listing.py first.")
        sys.exit(0)

    for rank, entry in enumerate(entries, start=1):
        print(f"{rank}. [{entry['score']:3d}/100] {entry['title']} — {entry['company']}  ({entry['slug']})")


if __name__ == "__main__":
    main()
