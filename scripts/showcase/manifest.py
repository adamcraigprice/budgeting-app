"""The capture's manifest: one entry per saved screenshot (file, page, theme, caption), written as
manifest.json for the showcase page to read and manifest.md for people. Pure, so tests can check
it without a browser."""

import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Shot:
    """One screenshot to take. `path` is the app URL to open; `theme` is light or dark."""

    name: str
    path: str
    caption: str
    theme: str = "light"
    feature: str = ""

    @property
    def filename(self):
        return f"{slug(self.name)}-{self.theme}.png"


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def entry(shot, width, height):
    return {
        "file": shot.filename,
        "name": shot.name,
        "feature": shot.feature,
        "page": shot.path,
        "theme": shot.theme,
        "caption": shot.caption,
        "width": width,
        "height": height,
    }


def check_unique(shots):
    """Raise ValueError if two shots would write the same file."""
    seen = set()
    for shot in shots:
        if shot.filename in seen:
            raise ValueError(f"Two shots write {shot.filename}.")
        seen.add(shot.filename)


def to_json(entries, generated_on):
    return json.dumps({"generated_on": generated_on, "images": entries}, indent=2) + "\n"


def to_markdown(entries, generated_on):
    lines = [
        "# Copia showcase screenshots",
        "",
        f"Captured {generated_on} on the made-up demo account (demo@example.com).",
        "",
        "| File | Page | Theme | Caption |",
        "| --- | --- | --- | --- |",
    ]
    for item in entries:
        caption = item["caption"].replace("|", "\\|")
        lines.append(f"| {item['file']} | `{item['page']}` | {item['theme']} | {caption} |")
    return "\n".join(lines) + "\n"


def merge(existing, new):
    """Entries from an earlier run (`--only` captures a few) updated by this run's, by file,
    in the earlier order with new files at the end."""
    by_file = {item["file"]: item for item in existing}
    order = [item["file"] for item in existing]
    for item in new:
        if item["file"] not in by_file:
            order.append(item["file"])
        by_file[item["file"]] = item
    return [by_file[name] for name in order]
