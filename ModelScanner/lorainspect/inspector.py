"""Inspect one file."""

from . import metadata as md
from . import triggers, weight_analysis
from .safetensors_reader import read_header


def inspect_file(path, known=(), sidecars=True, weights=False, stats=False):
    result = {
        "file": str(path), "status": "OK", "kind": None, "family": None,
        "family_evidence": None, "components": {}, "metadata": {},
        "triggers": [], "candidates": [], "tags": {}, "warnings": [],
    }
    try:
        metadata, tensors, offset = read_header(path)
        result["metadata"] = metadata
        result["kind"] = md.classify(tensors)
        if result["kind"] != "lora":
            return result

        result["family"], result["family_evidence"] = md.detect_family(
            metadata, tensors)
        result["components"] = md.component_counts(tensors)
        result["tags"] = dict(md.parse_tag_frequency(metadata).most_common())

        found = triggers.documented_in_metadata(metadata)
        if sidecars:
            extra, warnings = triggers.documented_in_sidecars(path)
            found += extra
            result["warnings"] += warnings
        result["triggers"] = found
        result["candidates"] = triggers.candidates_from_datasets(
            metadata, [*known, *(t["phrase"] for t in found)])

        if weights or stats:
            result["weights"] = weight_analysis.analyze(
                path, tensors, offset, stats)
            result["warnings"] += result["weights"]["warnings"]

        if not metadata:
            result["warnings"].append("No metadata found in file.")
    except Exception as exc:  # one bad file must not stop a batch
        result["status"] = "ERROR"
        result["warnings"].append(str(exc) or type(exc).__name__)
    return result
