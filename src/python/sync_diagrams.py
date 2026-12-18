#!/usr/bin/env python3
"""Import and verify versioned Reference-model diagrams without renderer or network access."""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from linkml_runtime.utils.schemaview import SchemaView

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = Path("src/linkml/consolidated-reference.yaml")
PIN = Path("src/linkml/SOURCE.json")
IMAGES = Path("src/images/diagrams")
INTRO = Path("src/chapter/4-introduction.md")
RENDERERS = ("plantuml", "mermaid")
VERSION = re.compile(r"\d+\.\d+\.\d+\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(path.read_bytes(), object_pairs_hook=pairs)


def reference(root):
    pin = read_json(root / PIN)
    path = root / REFERENCE
    version = pin["model_version"]
    require(isinstance(version, str) and VERSION.fullmatch(version), "Invalid pinned model version")
    item = pin["files"]["consolidated-reference.yaml"]
    ref_hash = digest(path.read_bytes())
    require(item["source_path"] == "dist/linkml/consolidated-reference.yaml"
            and item["sha256"] == ref_hash, "Reference provenance checksum mismatch")
    view = SchemaView(str(path))
    require(str(view.schema.version) == version and not view.schema.imports and view.schema.slots,
            "Expected pinned canonical Reference schema, not derived FDP")
    classes = set(view.all_classes())
    require(classes and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", n) for n in classes),
            "Invalid class registry")
    return version, ref_hash, classes


def expected_paths(classes):
    views = {"overview.svg", "full.svg"} | {f"classes/{name}.svg" for name in classes}
    return {f"{renderer}/{view}" for renderer in RENDERERS for view in views}


def validate_bundle(directory, version, ref_hash, classes):
    manifest = read_json(directory / "manifest.json")
    require(manifest["manifest_schema_version"] == "1.0.0" and manifest["model_version"] == version,
            "Diagram manifest model version mismatch")
    require(manifest["reference"] == {"path": "dist/linkml/consolidated-reference.yaml", "sha256": ref_hash},
            "Diagram Reference checksum mismatch")
    records = manifest["generated_artifacts"]
    paths = expected_paths(classes)
    require(len(records) == len(paths) and {r["path"] for r in records} == paths,
            "Diagram manifest missing, duplicate or unexpected paths")
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*.svg")}
    require(paths == actual, "Unexpected or missing SVG files")
    for item in records:
        rel = item["path"]
        file = directory / rel
        require(file.is_file() and not file.is_symlink(), f"Missing or symlinked SVG: {rel}")
        data = file.read_bytes()
        require(item["renderer"] == rel.split("/")[0] and item["size_bytes"] == len(data)
                and item["sha256"] == digest(data), f"Diagram artifact drift: {rel}")
    return manifest


def provenance(directory, version, ref_hash, manifest, repository, branch, commit):
    require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository), "Invalid repository")
    require(isinstance(branch, str) and branch.strip() and not re.search(r"\s", branch), "Invalid branch")
    require(isinstance(commit, str) and COMMIT.fullmatch(commit), "Expected full 40-digit Git commit SHA")
    return {
        "repository": repository, "branch": branch, "commit": commit,
        "model_version": version, "reference_sha256": ref_hash,
        "manifest_sha256": digest((directory / "manifest.json").read_bytes()),
        "files": {r["path"]: {"sha256": r["sha256"], "size_bytes": r["size_bytes"]}
                  for r in sorted(manifest["generated_artifacts"], key=lambda r: r["path"])},
    }


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def import_bundle(root, metadata_root, repository, branch, commit):
    version, ref_hash, classes = reference(root)
    source = metadata_root / "dist/diagrams" if (metadata_root / "dist/diagrams").is_dir() else metadata_root
    manifest = validate_bundle(source, version, ref_hash, classes)
    record = provenance(source, version, ref_hash, manifest, repository, branch, commit)
    # A Git checkout must match the nominated commit and its actual committed assets.
    # A verified release directory has no Git metadata: the caller supplies its
    # externally verified commit SHA, and hashes are still checked in full.
    if (metadata_root / ".git").exists():
        head = subprocess.check_output(["git", "-C", str(metadata_root), "rev-parse", "HEAD"], text=True).strip()
        require(head == commit, f"Metadata checkout HEAD differs: {head}")
        for rel in ["manifest.json", *record["files"]]:
            path = source / rel
            committed = subprocess.check_output(
                ["git", "-C", str(metadata_root), "show", f"{commit}:{path.relative_to(metadata_root).as_posix()}"])
            require(committed == path.read_bytes(), f"Uncommitted diagram input: {rel}")
    destination = root / IMAGES / f"v{version}"
    # A failed validation never overwrites the existing version directory.
    with tempfile.TemporaryDirectory(prefix="healthri-diagrams-import-") as temp:
        staging = Path(temp)
        for rel in ["manifest.json", *record["files"]]:
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / rel, target)
        write_json(staging / "SOURCE.json", record)
        validate_bundle(staging, version, ref_hash, classes)
        if destination.exists():
            extras = {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()} - {
                "manifest.json", "SOURCE.json", *record["files"]}
            require(not extras, f"Unexpected files in versioned diagram directory: {sorted(extras)}")
        for path in staging.rglob("*"):
            if path.is_file():
                dest = destination / path.relative_to(staging)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dest)
    return destination


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.images = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "a" and "src/images/diagrams/" in values.get("href", ""):
            self.links.append(values)
        if tag == "img" and ("src/images/diagrams/" in values.get("src", "")
                             or "HRI_metadata_" in values.get("src", "")):
            self.images.append(values)


def verify_links(root, version, classes):
    prefix = f"{IMAGES.as_posix()}/v{version}/"
    def normalized(name):
        return re.sub(r"[^a-z0-9]", "", name.lower())
    known = {normalized(n): n for n in classes}
    seen_classes = set()
    seen_links = []
    def verify(path, expected):
        parser = Links()
        parser.feed(path.read_text(encoding="utf-8"))
        require(not parser.images, f"Inline model diagram in {path}")
        actual = [a["href"] for a in parser.links]
        require(len(actual) == len(expected) and set(actual) == expected, f"Missing or unexpected diagram links: {path}")
        for a in parser.links:
            require(a.get("target") == "_blank" and {"noopener", "noreferrer"} <= set(a.get("rel", "").split()),
                    f"Diagram link does not safely open a new tab: {a['href']}")
            require((root / a["href"]).is_file(), f"Broken diagram link: {a['href']}")
        seen_links.extend(actual)
    intro_paths = {prefix + f"{r}/{v}.svg" for r in RENDERERS for v in ("overview", "full")}
    if "Resource" in classes:
        intro_paths |= {prefix + f"{r}/classes/Resource.svg" for r in RENDERERS}
        seen_classes.add("Resource")
    verify(root / INTRO, intro_paths)
    for path in sorted((root / "src/class").glob("class-*.md")):
        name = known.get(normalized(path.stem.removeprefix("class-")))
        require(name is not None and name not in seen_classes, f"Unrecognized/duplicate class section: {path}")
        seen_classes.add(name)
        verify(path, {prefix + f"{r}/classes/{name}.svg" for r in RENDERERS})
    require(seen_classes == classes, "Class diagram links do not cover the Reference model")
    require(set(seen_links) == {prefix + p for p in expected_paths(classes)}, "Diagram link coverage mismatch")
    return len(seen_links)


def check(root, *, expected_version=None, links=True):
    version, ref_hash, classes = reference(root)
    require(expected_version is None or expected_version == version, "Diagram release version mismatch")
    directory = root / IMAGES / f"v{version}"
    manifest = validate_bundle(directory, version, ref_hash, classes)
    record = read_json(directory / "SOURCE.json")
    require(record == provenance(directory, version, ref_hash, manifest, record["repository"],
                                 record["branch"], record["commit"]), "Diagram import provenance mismatch")
    count = verify_links(root, version, classes) if links else len(expected_paths(classes))
    print(f"Verified {count} versioned Reference SVGs, manifest and provenance" + (" and links." if links else "."))
    return count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--metadata-root", type=Path, help="Local verified metadata checkout or diagram release directory")
    modes.add_argument("--check", action="store_true")
    parser.add_argument("--repository", default="pedropaulofb/health-ri-metadata")
    parser.add_argument("--branch", default="linkml/diagram-generation")
    parser.add_argument("--commit")
    args = parser.parse_args(argv)
    try:
        if args.check:
            check(args.root.resolve())
        else:
            require(args.commit is not None, "--commit is required when importing")
            path = import_bundle(args.root.resolve(), args.metadata_root.resolve(),
                                 args.repository, args.branch, args.commit)
            print(f"Imported verified diagrams into {path.relative_to(args.root.resolve())}")
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Diagram verification failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
