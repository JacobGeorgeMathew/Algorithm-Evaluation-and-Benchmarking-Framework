"""Independent solution audit for persisted attempts."""

from uuid import uuid4

from pydantic import ValidationError

from .models.solution import SolutionAudit, ValidationResult
from .registry import Catalog
from .serialization import canonical_json, decode_model, load_json
from .storage.artifacts import ArtifactStore
from .storage.repository import Repository


def score_candidate(catalog, cpm, profile, artifacts, solution) -> ValidationResult:
    values = (
        load_json(artifacts.read(solution.decisions.artifact))
        if solution.decisions.kind == "artifact" else solution.decisions.value
    )
    schema = catalog.decision_schemas.get(cpm.problem_definition.decision_schema_ref)
    try:
        decisions = decode_model(schema, canonical_json(values))
    except ValidationError:
        return ValidationResult(feasibility="unknown", evidence="Decision payload does not match its registered schema")
    evaluator = catalog.evaluators.get(profile.evaluator_ref)
    return evaluator.validate_and_score(cpm, decisions, profile)


def audit_attempt(catalog: Catalog, repository: Repository, artifacts: ArtifactStore, run_id: str) -> None:
    run = repository.load_attempt(run_id)
    if run.audit_state == "complete":
        return
    assessment_id = f"{run_id}-audit-{uuid4().hex}" if run.audit_state == "error" else f"{run_id}-audit-1"
    config = repository.load_config(run.experiment_id)
    audits = []
    try:
        profile = catalog.evaluation_profiles.get(config.evaluation_profile_ref)
        cpm = catalog.resolve(config.instance_ref)
        for solution in repository.load_csm(run_id).candidates:
            result = score_candidate(catalog, cpm, profile, artifacts, solution)
            audits.append(SolutionAudit(
                assessment_id=assessment_id, solution_id=solution.solution_id,
                evaluation_profile_ref=profile.ref, result=result,
            ))
        repository.save_assessment(run_id, assessment_id, profile.ref, tuple(audits))
    except Exception as exc:
        repository.save_assessment(
            run_id, assessment_id, config.evaluation_profile_ref, error=str(exc) or type(exc).__name__,
        )
        raise
