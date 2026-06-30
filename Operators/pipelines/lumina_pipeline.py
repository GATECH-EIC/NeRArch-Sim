from typing import Tuple

from operators.sampling_operator import FrustumCullingProjectionOperator
from operators.blending_operator import SortingOperator, GaussianAlphaBlendOperator
from operators.computation_operator import SphericalHarmonicsOperator
from utils.operator_graph import OperatorGraph


def build_lumina_pipeline(dim: Tuple[int, int]):
    """Build the Lumina operator graph.

    Lumina extends the standard 3DGS pipeline with two concurrent paths:
    (1) Speculative sorting (S2) that reuses sorting results across N frames,
    (2) Radiance caching (RC) that skips color integration for cache-hit pixels.

    The operator graph captures one frame of the rendering pipeline:
      Frustum Culling -> Sorting -> SH Recompute -> Initial Rasterization
        -> Cache Lookup -> [cache miss] Full Rasterization -> Cache Update
    """

    B, N = dim
    G = B * N

    g = OperatorGraph()

    # Stage 1: Frustum culling + projection (SAMPLING)
    frust_cull = FrustumCullingProjectionOperator(
        (G,), image_wh=(1280, 720), graph=g
    )

    # Stage 2: Depth sorting (reused across N=6 frames via S2)
    sorter = SortingOperator(dim, sort_by="depth", order="ascending", graph=g)

    # Stage 3: Spherical harmonics recompute (per-frame, view-dependent)
    sh_recompute = SphericalHarmonicsOperator(dim, degree=4, graph=g)

    # Stage 4: Initial rasterization (NRU frontend — alpha computation)
    # Identifies first k=5 significant Gaussians per pixel
    initial_raster = GaussianAlphaBlendOperator(
        dim, mode="alpha_only", early_termination=True, graph=g
    )

    # Stage 5: Radiance cache lookup (LuminCache)
    # ~55% of pixels hit the cache and skip full color integration
    cache_lookup = GaussianAlphaBlendOperator(
        dim, mode="cache_lookup", graph=g
    )

    # Stage 6: Full rasterization for cache-miss pixels (NRU backend)
    full_raster = GaussianAlphaBlendOperator(
        dim, mode="full_blend", early_termination=True, graph=g
    )

    # Wire dependencies
    frust_cull.add_child(sorter)
    frust_cull.add_child(sh_recompute)
    sorter.add_child(initial_raster)
    sh_recompute.add_child(initial_raster)
    initial_raster.add_child(cache_lookup)
    cache_lookup.add_child(full_raster)

    return g
