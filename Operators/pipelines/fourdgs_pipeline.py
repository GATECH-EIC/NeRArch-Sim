from typing import Tuple

from operators.sampling_operator import (
    FrustumCullingProjectionOperator,
    TemporalCullingOperator,
    TemporalProjectionOperator,
)
from operators.blending_operator import SortingOperator, GaussianAlphaBlendOperator
from operators.computation_operator import SphericalHarmonicsOperator
from utils.operator_graph import OperatorGraph


def build_4dgs_pipeline(dim: Tuple[int, int]):
    """Build the 4D Gaussian Splatting operator graph.

    4DGS extends 3DGS by augmenting each Gaussian with a temporal dimension
    (x, y, z, t). Rendering a target timestamp requires two additional operators
    in the Field Sampler stage:
      - Temporal Culling: filters Gaussians outside the temporal range
      - Temporal Projection: extracts standard 3D Gaussians from 4D

    All downstream operators (sorting, SH, alpha blending) are reused from
    the standard 3DGS pipeline.
    """

    B, N = dim
    G = B * N

    g = OperatorGraph()

    # Stage 1a: Temporal culling — filter 4D Gaussians by target timestamp
    temporal_cull = TemporalCullingOperator((G,), graph=g)

    # Stage 1b: Temporal projection — extract 3D Gaussians from remaining 4D
    temporal_proj = TemporalProjectionOperator((G,), graph=g)

    # Stage 1c: Frustum culling + 2D projection (standard 3DGS)
    frust_cull = FrustumCullingProjectionOperator(
        (G,), image_wh=(1280, 720), graph=g
    )

    # Stage 2: Depth sorting
    sorter = SortingOperator(dim, sort_by="depth", order="ascending", graph=g)

    # Stage 3: Spherical harmonics
    shading = SphericalHarmonicsOperator(dim, degree=4, graph=g)

    # Stage 4: Alpha blending
    blender = GaussianAlphaBlendOperator(
        dim, mode="full_blend", early_termination=True, graph=g
    )

    # Wire dependencies
    temporal_cull.add_child(temporal_proj)
    temporal_proj.add_child(frust_cull)
    frust_cull.add_child(sorter)
    frust_cull.add_child(shading)
    sorter.add_child(blender)
    shading.add_child(blender)

    return g
