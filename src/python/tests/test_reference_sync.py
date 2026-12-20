"""Offline provenance and staged synchronization tests."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src/python"))
from sync_reference import (AUTHORITY, MANIFEST, REPOSITORY, SOURCE_FILES,
                            generated_path, synchronize_reference, verify_source)
from sync_diagrams import digest

BRANCH = "linkml/phase-5-cutover"


def run_git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def commit(root):
    run_git(root, "add", ".")
    run_git(root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "Fixture")
    sha = run_git(root, "rev-parse", "HEAD")
    run_git(root, "update-ref", f"refs/remotes/origin/{BRANCH}", sha)
    return sha


@pytest.fixture
def metadata(tmp_path):
    root = tmp_path / "metadata"
    root.mkdir()
    run_git(root, "init", "-q")
    run_git(root, "remote", "add", "origin", f"https://github.com/{REPOSITORY}.git")

    def write(path, data):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)

    def record(path, relative=None):
        data = (root / path).read_bytes()
        return {"path": relative or path, "sha256": digest(data), "size_bytes": len(data)}

    for path in AUTHORITY:
        write(path, b"fixture")
    profile = {"classes": {"Test": {"piece_filename": "test.ttl",
                                   "independent_fdp_class": True, "fdp_bundle_filename": "Test.ttl"}},
               "packaging": {"pieces_dir": "PiecesShape", "fair_data_point_dir": "FairDataPointShape",
                             "validation_dir": "ValidationShape"}}
    write("profiles/fdp.yaml", yaml.safe_dump(profile).encode())
    for name, path in SOURCE_FILES.items():
        write(path, (ROOT / "src/linkml" / name).read_bytes())
    groups = {"linkml": ["linkml/consolidated-reference.yaml", "linkml/derived-fdp.yaml"],
              "pieces": ["Core/PiecesShape/test.ttl"], "fdp_bundles": ["Core/FairDataPointShape/Test.ttl"],
              "validation": ["Core/ValidationShape/HRI-Datamodel-shapes.ttl"],
              "config": ["Core/Properties.yaml"], "excel": ["excel/Health-RI_Reference.xlsx"]}
    for path in [p for paths in groups.values() for p in paths]:
        target = generated_path(path)
        if not (root / target).exists():
            write(target, b"fixture")
    manifest = {"manifest_schema_version": "1.0.0", "model_version": "2.1.0",
                "authoritative_sources": [record(p) for p in sorted(AUTHORITY)],
                "generated_artifacts": {k: [record(generated_path(p), p) for p in paths]
                                        for k, paths in groups.items()}}
    write(MANIFEST, json.dumps(manifest).encode())
    shutil.copytree(ROOT / "src/images/diagrams/v2.1.0", root / "dist/diagrams",
                    ignore=shutil.ignore_patterns("SOURCE.json"))
    return root, commit(root)


@pytest.fixture
def docs(tmp_path):
    root = tmp_path / "docs"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
    return root


def test_pinned_sync_idempotent(metadata, docs):
    root, sha = metadata
    changes = synchronize_reference(docs, root, BRANCH, sha)
    assert set(changes) == {Path("src/linkml/SOURCE.json"),
                            Path("src/images/diagrams/v2.1.0/SOURCE.json")}
    assert json.loads((docs / "src/linkml/SOURCE.json").read_text())["commit"] == sha
    assert not synchronize_reference(docs, root, BRANCH, sha)


def test_tampered_manifested_input(metadata, docs):
    root, sha = metadata
    before = (docs / "src/linkml/SOURCE.json").read_bytes()
    (root / SOURCE_FILES["consolidated-reference.yaml"]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="Uncommitted"):
        synchronize_reference(docs, root, BRANCH, sha)
    assert (docs / "src/linkml/SOURCE.json").read_bytes() == before


def test_wrong_commit_and_branch(metadata):
    root, sha = metadata
    with pytest.raises(ValueError, match="HEAD"):
        verify_source(root, "0" * 40, BRANCH)
    with pytest.raises(ValueError, match="Unapproved"):
        verify_source(root, sha, "main")


def test_committed_manifest_drift(metadata):
    root, _ = metadata
    (root / SOURCE_FILES["vocabularies.yaml"]).write_bytes(b"tampered")
    sha = commit(root)
    with pytest.raises(ValueError, match="checksum or size"):
        verify_source(root, sha, BRANCH)


def test_new_version_stops_before_writing(metadata, docs):
    root, _ = metadata
    manifest = json.loads((root / MANIFEST).read_text())
    manifest["model_version"] = "2.2.0"
    (root / MANIFEST).write_text(json.dumps(manifest))
    sha = commit(root)
    old = (docs / "src/linkml/SOURCE.json").read_bytes()
    with pytest.raises(ValueError, match="New model version"):
        synchronize_reference(docs, root, BRANCH, sha)
    assert (docs / "src/linkml/SOURCE.json").read_bytes() == old


def test_fetched_branch_mismatch(metadata):
    root, sha = metadata
    run_git(root, "update-ref", "-d", f"refs/remotes/origin/{BRANCH}")
    with pytest.raises(subprocess.CalledProcessError):
        verify_source(root, sha, BRANCH)


def test_manifested_fdp_disguised_as_reference(metadata, docs):
    root, _ = metadata
    # Even a consistent manifest cannot make an FDP schema a Reference input.
    path = root / SOURCE_FILES["consolidated-reference.yaml"]
    data = b"id: https://example.org/fdp\nname: fdp\nversion: 2.1.0\nclasses:\n  Example:\n    attributes:\n      id:\n        range: string\n"
    path.write_bytes(data)
    manifest = json.loads((root / MANIFEST).read_text())
    for item in manifest["generated_artifacts"]["linkml"]:
        if item["path"] == "linkml/consolidated-reference.yaml":
            item.update(sha256=digest(data), size_bytes=len(data))
    (root / MANIFEST).write_text(json.dumps(manifest))
    sha = commit(root)
    old = (docs / "src/linkml/SOURCE.json").read_bytes()
    with pytest.raises(ValueError, match="canonical Reference"):
        synchronize_reference(docs, root, BRANCH, sha)
    assert (docs / "src/linkml/SOURCE.json").read_bytes() == old
