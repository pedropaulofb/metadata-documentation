"""Synchronize current documentation to one verified metadata-fork commit.

No download or GitHub write is performed here. The caller checks out the
nominated metadata revision; workflows handle any subsequent PR.
"""
from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

from LinkML_To_Html import render_tables, synchronize
from sync_diagrams import (ROOT, PIN, REFERENCE, IMAGES, check, digest, import_bundle,
                           read_json, reference, require, write_json)

REPOSITORY = "pedropaulofb/health-ri-metadata"
BRANCHES = {"linkml/phase-5-cutover", "linkml/automated-regeneration"}
SOURCE_FILES = {
    "consolidated-reference.yaml": "dist/linkml/consolidated-reference.yaml",
    "vocabularies.yaml": "vocabularies/vocabularies.yaml",
}
MANIFEST = Path("dist/linkml/release-manifest.json")
AUTHORITY = {
    ".linkmllint.yaml", "profiles/fdp.yaml", "vocabularies/vocabularies.yaml",
    *(f"schema/{name}.yaml" for name in ("health-ri-core", "common", "catalogue-model",
                                        "supporting-entities", "tabular-model")),
    "Formalisation(shacl)/Core/ValueLists/edam-has-topic.tsv",
    "Formalisation(shacl)/Core/ValueLists/schema-measurement-technique.tsv",
}


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def committed(root, commit, relative):
    rel = PurePosixPath(relative)
    require(not rel.is_absolute() and ".." not in rel.parts and rel.as_posix() == relative,
            f"Unsafe artifact path: {relative}")
    path = root / relative
    require(path.is_file() and path.resolve() == path,
            f"Missing or symlinked artifact: {relative}")
    data = path.read_bytes()
    require(data == git(root, "show", f"{commit}:{relative}"),
            f"Uncommitted metadata input: {relative}")
    return data


def record_map(records):
    require(isinstance(records, list), "Expected manifest record list")
    result = {}
    for entry in records:
        path = entry["path"]
        require(path not in result, f"Duplicate manifest path: {path}")
        result[path] = entry
    return result


def verify_record(data, entry):
    require(entry["size_bytes"] == len(data) and entry["sha256"] == digest(data),
            f"Manifest checksum or size mismatch: {entry['path']}")


def generated_path(relative):
    p = PurePosixPath(relative)
    require(not p.is_absolute() and ".." not in p.parts and p.as_posix() == relative,
            f"Unsafe generated path: {relative}")
    if p.parts[0] == "Core":
        return f"Formalisation(shacl)/{relative}"
    require(p.parts[0] in {"linkml", "excel"}, f"Unexpected artifact: {relative}")
    return f"dist/{relative}"


def verify_source(root, commit, branch):
    require(branch in BRANCHES, f"Unapproved metadata source branch: {branch}")
    require(re.fullmatch(r"[0-9a-f]{40}", commit) is not None, "Expected exact commit SHA")
    origin = git(root, "remote", "get-url", "origin").decode().strip()
    require(origin in {f"https://github.com/{REPOSITORY}.git", f"https://github.com/{REPOSITORY}"},
            f"Unexpected source repository: {origin}")
    require(git(root, "rev-parse", "HEAD").decode().strip() == commit,
            "Metadata checkout HEAD differs from requested commit")
    require(git(root, "rev-parse", f"refs/remotes/origin/{branch}").decode().strip() == commit,
            "Fetched metadata branch differs from requested commit")
    committed(root, commit, MANIFEST.as_posix())
    manifest = read_json(root / MANIFEST)
    require(manifest["manifest_schema_version"] == "1.0.0", "Unsupported release manifest")
    authority = record_map(manifest["authoritative_sources"])
    require(set(authority) == AUTHORITY, "Incomplete authoritative source manifest")
    for path, entry in authority.items():
        verify_record(committed(root, commit, path), entry)
    groups = manifest["generated_artifacts"]
    require(set(groups) == {"linkml", "pieces", "fdp_bundles", "validation", "config", "excel"},
            "Incomplete generated artifact manifest")
    profile = yaml.safe_load((root / "profiles/fdp.yaml").read_bytes())
    registry, packaging = profile["classes"], profile["packaging"]
    expected = {
        "linkml": {"linkml/consolidated-reference.yaml", "linkml/derived-fdp.yaml"},
        "pieces": {f"Core/{packaging['pieces_dir']}/{c['piece_filename']}" for c in registry.values()},
        "fdp_bundles": {f"Core/{packaging['fair_data_point_dir']}/{c['fdp_bundle_filename']}"
                        for c in registry.values() if c["independent_fdp_class"]},
        "validation": {f"Core/{packaging['validation_dir']}/HRI-Datamodel-shapes.ttl"},
        "config": {"Core/Properties.yaml"},
        "excel": {"excel/Health-RI_Reference.xlsx"},
    }
    for group, paths in expected.items():
        require(set(record_map(groups[group])) == paths, f"Incomplete {group} manifest inventory")
    generated = record_map([entry for records in groups.values() for entry in records])
    for path, entry in generated.items():
        verify_record(committed(root, commit, generated_path(path)), entry)
    pinned = {name: committed(root, commit, path) for name, path in SOURCE_FILES.items()}
    return manifest["model_version"], pinned


def synchronize_reference(root, metadata, branch, commit):
    root, metadata = root.resolve(), metadata.resolve()
    require(root != metadata and root not in metadata.parents and metadata not in root.parents,
            "Documentation and metadata checkouts must be separate")
    old_version, _, old_classes = reference(root)
    version, pinned = verify_source(metadata, commit, branch)
    require(version == old_version,
            f"New model version {version}: update Bikeshed status, versioned diagram links "
            "and release narrative manually before synchronization")
    with tempfile.TemporaryDirectory(prefix="healthri-docs-sync-") as directory:
        stage = Path(directory) / "docs"
        shutil.copytree(root, stage, ignore=shutil.ignore_patterns(
            ".git", ".pytest_cache", "__pycache__", ".venv"))
        pin = {"repository": REPOSITORY, "branch": branch, "commit": commit,
               "model_version": version, "files": {}}
        for name, data in pinned.items():
            (stage / PIN.parent / name).write_bytes(data)
            pin["files"][name] = {"source_path": SOURCE_FILES[name], "sha256": digest(data)}
        write_json(stage / PIN, pin)
        _, _, classes = reference(stage)
        require(classes == old_classes, "Class registry changed: review class sections, table "
                "includes, links and version metadata before synchronization")
        tables = render_tables(stage / REFERENCE, stage / PIN.parent / "vocabularies.yaml",
                               stage / "src/python/links.json", stage / PIN)
        old_tables = {p.name for p in (root / "src/property").glob("*.html")}
        require(set(tables) == old_tables, "Property table inventory changed: review Bikeshed includes")
        synchronize(tables, stage / "src/property", False)
        import_bundle(stage, metadata, REPOSITORY, branch, commit)
        check(stage, expected_version=version)
        subprocess.run([sys.executable, str(stage / "src/python/check_version_consistency.py")],
                       cwd=stage, check=True)
        allowed = {PIN, *(PIN.parent / name for name in SOURCE_FILES),
                   *(Path("src/property") / name for name in tables)}
        image_root = IMAGES / f"v{version}"
        allowed.update(p.relative_to(stage) for p in (stage / image_root).rglob("*") if p.is_file())
        changes = {}
        for rel in allowed:
            data = (stage / rel).read_bytes()
            target = root / rel
            require(target.resolve() == target, f"Symlinked documentation output: {rel}")
            if not target.is_file() or target.read_bytes() != data:
                changes[rel] = data
        # A completely valid staged tree is required before touching any output.
        for rel, data in sorted(changes.items()):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(f"Synchronized {len(changes)} files from {commit}")
        return sorted(changes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--metadata-root", type=Path, required=True)
    parser.add_argument("--branch", choices=sorted(BRANCHES), required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        synchronize_reference(args.root, args.metadata_root, args.branch, args.commit)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Reference synchronization blocked: {exc}\n")


if __name__ == "__main__":
    main()
