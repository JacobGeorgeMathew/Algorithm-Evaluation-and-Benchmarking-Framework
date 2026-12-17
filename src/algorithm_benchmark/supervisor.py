"""Fresh worker processes, hard deadlines, checkpoint delivery and resource sampling."""

from collections.abc import Callable
import ctypes
from multiprocessing import get_context
from multiprocessing.connection import Connection
import os
import signal
import sys
from threading import Event, Timer
from time import monotonic_ns

from .execution import Receipt, bind_method, invoke_adapter
from .models.experiment import BudgetUsed, ExperimentConfig
from .models.pipeline import StageExchange, StageExecution
from .models.problem import CPM
from .models.solution import CandidateBatch
from .ports import AdapterResult

SAMPLE_NS = 20_000_000
STARTUP_LIMIT_S = 30


def _worker(channel: Connection, parent_pid: int, cpm: CPM, config: ExperimentConfig, run_id: str) -> None:
    # Ensure a lost Linux supervisor cannot leave a running benchmark behind.
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent_pid:
            return
    os.setsid()
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ[key] = "1"
    from .catalog import local_catalog

    try:
        catalog = local_catalog()
        adapter, parameters, engine_versions = bind_method(catalog, config)
        channel.send(("ready", None))
        start = channel.recv()

        def publish(batch: CandidateBatch) -> None:
            channel.send(("checkpoint", batch))
            channel.recv()  # Charge persistence which blocks method progress.

        def submitted(number: int) -> None:
            channel.send(("submission", number))
            channel.recv()  # The supervisor authorizes and counts the dispatch.

        def stage_event(record: StageExecution | StageExchange) -> None:
            channel.send(("stage", record))
            channel.recv()

        receipt = invoke_adapter(
            catalog, config, cpm, adapter, parameters, run_id, start,
            engine_versions,
            publish=publish if config.pipeline is not None or (config.controls and config.controls.record_checkpoints) else None,
            submitted=submitted if config.wall_limit_ns is not None else None,
            stage_event=stage_event if config.pipeline is not None else None,
        )
        channel.send(("terminal", (receipt.result, receipt.usage)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        channel.close()


def _peak_sample(pid: int, psutil) -> int | None:
    if psutil is None:
        return None
    try:
        root = psutil.Process(pid)
        total = root.memory_info().rss
        for process in root.children(recursive=True):
            try:
                total += process.memory_info().rss
            except psutil.NoSuchProcess:
                continue
        return total
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def supervise(
    cpm: CPM, config: ExperimentConfig, run_id: str, persist_checkpoint: Callable[[CandidateBatch], None],
    persist_stage: Callable[[StageExecution | StageExchange], None] | None = None,
) -> Receipt:
    try:
        import psutil
    except ImportError:
        psutil = None
    context = get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_worker, args=(child, os.getpid(), cpm, config, run_id))
    launch = monotonic_ns()
    start = None
    received = None
    timer = None
    timed_out = Event()
    stop_stamp = None
    evaluations = 0
    checkpoint_ns = 0
    peak_rss = None
    samples = 0
    description = None

    def stop() -> None:
        nonlocal stop_stamp
        try:
            if process.pid is not None:
                if start is None:
                    process.kill()
                else:
                    os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        finally:
            stop_stamp = stop_stamp or monotonic_ns()

    def expire() -> None:
        timed_out.set()
        stop()

    try:
        process.start()
        child.close()
        if not parent.poll(STARTUP_LIMIT_S):
            description = "Worker exceeded its startup allowance"
        else:
            message, _ = parent.recv()
            if message != "ready":
                raise RuntimeError("Worker did not send its readiness handshake")
            start = monotonic_ns()
            deadline = None if config.wall_limit_ns is None else start + config.wall_limit_ns
            if deadline is not None:
                timer = Timer(max(0, deadline - monotonic_ns()) / 1e9, expire)
                timer.start()
            parent.send(start)
            sample_at = start
            while True:
                now = monotonic_ns()
                if now >= sample_at:
                    rss = _peak_sample(process.pid, psutil)
                    if rss is not None:
                        peak_rss = max(peak_rss or 0, rss)
                        samples += 1
                    sample_at = now + SAMPLE_NS
                if not parent.poll(max(0, sample_at - monotonic_ns()) / 1e9):
                    if not process.is_alive():
                        break
                    continue
                kind, payload = parent.recv()
                if kind == "terminal":
                    received = payload
                    break
                if kind == "submission":
                    if timed_out.is_set() or (deadline is not None and monotonic_ns() >= deadline):
                        expire()
                        break
                    if payload != evaluations + 1 or payload > config.budget.limit:
                        raise RuntimeError("Invalid worker objective submission sequence")
                    evaluations = payload
                elif kind == "checkpoint":
                    if config.wall_limit_ns is None or all(
                        group.checkpoint.elapsed_ns <= config.wall_limit_ns for group in payload.sets
                    ):
                        checkpoint_start = monotonic_ns()
                        persist_checkpoint(payload)
                        checkpoint_ns += monotonic_ns() - checkpoint_start
                elif kind == "stage" and persist_stage is not None:
                    persist_stage(payload)
                else:
                    raise RuntimeError(f"Unexpected worker event {kind}")
                if not timed_out.is_set():
                    parent.send(None)
    except (EOFError, BrokenPipeError):
        description = "Worker connection closed before a terminal result"
    except Exception as exc:
        description = str(exc) or type(exc).__name__
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        parent.close()
        child.close()
        if process.pid is not None:
            if received is not None:
                process.join(timeout=0.2)
            if process.is_alive():
                stop()
            process.join()

    diagnostics = {
        "worker_startup_ns": None if start is None else start - launch,
        "sampled_peak_rss_bytes": peak_rss, "rss_sample_count": samples, "rss_sample_interval_ns": SAMPLE_NS,
        "checkpoint_storage_ns": checkpoint_ns, "worker_exitcode": process.exitcode,
        "hard_deadline_stop": timed_out.is_set(),
    }
    if received is not None:
        result, measured = received
        return Receipt(result.model_copy(update={"diagnostics": {**result.diagnostics, **diagnostics}}), measured)

    reason = "time_limit" if timed_out.is_set() else "error"
    details = "Supervisor enforced the wall deadline" if timed_out.is_set() else (
        description or f"Worker exited before returning a result (exit {process.exitcode})"
    )
    wall = None if start is None else max(0, (stop_stamp or monotonic_ns()) - start)
    if config.wall_limit_ns is not None and wall is not None:
        diagnostics["wall_budget_overrun_ns"] = max(0, wall - config.wall_limit_ns)
    measured = BudgetUsed(
        wall_time_ns=wall,
        objective_evaluations=evaluations if config.budget.axis == "objective_evaluations" and config.wall_limit_ns is not None else None,
    )
    return Receipt(AdapterResult(termination_reason=reason, details=details, diagnostics=diagnostics), measured)
