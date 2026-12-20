"""Build a native review-only uncertainty map from a bound Gaussian scene.

The map expands only the scene's measured depth-edge flags to the exact
source pixel grid. It does not infer hidden geometry, text, faces or approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_uncertainty(scene_bytes: bytes):
    scene = json.loads(scene_bytes)
    lineage = scene.get("reconstructionLineage")
    if (scene.get("schema") != "mg4k-gaussian-visible-v1"
            or scene.get("status") != "REVIEW_ONLY"
            or scene.get("handoffEligible") is not False
            or not isinstance(lineage, dict)
            or lineage.get("schema") != "mg4k-reconstruction-lineage-v1"):
        raise ValueError("RECONSTRUCTION_UNCERTAINTY_SCENE_HOLD")
    width, height = scene.get("sourceSize", [None, None])
    grid_width, grid_height = scene.get("width"), scene.get("height")
    if (not all(type(v) is int and v > 0 for v in (width, height, grid_width, grid_height))
            or width * height > 50_000_000):
        raise ValueError("RECONSTRUCTION_UNCERTAINTY_GRID_HOLD")
    splats = scene.get("splats")
    if not isinstance(splats, list) or len(splats) != grid_width * grid_height:
        raise ValueError("RECONSTRUCTION_UNCERTAINTY_SPLATS_HOLD")
    edges = np.zeros((grid_height, grid_width), dtype=np.uint8)
    occupied = np.zeros(grid_width * grid_height, dtype=np.uint8)
    for splat in splats:
        pixel = splat.get("sourcePixel") if isinstance(splat, dict) else None
        if (not isinstance(pixel, list) or len(pixel) != 2
                or not all(type(v) is int for v in pixel)):
            raise ValueError("RECONSTRUCTION_UNCERTAINTY_SPLATS_HOLD")
        x, y = pixel
        index = y * grid_width + x
        if x < 0 or x >= grid_width or y < 0 or y >= grid_height or occupied[index]:
            raise ValueError("RECONSTRUCTION_UNCERTAINTY_SPLATS_HOLD")
        if type(splat.get("depthEdge")) is not bool:
            raise ValueError("RECONSTRUCTION_UNCERTAINTY_SPLATS_HOLD")
        occupied[index] = 1
        edges[y, x] = 255 if splat["depthEdge"] else 0
    columns = ((2 * np.arange(width, dtype=np.int64) + 1) * grid_width // (2 * width)).astype(np.int32)
    rows = ((2 * np.arange(height, dtype=np.int64) + 1) * grid_height // (2 * height)).astype(np.int32)
    uncertainty = edges[rows[:, None], columns[None, :]]
    data = uncertainty.tobytes()
    receipt = {
        "schema": "mg4k-reconstruction-uncertainty-v1",
        "status": "REVIEW_ONLY_UNVERIFIED",
        "handoffEligible": False,
        "semanticProtectionVerified": False,
        "hiddenGeometryVerified": False,
        "method": "NEAREST_SOURCE_CELL_DEPTH_EDGE_V1",
        "sceneSha": sha(scene_bytes),
        "sourceSha": scene.get("sourceSha"),
        "reconstructionLineageSha": lineage.get("receiptSha"),
        "inputApproval": scene.get("inputApproval"),
        "width": width,
        "height": height,
        "gridWidth": grid_width,
        "gridHeight": grid_height,
        "uncertaintySha": sha(data),
        "uncertainPixels": int(np.count_nonzero(uncertainty)),
        "limitation": "Expanded measured depth-edge flags only. No text/face completeness, physical occlusion, hidden surface, optics or approval claim.",
    }
    return uncertainty, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--output-prefix", required=True)
    args = parser.parse_args()
    scene_bytes = Path(args.scene).read_bytes()
    uncertainty, receipt = build_uncertainty(scene_bytes)
    Path(args.output_prefix + ".uncertainty.bin").write_bytes(uncertainty.tobytes())
    Path(args.output_prefix + ".uncertainty.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
