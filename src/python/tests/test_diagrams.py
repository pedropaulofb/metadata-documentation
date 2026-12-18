"""Offline Reference diagram import, provenance, coverage and drift guards."""
from pathlib import Path
import json
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src/python"))
import sync_diagrams as diagrams


@pytest.fixture
def staged(tmp_path):
    root = tmp_path / "docs"
    for name in ("src/linkml", "src/class", "src/chapter"):
        shutil.copytree(ROOT / name, root / name)
    shutil.copytree(ROOT / diagrams.IMAGES, root / diagrams.IMAGES)
    return root


def bundle(root):
    version, _, _ = diagrams.reference(root)
    return root / diagrams.IMAGES / f"v{version}"


def test_all_diagram_links_and_manifest():
    assert diagrams.check(ROOT) == len(diagrams.expected_paths(diagrams.reference(ROOT)[2]))


def test_import_matches_exact_bytes(staged, tmp_path):
    original = bundle(staged)
    data = json.loads((original / "SOURCE.json").read_text())
    source = tmp_path / "release"
    shutil.copytree(original, source)
    shutil.rmtree(original)
    result = diagrams.import_bundle(staged, source, data["repository"], data["branch"], data["commit"])
    assert result == original
    assert {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()} == {
        p.relative_to(result): p.read_bytes() for p in result.rglob("*") if p.is_file()}
    assert diagrams.check(staged) == len(data["files"])


@pytest.mark.parametrize("change", ["missing", "extra", "modified", "manifest", "source", "reference",
                                    "link", "wrong-version", "inline", "target"])
def test_negative_guards(staged, change):
    directory = bundle(staged)
    svg = directory / "plantuml/overview.svg"
    intro = staged / diagrams.INTRO
    if change == "missing":
        svg.unlink()
    elif change == "extra":
        (directory / "unexpected.svg").write_text("<svg/>")
    elif change == "modified":
        svg.write_bytes(svg.read_bytes() + b"\n")
    elif change == "manifest":
        p = directory / "manifest.json"
        record = json.loads(p.read_text())
        record["generated_artifacts"][0]["sha256"] = "0" * 64
        p.write_text(json.dumps(record))
    elif change == "source":
        p = directory / "SOURCE.json"
        record = json.loads(p.read_text())
        record["manifest_sha256"] = "0" * 64
        p.write_text(json.dumps(record))
    elif change == "reference":
        p = staged / diagrams.REFERENCE
        p.write_bytes(p.read_bytes() + b"\n")
    elif change == "link":
        intro.write_text(intro.read_text().replace("plantuml/overview.svg", "plantuml/no.svg"))
    elif change == "wrong-version":
        intro.write_text(intro.read_text().replace("/v2.1.0/plantuml/overview", "/v0.0.0/plantuml/overview"))
    elif change == "inline":
        intro.write_text(intro.read_text()+'\n<img src="src/images/HRI_metadata_V2.1.png">')
    elif change == "target":
        intro.write_text(intro.read_text().replace('target="_blank"', 'target="_self"', 1))
    with pytest.raises(ValueError):
        diagrams.check(staged)


def test_failed_import_leaves_existing_bundle_unchanged(staged, tmp_path):
    original = bundle(staged)
    source = tmp_path / "release"
    shutil.copytree(original, source)
    record = json.loads((source / "SOURCE.json").read_text())
    p = source / "manifest.json"
    manifest = json.loads(p.read_text())
    manifest["reference"]["sha256"] = "0" * 64
    p.write_text(json.dumps(manifest))
    before = {p.relative_to(original): p.read_bytes() for p in original.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="Reference checksum"):
        diagrams.import_bundle(staged, source, record["repository"], record["branch"], record["commit"])
    assert before == {p.relative_to(original): p.read_bytes() for p in original.rglob("*") if p.is_file()}


def test_wrong_release_version_rejected():
    with pytest.raises(ValueError, match="version mismatch"):
        diagrams.check(ROOT, expected_version="0.0.0")
