"""Verify materialized publication bundles and independently re-audit frozen solutions."""

from pathlib import Path, PurePosixPath
from typing import Literal

from .errors import BenchmarkError
from .evaluation import score_candidate
from .models.common import ArtifactRef, Model, Ref
from .models.experiment import Attempt, EnvironmentManifest, EvaluationProfile, ExperimentConfig, RunEvent
from .models.method import AlgorithmVersion, PipelineVersion
from .models.pipeline import StageExchange, StageExecution
from .models.problem import CPM
from .models.solution import CSM
from .registry import Catalog
from .serialization import canonical_json, decode_model, load_json, read_model, sha256_json
from .storage.artifacts import ArtifactStore, verify_file

MANIFEST = "manifest.json"


class PublicationManifest(Model):
    schema_version: Literal["publication-bundle/1.0"] = "publication-bundle/1.0"
    report_id: str
    files: dict[str, ArtifactRef]


def bundle_path(root: Path, name: str) -> Path:
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name or path.as_posix() != name:
        raise BenchmarkError(f"Invalid bundle path: {name}")
    local = root.joinpath(*path.parts)
    if not local.resolve().is_relative_to(root.resolve()):
        raise BenchmarkError(f"Bundle path leaves its directory: {name}")
    return local


def array_record(value, label: str) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise BenchmarkError(f"Expected an array of {label} objects")
    return value


def snapshot_artifacts(snapshots: list[dict]) -> dict[str, ArtifactRef]:
    entries = {}
    for snapshot in snapshots:
        for item in array_record(snapshot.get("artifact_manifest"), "artifact manifest"):
            reference = ArtifactRef.model_validate({key: item.get(key) for key in ("sha256", "size_bytes", "media_type")})
            relative = ArtifactStore.relative_path(reference).as_posix()
            if item.get("path") != relative:
                raise BenchmarkError("Snapshot artifact path disagrees with its digest")
            file = f"artifacts/{relative}"
            prior = entries.setdefault(file, reference)
            if prior.size_bytes != reference.size_bytes:
                raise BenchmarkError("Snapshot declares inconsistent sizes for an artifact")
    return entries


def snapshot_cpm(snapshot: dict) -> CPM:
    definitions = snapshot["definitions"]
    return decode_model(CPM, canonical_json({
        "schema_version": "1.0", "problem_class": definitions["problem_class"],
        "problem_definition": definitions["problem_definition"], "instance": definitions["benchmark_instance"],
    }))


def verify_snapshots(snapshots: list[dict], store: ArtifactStore, *, catalog: Catalog | None = None) -> dict:
    """Check frozen identities and ledgers and optionally recompute each stored assessment."""
    verified = audits = 0
    experiment_ids = set()
    for raw in snapshots:
        try:
            body = {key: value for key, value in raw.items() if key != "snapshot_sha256"}
            if raw.get("schema_version") != "1.0" or sha256_json(body) != raw.get("snapshot_sha256"):
                raise BenchmarkError("Snapshot version or checksum mismatch")
            config = decode_model(ExperimentConfig, canonical_json(raw["configuration"]))
            if (
                config.config_sha256 != raw["config_sha256"] or config.experiment_id != f"exp-{config.config_sha256}"
                or raw.get("hashing_profile") != config.hashing_profile or config.experiment_id in experiment_ids
            ):
                raise BenchmarkError("Snapshot configuration identity or checksum mismatch")
            experiment_ids.add(config.experiment_id)
            cpm = snapshot_cpm(raw)
            if cpm.instance.ref != config.instance_ref:
                raise BenchmarkError("Snapshot CPM does not match its configuration")
            definitions = raw["definitions"]
            for field, expected in (
                ("campaign", config.campaign_ref), ("suite", config.suite_ref), ("track", config.track_ref),
                ("metric_profile", config.metric_profile_ref), ("execution_profile", config.execution_profile_ref),
            ):
                if Ref(id=definitions[field]["id"], version=definitions[field]["version"]) != expected:
                    raise BenchmarkError(f"Frozen {field} reference does not match the trial")
            method = decode_model(
                PipelineVersion if config.pipeline else AlgorithmVersion, canonical_json(definitions[config.method.kind]),
            )
            if (method.id, method.version) != (config.method.id, config.method.version) or (config.pipeline and config.pipeline != method):
                raise BenchmarkError("Frozen method does not match the trial")
            if config.pipeline:
                stage_refs = {decode_model(AlgorithmVersion, canonical_json(item)).ref for item in definitions["stage_algorithms"]}
                if stage_refs != {stage.algorithm_ref for stage in config.pipeline.stages}:
                    raise BenchmarkError("Frozen pipeline stage versions are incomplete")
            profile = decode_model(EvaluationProfile, canonical_json(definitions["evaluation_profile"]))
            if profile.ref != config.evaluation_profile_ref or profile.evaluator_ref != cpm.problem_definition.evaluator_ref:
                raise BenchmarkError("Snapshot audit profile does not match its formulation")
            if catalog is not None and profile != catalog.evaluation_profiles.get(profile.ref):
                raise BenchmarkError("Installed audit profile differs from the frozen version")
            attempt_ids = set()
            references = {cpm.instance.input.artifact} if cpm.instance.input.kind == "artifact" else set()
            for index, bundle in enumerate(array_record(raw["attempts"], "attempt"), 1):
                attempt = decode_model(Attempt, canonical_json(bundle["attempt"]))
                environment = decode_model(EnvironmentManifest, canonical_json(bundle["environment"]))
                if (
                    attempt.experiment_id != config.experiment_id or attempt.attempt != index
                    or attempt.run_id in attempt_ids or (index > 1 and attempt.retry_of not in attempt_ids)
                    or attempt.environment_manifest_ref != environment.ref
                ):
                    raise BenchmarkError("Attempt identity or lineage does not match the snapshot")
                attempt_ids.add(attempt.run_id)
                previous_time = 0
                for ordinal, event in enumerate(array_record(bundle["events"], "run event")):
                    typed = decode_model(RunEvent, canonical_json(event))
                    if typed.run_id != attempt.run_id or typed.seq != ordinal or typed.elapsed_ns < previous_time:
                        raise BenchmarkError("Snapshot contains an invalid run-event ledger")
                    previous_time = typed.elapsed_ns
                csm = decode_model(CSM, canonical_json(bundle["csm"]))
                if csm.run_id != attempt.run_id:
                    raise BenchmarkError("Snapshot CSM belongs to another run")
                candidates = {solution.solution_id: solution for solution in csm.candidates}
                if config.pipeline:
                    _verify_stages(bundle, attempt, candidates, config.pipeline)
                for solution in candidates.values():
                    if (
                        (solution.class_ref, solution.definition_ref, solution.instance_ref, solution.decision_schema_ref)
                        != (cpm.problem_class.ref, cpm.problem_definition.ref, cpm.instance.ref, cpm.problem_definition.decision_schema_ref)
                    ):
                        raise BenchmarkError("Snapshot decision references disagree with its CPM")
                    if solution.decisions.kind == "artifact":
                        references.add(solution.decisions.artifact)
                if attempt.audit_state == "complete" and set(candidates) != {audit.solution_id for audit in csm.audits}:
                    raise BenchmarkError("Complete assessment is missing a candidate audit")
                for audit in csm.audits:
                    if audit.evaluation_profile_ref != profile.ref:
                        raise BenchmarkError("Candidate audit uses a different evaluation profile")
                    if catalog is not None:
                        recomputed = score_candidate(catalog, cpm, profile, store, candidates[audit.solution_id])
                        if recomputed != audit.result:
                            raise BenchmarkError(f"Independent audit differs for {audit.solution_id}")
                        audits += 1
            declared_refs = {
                ArtifactRef.model_validate({key: item[key] for key in ("sha256", "size_bytes", "media_type")})
                for item in array_record(raw["artifact_manifest"], "artifact manifest")
            }
            if declared_refs != references:
                raise BenchmarkError("Snapshot manifest disagrees with referenced artifacts")
            verified += 1
        except (KeyError, TypeError, AttributeError) as exc:
            raise BenchmarkError(f"Malformed publication snapshot: {exc}") from exc
    entries = snapshot_artifacts(snapshots)
    for reference in entries.values():
        store.verify(reference)
    return {"verified_snapshots": verified, "verified_blobs": len(entries), "recomputed_audits": audits}


def _verify_stages(bundle: dict, attempt: Attempt, candidates: dict, pipeline: PipelineVersion) -> None:
    stages = {}
    configured = {stage.id: stage.algorithm_ref for stage in pipeline.stages}
    for ordinal, item in enumerate(array_record(bundle["stages"], "stage invocation"), 1):
        stage = decode_model(StageExecution, canonical_json(item))
        if (
            stage.run_id != attempt.run_id or stage.ordinal != ordinal or stage.execution_id in stages
            or configured.get(stage.stage_id) != stage.algorithm_ref or (stage.parent_id and stage.parent_id not in stages)
            or (stage.output_solution_id and (
                stage.output_solution_id not in candidates
                or candidates[stage.output_solution_id].stage_execution_id != stage.execution_id
            ))
        ):
            raise BenchmarkError("Snapshot pipeline contains an invalid stage invocation")
        stages[stage.execution_id] = stage
    for raw in array_record(bundle["exchanges"], "stage exchange"):
        exchange = decode_model(StageExchange, canonical_json(raw))
        if (
            exchange.run_id != attempt.run_id or exchange.payload_sha256 != sha256_json(exchange.payload)
            or exchange.source_stage_execution_id not in stages or exchange.target_stage_execution_id not in stages
            or exchange.source_solution_id not in candidates
            or candidates[exchange.source_solution_id].stage_execution_id != exchange.source_stage_execution_id
        ):
            raise BenchmarkError("Snapshot pipeline contains an invalid stage exchange")


def read_bundle(source: Path) -> tuple[PublicationManifest, dict, list[dict], ArtifactStore]:
    manifest = read_model(PublicationManifest, source / MANIFEST)
    required = {"analysis.json", "inputs.json", "campaign.json", "index.html", "report.pdf"}
    if not required <= manifest.files.keys() or MANIFEST in manifest.files:
        raise BenchmarkError("Incomplete publication bundle manifest")
    for name, reference in manifest.files.items():
        verify_file(bundle_path(source, name), reference)
    document = load_json((source / "analysis.json").read_bytes())
    snapshots = array_record(load_json((source / "inputs.json").read_bytes()), "trial snapshot")
    if not isinstance(document, dict) or not isinstance(document.get("metadata"), dict) or "analysis" not in document:
        raise BenchmarkError("Invalid publication analysis envelope")
    metadata = document["metadata"]
    expected = sha256_json({
        "document": metadata, "artifacts": {name: ref.model_dump(mode="json") for name, ref in manifest.files.items()},
    })
    if manifest.report_id != f"comparison-{expected}" or metadata.get("input_sha256") != sha256_json(snapshots):
        raise BenchmarkError("Publication report identity or frozen input checksum mismatch")
    for name, reference in snapshot_artifacts(snapshots).items():
        if manifest.files.get(name) != reference:
            raise BenchmarkError(f"Publication bundle omits a decision or instance blob: {name}")
    return manifest, document, snapshots, ArtifactStore(source / "artifacts")
