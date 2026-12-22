"""Composition root for the bundled fixture and comparison tracks."""

from .ablation import register_hybrids
from .fixture import fixture_catalog
from .models.experiment import ExecutionProfile
from .ports import ArtifactReader
from .registry import Catalog
from .tracks.numerical import register_numerical
from .tracks.panel.algorithms import register_panel
from .tracks.panel.journal import register_journal
from .tracks.spatial import register_spatial


def local_catalog(artifacts: ArtifactReader | None = None) -> Catalog:
    catalog = fixture_catalog(artifacts)
    register_numerical(catalog)
    register_spatial(catalog)
    register_hybrids(catalog)
    register_panel(catalog)
    register_journal(catalog)
    catalog.execution_profiles.register(ExecutionProfile(id="local-sequential", version="1", workers=1, threads=1))
    return catalog
