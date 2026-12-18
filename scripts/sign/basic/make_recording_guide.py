"""Compose the filming / text-to-sign guide, without modifying either camera model.

Run from the repository root using Python 3.10+.
The input guides are already in the repository. No training data, network
connection or camera is needed to regenerate this asset.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PUBLIC = ROOT / "web/public"
OUTPUT = ROOT / "web/record-assets/huong-dan-quay.json"
EXTENDED = ROOT / "docs/sign_basic/site/data"


def load_basic() -> dict:
    page = (PUBLIC / "huong-dan-ki-hieu.html").read_text(encoding="utf-8")
    payload = page.split("const DATA = ", 1)[1].split("</script>", 1)[0]
    return json.loads(payload.strip().removesuffix(";"))


def indexed(signs: list[dict]) -> dict[str, dict]:
    rows = {}
    for sign in signs:
        label = unicodedata.normalize("NFC", sign["label"].strip())
        if not label or label in rows:
            raise ValueError(f"Invalid or duplicate label {label!r}")
        rows[label] = {**sign, "label": label}
    return rows


def validate_form(label: str, form: dict) -> None:
    # guideDraw.js encodes 13 pose points followed by 42 bytes for each hand.
    data = base64.b64decode(form["data"], validate=True)
    if not data or len(data) % 110 or form["ms"] <= 0:
        raise ValueError(f"Invalid motion data for {label!r}")
    if not any(x != 128 for x in data[26::110]):
        raise ValueError(f"No dominant hand in {label!r}")
    if not any(s.strip() for s in form["desc"].get("steps", [])):
        raise ValueError(f"No motion instructions for {label!r}")


def merge_pack(lang: str, basic: dict, full: dict, extras: dict, categories: set[str]) -> dict:
    # Keep the basic guide's order, cues, marks and local media. The other
    # pack fills labels missing a form, then adds remaining labels in order.
    old = indexed(basic["signs"])
    more = indexed(full["signs"])
    labels = list(dict.fromkeys([*old, *more]))
    hints = extras["textOnly"].get(lang, {})
    groups = extras["groups"].get(lang, {})
    category_map = {}
    for category, names in groups.items():
        if category not in categories:
            raise ValueError(f"Unknown category {category!r}")
        for name in names:
            if name not in labels or name in category_map:
                raise ValueError(f"Unknown or duplicate group entry {name!r}")
            category_map[name] = category
    rows = []
    for label in labels:
        base = old.get(label, {})
        extended = more.get(label, {})
        # Model-specific exclusions and test scores do not apply to recording.
        sign = {k: v for k, v in (extended | base).items() if k not in ("skip", "acc", "mix")}
        sign["cat"] = sign.get("cat") or category_map.get(label, "mo_rong")
        if sign["cat"] not in categories:
            raise ValueError(f"Unknown category for {label!r}")
        if not sign["vi"] and lang == "asl":
            sign["vi"] = extras["aslVi"].get(label, "")
        if label in hints:
            # Missing samples or clips with no visible dominant hand must not
            # play as a demonstration. Keep a cited written cue for filming.
            hint = hints[label]
            sign.update(forms=[], cue=hint["note"], note=hint["note"], reference=hint["source"])
        else:
            sign["forms"] = base.get("forms") or extended.get("forms") or []
            if not sign["forms"]:
                raise ValueError(f"No form or reviewed written alternative for {label!r}")
            for form in sign["forms"]:
                validate_form(label, form)
        rows.append(sign)
    sources = {s["url"]: s for s in basic["sources"]}
    for source in full["sources"]:
        if lang == "vsl" and source["name"] == "WLASL":
            continue  # only used to train the legacy recognizer
        sources[source["url"]] = source
    return {"signs": rows, "sources": list(sources.values())}


def build() -> dict:
    basic = load_basic()
    extras = json.loads((HERE / "recording_notes.json").read_bytes())
    cats = basic["cats"] + extras["categories"]
    ids = {cat["id"] for cat in cats}
    if len(ids) != len(cats):
        raise ValueError("Duplicate recording category")
    packs = {}
    for lang in ("vsl", "asl"):
        full = json.loads((EXTENDED / f"{lang}_full.json").read_bytes())
        packs[lang] = merge_pack(lang, basic["packs"][lang], full, extras, ids)
    # Filming uses the additional official recordings without expanding the camera model.
    by_label = {s["label"]: s for s in packs["vsl"]["signs"]}
    manifest = json.loads((PUBLIC / "ki-hieu-vsl/extra.json").read_bytes())
    used = set()
    for entry in manifest["entries"]:
        if entry.get("pack", "vsl") != "vsl":
            continue
        label = unicodedata.normalize("NFC", entry["label"].strip())
        filename = entry["file"]
        if not re.fullmatch(r"extra-[0-9]{3}\.mp4", filename) or filename in used:
            raise ValueError(f"Invalid or duplicate video for {label!r}")
        if label not in by_label or by_label[label].get("recording"):
            raise ValueError(f"Unknown or duplicate recording for {label!r}")
        used.add(filename)
        by_label[label]["recording"] = filename.removesuffix(".mp4")
        if entry.get("cue"):
            by_label[label]["cue"] = entry["cue"]
    return {"version": 1, "cats": cats, "packs": packs}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check the current asset without writing")
    args = parser.parse_args()
    guide = build()
    encoded = json.dumps(guide, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if args.check:
        if not OUTPUT.is_file() or OUTPUT.read_bytes() != encoded:
            raise SystemExit(f"Regenerate {OUTPUT.name} using {Path(__file__).name}")
    else:
        OUTPUT.write_bytes(encoded)
    for lang, pack in guide["packs"].items():
        signs = pack["signs"]
        videos = sum(bool(r.get("recording")) for r in signs)
        text_only = sum(not r["forms"] for r in signs)
        print(f"{lang.upper()} {len(signs)} labels, {videos} videos, {text_only} text only")
    print(OUTPUT.name, len(encoded), "bytes")


if __name__ == "__main__":
    main()
