#!/usr/bin/env python3
"""One-off move of the vinyl-manager collection into Cratekeeper.

Reads vinyl-manager's CSV export (GET /api/v1/release/export-csv) and writes one Cratekeeper
draft per release into <library root>/_VINYL/drafts/<id>/draft.json. Recorded snippets are
NOT imported (too low quality); every track starts without a snippet and gets one through
Find or Record in Cratekeeper. Rating, BPM and key per track are kept and land in the MP3
when the draft is finished. Genres are dropped on purpose: tracks are sorted from scratch.

Releases keep their vinyl-manager ID (it is on the sleeve sticker). Releases without one get
new IDs after the highest ID found anywhere in the library, in export order.

Usage:
    python3 export_to_cratekeeper.py releases.csv ~/Music/Library/Electronic          # dry run
    python3 export_to_cratekeeper.py releases.csv ~/Music/Library/Electronic --write
"""

import argparse
import csv
import json
import os
import re
import sys

VINYL_FILE = re.compile(r"^\[VINYL (\d{6})-")
ID = re.compile(r"^\d{6}$")


def names(value):
    """vinyl-manager stores artists/labels as a JSON list of {"name", "id"}."""
    return [item["name"].strip() for item in json.loads(value or "[]") if item.get("name", "").strip()]


def used_ids(root):
    """IDs of vinyl files anywhere under the root (trash included) and existing drafts."""
    ids = {}
    for folder, _, files in os.walk(root):
        for name in files:
            match = VINYL_FILE.match(name)
            if match:
                ids.setdefault(match.group(1), os.path.join(folder, name))
    drafts = os.path.join(root, "_VINYL", "drafts")
    for name in os.listdir(drafts) if os.path.isdir(drafts) else []:
        if ID.match(name):
            ids.setdefault(name, os.path.join(drafts, name))
    return ids


def int_or_none(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def to_draft(row, record_id):
    short = row["short"].strip()
    # Releases synced from Discogs stored the Discogs release ID in `short`, the others the catalog number.
    discogs_id = int(short) if short.isdigit() else None
    labels = names(row["labels"])
    year = row["year"].strip()
    notes = [row["notes"].strip()]
    if row["purchased_at"].strip():
        notes.append(f"Purchased: {row['purchased_at'].strip()[:10]}")
    artist = ", ".join(names(row["artists"]))
    tracks = []
    for track in json.loads(row["tracks"] or "[]"):
        rating = int_or_none(track.get("rating"))
        tracks.append(
            {
                "position": (track.get("side") or "").strip(),
                "artist": artist,
                "title": (track.get("name") or "").strip(),
                "snippet": None,
                "rating": rating if rating and rating <= 5 else None,
                "bpm": int_or_none(track.get("bpm")),
                "key": (track.get("key") or "").strip() or None,
            }
        )
    return {
        "id": record_id,
        "discogs_id": discogs_id,
        "discogs_url": f"https://www.discogs.com/release/{discogs_id}" if discogs_id else "",
        "artist": artist,
        "title": row["name"].strip(),
        "label": labels[0] if labels else "",
        "catno": "" if discogs_id else short,
        "year": year if year.isdigit() and year != "0" else "",
        "format": row["format"].strip(),
        "styles": row["styles"].strip(),
        "notes": "\n".join(n for n in notes if n),
        "cover_url": row["thumb"].strip(),
        "videos": [],
        "tracks": tracks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", help="vinyl-manager CSV export")
    parser.add_argument("root", help="Cratekeeper library root")
    parser.add_argument("--write", action="store_true", help="write the drafts (default: dry run)")
    args = parser.parse_args()

    root = os.path.expanduser(args.root)
    if not os.path.isdir(root):
        sys.exit(f"Library root not found: {root}")
    csv.field_size_limit(1 << 30)  # rows carry base64 audio
    with open(args.csv, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    taken = used_ids(root)
    with_id = [row for row in rows if ID.match(row["id_number"].strip())]
    clashes = [(row["id_number"], row["name"], taken[row["id_number"]]) for row in with_id if row["id_number"] in taken]
    if clashes:
        for record_id, name, where in clashes:
            print(f"ID {record_id} ({name}) is already used by {where}", file=sys.stderr)
        sys.exit("Nothing written: free those IDs first.")

    next_id = max([int(i) for i in taken] + [int(row["id_number"]) for row in with_id] + [0]) + 1
    drafts = []
    for row in rows:
        record_id = row["id_number"].strip()
        if not ID.match(record_id):
            record_id = f"{next_id:06d}"
            next_id += 1
        drafts.append(to_draft(row, record_id))

    tracks = sum(len(d["tracks"]) for d in drafts)
    print(f"{len(drafts)} releases, {tracks} tracks; {len(rows) - len(with_id)} get new IDs.")
    for draft in sorted(drafts, key=lambda d: d["id"]):
        print(f"  {draft['id']}  {draft['artist']} - {draft['title']}  [{draft['label']} {draft['catno']}]  {len(draft['tracks'])} tracks")
    if not args.write:
        print("Dry run. Pass --write to create the drafts.")
        return

    base = os.path.join(root, "_VINYL", "drafts")
    for draft in drafts:
        folder = os.path.join(base, draft["id"])
        os.makedirs(folder)  # fails rather than overwrite
        with open(os.path.join(folder, "draft.json"), "w", encoding="utf-8") as handle:
            json.dump(draft, handle, ensure_ascii=False, indent=2)
    print(f"Wrote {len(drafts)} drafts to {base}")


if __name__ == "__main__":
    main()
