"""Check saved directory exports and publish matching POX artifacts.

The parser itself only needs its captured inputs. This separate verification
step runs against a working tree before a saved export is reused for proofs.
"""

from hashlib import sha512
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .semantic.ASTProvenance import BYTE_HASH_KEY, content_fingerprints, matches_embedded_digest
from .semantic.CPCInventory import VERSION as INVENTORY_VERSION


def verify_sources(payload: bytes, inputs: Path, cwd: Path) -> None:
    """Reject stale or incomplete combined exports, including resolved imports.

    Resolve provenance relative to the original export directory, regardless
    of where the AST itself was saved.
    """
    doc = json.loads(payload)
    if not isinstance(doc, dict) or doc.get("kind") != "SemanticSystem":
        raise ValueError("Expected a combined semantic AST")
    marker = doc.get("semantic_validate")
    if not isinstance(marker, dict) or marker.get("status") != "PASSED":
        raise ValueError("Semantic validation did not pass")
    if not matches_embedded_digest(payload, marker.get(BYTE_HASH_KEY)):
        raise ValueError("Invalid embedded AST byte digest")
    if any(marker.get(k) != v for k, v in content_fingerprints(doc).items()):
        raise ValueError("Invalid semantic content fingerprint")
    if doc.get("source_inventory_version") != INVENTORY_VERSION or not doc.get("source_inventory"):
        raise ValueError("Missing or incompatible occurrence inventory")

    records = doc.get("provenance", {}).get("sources")
    nodes = doc.get("compilationUnit", {}).get("fileNodes")
    if not isinstance(records, list) or not records or not isinstance(nodes, dict):
        raise ValueError("Missing source provenance or compilation unit")
    paths = set()
    for record in records:
        name = record.get("path") if isinstance(record, dict) else None
        if not isinstance(name, str) or name not in nodes or Path(name).is_absolute():
            raise ValueError(f"Invalid source path: {name}")
        source = (cwd / name).resolve()
        if source in paths:
            raise ValueError(f"Duplicate source: {name}")
        paths.add(source)
        if not source.is_file() or sha512(source.read_bytes()).hexdigest() != record.get("sha512"):
            raise ValueError(f"Missing or changed source: {name}")
    if len(paths) != len(nodes):
        raise ValueError("Source provenance does not cover all compilation units")
    entries = {p.resolve() for p in inputs.rglob("*.gasd") if p.is_file()}
    if not entries:
        raise ValueError(f"No GASD sources under {inputs}")
    missing = entries - paths
    if missing:
        raise ValueError(f"Unrecorded source: {min(missing)}")


def _pox(cwd, *args):
    result = subprocess.run(["pox", *args], cwd=cwd, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout or f"POX failed with exit {result.returncode}")
    return result.stdout


def build_verified_pair(artifact: Path, inputs: Path, cwd: Path, output: Path) -> None:
    """Publish a dedicated POT/Lean directory only after verification succeeds."""
    payload = artifact.read_bytes()
    verify_sources(payload, inputs, cwd)
    output = output.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        stage = Path(scratch)
        snapshot = stage / "input.json"
        snapshot.write_bytes(payload)
        pair = stage / "pair"
        pair.mkdir()
        pot, lean = pair / "pot.json", pair / "lean_pos.lean"
        _pox(cwd, "--pot-output", pot, snapshot)
        if not all(p.is_file() and p.stat().st_size for p in (pot, lean)):
            raise RuntimeError("POX did not generate both proof artifacts")
        if json.loads(pot.read_bytes()).get("coverage", {}).get("complete") is not True:
            raise RuntimeError("Incomplete proof extraction")
        if json.loads(_pox(cwd, "--verify-pair", snapshot, pot, lean)).get("status") != "PASSED":
            raise RuntimeError("Proof pair verification failed")
        if artifact.read_bytes() != payload or snapshot.read_bytes() != payload:
            raise ValueError("AST changed during proof extraction")
        verify_sources(payload, inputs, cwd)

        # Swapping a dedicated directory prevents mixing files from two runs.
        previous = stage / "previous"
        if output.exists():
            if output.is_symlink() or any(p.name not in {pot.name, lean.name} or not p.is_file()
                                          for p in output.iterdir()):
                raise ValueError(f"Expected a dedicated proof directory: {output}")
            output.rename(previous)
        try:
            pair.rename(output)
        except OSError:
            if previous.exists():
                previous.rename(output)
            raise
