#!/usr/bin/env python3
"""Aggregate gap notes across a profile's scored listings (no API calls).

Every match report already stores the requirements the resume doesn't support
(`gaps`). Individually they're per-listing review notes; aggregated they answer
a more useful question: "which missing skill keeps costing me across the jobs I
actually want?" — i.e. the highest-ROI thing to learn next, or the real
experience worth surfacing in the profile.

Pure read, like rank_jobs.py: parses resumes/<profile>/*/match.json (falling
back to the match.md "## Gaps" section for listings scored before gaps were
persisted in the JSON) and counts recurring terms deterministically.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from common import STOPWORDS, term_tokens

_GAPS_HEADING_RE = re.compile(r"^## Gaps\s*$", re.MULTILINE)


def parse_gaps_markdown(md_text: str) -> list[str]:
    """Recover the gap bullets from a match.md written by add_job_listing.py."""
    m = _GAPS_HEADING_RE.search(md_text)
    if not m:
        return []
    gaps = []
    for line in md_text[m.end():].splitlines():
        if line.startswith("## "):
            break
        if line.startswith("- ") and line[2:].strip() != "(none identified)":
            gaps.append(line[2:].strip())
    return gaps


def _gap_terms(gaps: list[str]) -> dict[str, str]:
    """Meaningful terms (unigrams + adjacent bigrams) across one listing's gaps.

    Returns {normalized: display}. Deterministic keyword extraction, not NLP —
    good enough to line up "No Kubernetes experience" with "lacks Kubernetes".
    """
    terms: dict[str, str] = {}

    def _add(norm: str, display: str) -> None:
        # Prefer a display form with real casing over an all-lowercase one.
        if norm not in terms or (terms[norm].islower() and not display.islower()):
            terms[norm] = display

    for gap in gaps:
        tokens = term_tokens(gap)
        kept = [tok.lower() not in STOPWORDS for tok in tokens]
        for i, tok in enumerate(tokens):
            if not kept[i]:
                continue
            _add(tok.lower(), tok)
            if i + 1 < len(tokens) and kept[i + 1]:
                nxt = tokens[i + 1]
                _add(f"{tok.lower()} {nxt.lower()}", f"{tok} {nxt}")
    return terms


def load_gap_trends(profile: str) -> dict:
    """The profile's per-listing gaps plus terms recurring across listings.

    Pure read, no Claude/network calls. Shared by the CLI and the web app.
    Returns {"listing_count", "listings": [{slug, title, company, score,
    gaps}], "trends": [{"term", "count", "slugs"}]} with listings sorted best
    score first and trends sorted most-recurring first. Only terms appearing
    in >= 2 listings' gaps count as a trend.
    """
    listings = []
    for match_path in sorted((Path("resumes") / profile).glob("*/match.json")):
        entry = json.loads(match_path.read_text(encoding="utf-8"))
        gaps = entry.get("gaps")
        if gaps is None:
            # Scored before gaps were persisted in match.json — recover from
            # the human-readable report next to it.
            md_path = match_path.parent / "match.md"
            gaps = parse_gaps_markdown(md_path.read_text(encoding="utf-8")) if md_path.exists() else []
        listings.append(
            {
                "slug": entry["slug"],
                "title": entry.get("title", "Unknown title"),
                "company": entry.get("company", "Unknown company"),
                "score": entry.get("score", 0),
                "gaps": gaps,
            }
        )
    listings.sort(key=lambda e: e["score"], reverse=True)

    term_slugs: dict[str, set[str]] = {}
    term_display: dict[str, str] = {}
    for listing in listings:
        for norm, display in _gap_terms(listing["gaps"]).items():
            term_slugs.setdefault(norm, set()).add(listing["slug"])
            if norm not in term_display or (term_display[norm].islower() and not display.islower()):
                term_display[norm] = display

    recurring = {n: s for n, s in term_slugs.items() if len(s) >= 2}
    # A unigram that only ever appears inside one recurring bigram ("machine"
    # inside "machine learning") is noise next to it — keep the bigram only.
    bigrams = {n: s for n, s in recurring.items() if " " in n}
    trends = []
    for norm, slugs in recurring.items():
        if " " not in norm and any(
            norm in bi.split() and slugs == bislugs for bi, bislugs in bigrams.items()
        ):
            continue
        trends.append({"term": term_display[norm], "count": len(slugs), "slugs": sorted(slugs)})
    trends.sort(key=lambda t: (-t["count"], t["term"].lower()))

    return {"listing_count": len(listings), "listings": listings, "trends": trends}


def main():
    parser = argparse.ArgumentParser(
        description="Report gap themes recurring across a profile's scored listings (no API calls)."
    )
    parser.add_argument("--profile", required=True, help="Profile name")
    args = parser.parse_args()

    report = load_gap_trends(args.profile)
    if not report["listing_count"]:
        print(f"No scored job listings found for profile '{args.profile}'. Run add_job_listing.py first.")
        sys.exit(0)

    n = report["listing_count"]
    print(f"Gap trends for '{args.profile}' across {n} scored listing{'s' if n != 1 else ''}:\n")
    if report["trends"]:
        for t in report["trends"]:
            print(f"  {t['count']}/{n} listings  {t['term']}  ({', '.join(t['slugs'])})")
    elif n < 2:
        print("  (trends need at least 2 scored listings — add more to see recurring gaps)")
    else:
        print("  (no gap terms recur across listings yet)")

    print("\nPer-listing gaps:")
    for listing in report["listings"]:
        print(f"\n[{listing['score']:3d}/100] {listing['title']} — {listing['company']} ({listing['slug']})")
        if listing["gaps"]:
            for gap in listing["gaps"]:
                print(f"  - {gap}")
        else:
            print("  (none recorded)")


if __name__ == "__main__":
    main()
