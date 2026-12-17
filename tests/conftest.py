from pathlib import Path

import pytest

from algorithm_benchmark.cli import _environment
from algorithm_benchmark.fixture import fixture_catalog
from algorithm_benchmark.models.experiment import Campaign
from algorithm_benchmark.planning import Planner
from algorithm_benchmark.serialization import read_model
from algorithm_benchmark.storage.artifacts import ArtifactStore
from algorithm_benchmark.storage.database import Database
from algorithm_benchmark.storage.repository import Repository

CAMPAIGN_PATH = Path(__file__).resolve().parents[1] / "examples" / "fixture_campaign.json"


@pytest.fixture
def campaign():
    return read_model(Campaign, CAMPAIGN_PATH)


@pytest.fixture
def catalog():
    return fixture_catalog()


@pytest.fixture
def plan(campaign, catalog):
    return Planner(catalog).compile(campaign)


@pytest.fixture
def configured_store(tmp_path, campaign):
    database = Database(tmp_path / "study.sqlite3")
    database.migrate()
    artifacts = ArtifactStore(tmp_path / "artifacts")
    catalog = fixture_catalog(artifacts)
    planner = Planner(catalog)
    plan = planner.compile(campaign)
    repository = Repository(database, artifacts)
    planner.persist(plan, repository)
    try:
        yield database, artifacts, catalog, repository, plan
    finally:
        database.close()


@pytest.fixture
def environment():
    return _environment()
