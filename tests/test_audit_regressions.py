"""Regressions for the cycle-1 RhoFold audit findings.

Each test maps to a confirmed BUG-RHOFOLD-* finding. The tests are intentionally
small and use local fixture scripts so job and validation checks do not require
the RhoFold model or a GPU.
"""

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
for path in (SCRIPTS, SRC):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _wait_for_terminal(manager, job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = manager.get_job_status(job_id)
        if status.get("status") in {"completed", "failed", "cancelled"}:
            return status
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not reach a terminal state")


def _write_cli_fixture(path: Path):
    path.write_text(
        textwrap.dedent(
            """
            import argparse
            import json
            from pathlib import Path

            parser = argparse.ArgumentParser()
            parser.add_argument("--input", required=True)
            parser.add_argument("--output", required=True)
            parser.add_argument("--relax-steps", type=int, default=1000)
            parser.add_argument("--export-csv", action="store_true")
            args = parser.parse_args()
            out = Path(args.output)
            out.mkdir(parents=True, exist_ok=True)
            (out / "result.txt").write_text(
                json.dumps(vars(args), sort_keys=True), encoding="utf-8"
            )
            """
        ),
        encoding="utf-8",
    )


def _write_sleep_fixture(path: Path):
    path.write_text(
        textwrap.dedent(
            """
            import argparse
            import time

            parser = argparse.ArgumentParser()
            parser.add_argument("--sleep", type=float, required=True)
            parser.add_argument("--output", required=True)
            args = parser.parse_args()
            time.sleep(args.sleep)
            """
        ),
        encoding="utf-8",
    )


def test_job_manager_serializes_real_cli_contract(tmp_path):
    """BUG-RHOFOLD-003: underscores and boolean values must match argparse."""
    manager = _load_module("jobs_manager", SRC / "jobs" / "manager.py")
    script = tmp_path / "fixture_cli.py"
    output = tmp_path / "result"
    _write_cli_fixture(script)

    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {
            "input": str(tmp_path / "input.fasta"),
            "output": str(output),
            "relax_steps": 0,
            "export_csv": True,
        },
        output_dir=str(output),
        command_args=[
            "--input",
            str(tmp_path / "input.fasta"),
            "--relax-steps",
            "0",
            "--export-csv",
        ],
    )
    status = _wait_for_terminal(job_manager, submitted["job_id"])
    assert status["status"] == "completed", job_manager.get_job_log(
        submitted["job_id"], 0
    )
    assert (output / "result.txt").exists()


def test_command_builder_preserves_awkward_paths_as_single_arguments(tmp_path):
    """BUG-RHOFOLD-003: shell metacharacters must not be interpolated."""
    manager = _load_module("jobs_manager_argv", SRC / "jobs" / "manager.py")
    script = str(SCRIPTS / "rna_single_sequence_prediction.py")
    awkward = "a space;$(touch /tmp/nope)\n--leading-dash"
    argv = manager.JobManager._serialize_args(
        script,
        {
            "input": awkward,
            "device": "cpu",
            "relax_steps": 0,
            "validate_sequence": True,
        },
    )
    assert awkward in argv
    assert "--relax-steps" in argv
    assert "--relax_steps" not in argv
    assert not Path("/tmp/nope").exists()


@pytest.mark.parametrize(
    "job_id",
    [
        "../outside",
        "/absolute",
        "a/b",
        "a\\b",
        ".",
        "..",
        "",
        "cursor\u0301",
        "%2e%2e%2foutside",
    ],
)
def test_all_job_apis_reject_escaping_ids(tmp_path, job_id):
    """BUG-RHOFOLD-012: validation happens before filesystem access."""
    manager = _load_module(f"jobs_manager_ids_{abs(hash(job_id))}", SRC / "jobs" / "manager.py")
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "job.log").write_text("SENTINEL\n", encoding="utf-8")
    for result in (
        job_manager.get_job_status(job_id),
        job_manager.get_job_result(job_id),
        job_manager.get_job_log(job_id),
        job_manager.cancel_job(job_id),
    ):
        assert result["status"] == "error"
        assert "SENTINEL" not in json.dumps(result)
    assert (outside / "job.log").read_text(encoding="utf-8") == "SENTINEL\n"


def test_job_cancellation_is_terminal(tmp_path):
    """BUG-RHOFOLD-010: the worker must not overwrite cancellation."""
    manager = _load_module("jobs_manager_cancel", SRC / "jobs" / "manager.py")
    script = tmp_path / "sleep.py"
    _write_sleep_fixture(script)
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {"sleep": 30, "output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=["--sleep", "30"],
    )
    job_id = submitted["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        if job_manager.get_job_status(job_id).get("status") == "running":
            break
        time.sleep(0.05)

    assert job_manager.cancel_job(job_id)["status"] == "success"
    time.sleep(0.5)
    assert job_manager.get_job_status(job_id)["status"] == "cancelled"


def test_cancel_during_process_registration_is_not_lost(monkeypatch, tmp_path):
    """BUG-RHOFOLD-010: cancellation before Popen registration is sticky."""
    manager = _load_module("jobs_manager_registration_race", SRC / "jobs" / "manager.py")
    script = tmp_path / "sleep.py"
    _write_sleep_fixture(script)
    real_popen = manager.subprocess.Popen
    entered = __import__("threading").Event()
    release = __import__("threading").Event()

    def delayed_popen(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(manager.subprocess, "Popen", delayed_popen)
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {"sleep": 10, "output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=["--sleep", "10"],
    )
    job_id = submitted["job_id"]
    assert entered.wait(5)
    assert job_manager.get_job_status(job_id)["status"] == "running"
    assert job_manager.cancel_job(job_id)["status"] == "success"
    release.set()
    time.sleep(0.5)
    assert job_manager.get_job_status(job_id)["status"] == "cancelled"


def test_restarted_manager_can_cancel_persisted_running_job(tmp_path):
    """BUG-RHOFOLD-009: persisted running jobs remain manageable."""
    manager = _load_module("jobs_manager_restart", SRC / "jobs" / "manager.py")
    script = tmp_path / "sleep.py"
    _write_sleep_fixture(script)
    jobs_dir = tmp_path / "jobs"
    job_manager = manager.JobManager(jobs_dir, python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {"sleep": 30, "output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=["--sleep", "30"],
    )
    job_id = submitted["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        if job_manager.get_job_status(job_id).get("status") == "running":
            break
        time.sleep(0.05)

    restarted = manager.JobManager(jobs_dir, python_executable=sys.executable)
    assert restarted.get_job_status(job_id)["status"] == "running"
    assert restarted.cancel_job(job_id)["status"] == "success"
    time.sleep(0.3)
    assert restarted.get_job_status(job_id)["status"] == "cancelled"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group semantics")
def test_restarted_manager_escalates_cancel_to_sigkill(tmp_path):
    """BUG-RHOFOLD-009/010: a TERM-ignoring orphan is actually terminated."""
    manager = _load_module("jobs_manager_stubborn_orphan", SRC / "jobs" / "manager.py")
    script = tmp_path / "stubborn.py"
    script.write_text(
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: None)\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    jobs_dir = tmp_path / "jobs"
    first = manager.JobManager(jobs_dir, python_executable=sys.executable)
    submitted = first.submit_job(
        str(script),
        {"output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=[],
    )
    job_id = submitted["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        if first.get_job_status(job_id).get("status") == "running":
            break
        time.sleep(0.05)
    restarted = manager.JobManager(jobs_dir, python_executable=sys.executable)
    assert restarted.cancel_job(job_id)["status"] == "success"
    time.sleep(2.5)
    proc = first._running_jobs.get(job_id)
    if proc:
        proc.wait(timeout=2)
    assert restarted.get_job_status(job_id)["status"] == "cancelled"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group semantics")
def test_cancel_kills_descendants_when_group_leader_exits(tmp_path):
    """BUG-RHOFOLD-010: cancellation owns the whole process group."""
    manager = _load_module("jobs_manager_descendants", SRC / "jobs" / "manager.py")
    script = tmp_path / "leader.py"
    child_script = tmp_path / "child.py"
    child_pid_file = tmp_path / "child.pid"
    child_script.write_text(
        "import os, pathlib, signal, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: None)\n"
        f"pathlib.Path({str(child_pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    script.write_text(
        "import pathlib, signal, subprocess, sys, time\n"
        f"child = subprocess.Popen([sys.executable, {str(child_script)!r}])\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    jobs_dir = tmp_path / "jobs"
    first = manager.JobManager(jobs_dir, python_executable=sys.executable)
    submitted = first.submit_job(
        str(script),
        {"output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=[],
    )
    job_id = submitted["job_id"]
    deadline = time.time() + 5
    while time.time() < deadline and not child_pid_file.exists():
        time.sleep(0.05)
    assert child_pid_file.exists()
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    restarted = manager.JobManager(jobs_dir, python_executable=sys.executable)
    assert restarted.cancel_job(job_id)["status"] == "success"
    proc = first._running_jobs.get(job_id)
    if proc:
        proc.wait(timeout=4)
    deadline = time.time() + 3
    while time.time() < deadline and Path(f"/proc/{child_pid}").exists():
        time.sleep(0.05)
    assert not Path(f"/proc/{child_pid}").exists()


def test_orphaned_running_job_is_interrupted_when_process_is_gone(tmp_path):
    """BUG-RHOFOLD-009: dead persisted runners never remain running forever."""
    manager = _load_module("jobs_manager_dead_orphan", SRC / "jobs" / "manager.py")
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    job_id = "deadbeefcafe"
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir()
    (job_dir / "metadata.json").write_text(
        json.dumps(
            {
                "job_id": job_id,
                "job_name": "dead",
                "script": "unused.py",
                "args": {},
                "command_args": [],
                "output_dir": str(job_dir / "results"),
                "status": "running",
                "pid": 99999999,
                "pgid": 99999999,
                "process_start_token": "missing",
            }
        ),
        encoding="utf-8",
    )
    restarted = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    assert restarted.get_job_status(job_id)["status"] == "interrupted"


def test_job_paths_and_result_ownership_are_contained(tmp_path):
    """BUG-RHOFOLD-011/012: use the effective output and reject traversal."""
    manager = _load_module("jobs_manager_paths", SRC / "jobs" / "manager.py")
    script = tmp_path / "fixture_cli.py"
    _write_cli_fixture(script)
    output = tmp_path / "external-output"
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {
            "input": str(tmp_path / "input.fasta"),
            "output": str(output),
        },
        output_dir=str(output),
        command_args=["--input", str(tmp_path / "input.fasta")],
    )
    status = _wait_for_terminal(job_manager, submitted["job_id"])
    assert status["status"] == "completed"
    result = job_manager.get_job_result(submitted["job_id"])
    assert result["status"] == "success"
    assert result["result"]["files_created"]
    assert result["result"]["output_directory"] == str(output)

    outside = tmp_path / "outside-job"
    outside.mkdir()
    (outside / "metadata.json").write_text(
        json.dumps({"job_id": "../outside-job", "status": "completed"}),
        encoding="utf-8",
    )
    escaped = job_manager.get_job_status("../outside-job")
    assert escaped["status"] == "error"
    assert "invalid" in escaped["error"].lower()


def test_job_output_none_uses_job_results_directory(tmp_path):
    """BUG-RHOFOLD-011: null output is equivalent to an omitted output."""
    manager = _load_module("jobs_manager_none_output", SRC / "jobs" / "manager.py")
    script = tmp_path / "fixture_cli.py"
    _write_cli_fixture(script)
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    submitted = job_manager.submit_job(
        str(script),
        {"input": str(tmp_path / "input.fasta"), "output": None},
        output_dir=None,
        command_args=["--input", str(tmp_path / "input.fasta")],
    )
    job_id = submitted["job_id"]
    status = _wait_for_terminal(job_manager, job_id)
    assert status["status"] == "completed"
    expected = tmp_path / "jobs" / job_id / "results"
    assert status["output_dir"] == str(expected)
    result = job_manager.get_job_result(job_id)
    assert result["status"] == "success"
    assert result["result"]["output_directory"] == str(expected)
    assert result["result"]["files_created"]


def test_symlinked_job_directory_is_rejected(tmp_path):
    """BUG-RHOFOLD-012: symlinked job directories cannot escape the root."""
    manager = _load_module("jobs_manager_symlink", SRC / "jobs" / "manager.py")
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "metadata.json").write_text(
        json.dumps({"job_id": "abcdef12", "status": "completed"}),
        encoding="utf-8",
    )
    (jobs / "abcdef12").symlink_to(outside, target_is_directory=True)
    job_manager = manager.JobManager(jobs, python_executable=sys.executable)
    assert job_manager.get_job_status("abcdef12")["status"] == "error"


def test_job_log_reports_file_and_returned_line_counts(tmp_path):
    """BUG-RHOFOLD-020: total_lines is the full log size."""
    manager = _load_module("jobs_manager_log_tail", SRC / "jobs" / "manager.py")
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    log_file = tmp_path / "jobs" / "tail-job" / "job.log"
    log_file.parent.mkdir(parents=True)
    log_file.write_text("".join(f"line {i}\n" for i in range(100)), encoding="utf-8")
    result = job_manager.get_job_log("tail-job", 50)
    assert result["total_lines"] == 100
    assert result["returned_lines"] == 50


def test_completed_status_is_not_published_before_summary(monkeypatch, tmp_path):
    """BUG-RHOFOLD-011: completed implies a complete result summary."""
    manager = _load_module("jobs_manager_publish_order", SRC / "jobs" / "manager.py")
    script = tmp_path / "fixture_cli.py"
    _write_cli_fixture(script)
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    entered = __import__("threading").Event()
    release = __import__("threading").Event()
    original = job_manager._create_output_summary

    def delayed_summary(job_id, output_dir):
        entered.set()
        assert release.wait(5)
        return original(job_id, output_dir)

    monkeypatch.setattr(job_manager, "_create_output_summary", delayed_summary)
    submitted = job_manager.submit_job(
        str(script),
        {"input": str(tmp_path / "input.fasta"), "output": str(tmp_path / "out")},
        output_dir=str(tmp_path / "out"),
        command_args=["--input", str(tmp_path / "input.fasta")],
    )
    job_id = submitted["job_id"]
    assert entered.wait(10)
    assert job_manager.get_job_status(job_id)["status"] == "running"
    release.set()
    status = _wait_for_terminal(job_manager, job_id)
    assert status["status"] == "completed"
    assert job_manager.get_job_result(job_id)["status"] == "success"


def test_batch_all_failed_exits_nonzero(monkeypatch, tmp_path):
    """BUG-RHOFOLD-006: all-failed batches are failures, not success."""
    batch = _load_module("batch_prediction", SCRIPTS / "rna_batch_prediction.py")
    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    (input_dir / "bad.fasta").write_text(">bad\nACGU\n", encoding="utf-8")
    class FakeModel:
        def load_state_dict(self, state):
            return None

        def eval(self):
            return None

        def to(self, device):
            return self

    modules = {
        "RhoFold": lambda config: FakeModel(),
        "rhofold_config": {},
        "get_device": lambda device: device,
        "snapshot_download": lambda **kwargs: None,
        "get_features": lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("forced prediction failure")
        ),
        "timing": lambda *args, **kwargs: __import__("contextlib").nullcontext(),
        "save_ss2ct": lambda *args, **kwargs: None,
        "AmberRelaxation": object,
        "torch": __import__("types").SimpleNamespace(
            inference_mode=lambda: __import__("contextlib").nullcontext()
        ),
        "np": __import__("numpy"),
    }
    monkeypatch.setattr(batch, "load_rhofold_modules", lambda: modules)
    monkeypatch.setattr(batch, "load_checkpoint", lambda *args, **kwargs: {})

    with pytest.raises(RuntimeError, match="zero successful"):
        batch.run_batch_prediction(
            input_dir=str(input_dir),
            output_file=str(tmp_path / "out"),
            relax_steps=0,
            checkpoint_sha256=None,
            checkpoint_size=None,
        )


def test_batch_temp_fasta_rejects_path_traversal(tmp_path):
    """BUG-RHOFOLD-013: FASTA headers cannot escape the temp directory."""
    batch = _load_module("batch_prediction_paths", SCRIPTS / "rna_batch_prediction.py")
    temp_dir = tmp_path / "out" / "temp_fasta"
    with pytest.raises(ValueError, match="unsafe sequence name"):
        batch.create_temp_fasta(
            {"name": "../escaped", "header": ">../escaped", "sequence": "ACGU"},
            temp_dir,
        )
    assert not (tmp_path / "out" / "escaped.fasta").exists()


def test_batch_temp_fasta_rejects_symlinked_root(tmp_path):
    """BUG-RHOFOLD-013: a symlinked temp root cannot relocate writes."""
    batch = _load_module("batch_prediction_symlink_paths", SCRIPTS / "rna_batch_prediction.py")
    output = tmp_path / "out"
    output.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (output / "temp_fasta").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="must not be a symlink"):
        batch.create_temp_fasta(
            {"name": "safe", "header": ">safe", "sequence": "ACGU"},
            output / "temp_fasta",
        )
    assert not (outside / "safe.fasta").exists()


def test_config_loader_applies_templates_and_rejects_unknown_keys(tmp_path):
    """BUG-RHOFOLD-014: published configuration must affect runtime."""
    config_module = _load_module("script_config", SCRIPTS / "lib" / "config.py")
    template = json.loads((ROOT / "configs" / "default.json").read_text())
    resolved = config_module.resolve_config(
        {"device": "cpu", "relax_steps": 1000, "log_level": "INFO"},
        template,
        allowed={"device", "checkpoint_path", "relax_steps", "log_level", "model"},
    )
    assert resolved["device"] == template["device"]
    assert resolved["relax_steps"] == template["relax_steps"]
    assert Path(resolved["checkpoint_path"]).is_absolute()

    bad = tmp_path / "bad.json"
    bad.write_text('{"not_a_real_option": true}', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown configuration"):
        config_module.resolve_config(
            {"device": "cpu"},
            json.loads(bad.read_text()),
            allowed={"device"},
        )


def test_checkpoint_loading_is_pinned_and_weights_only(tmp_path):
    """BUG-RHOFOLD-007: downloads are pinned and deserialization is restricted."""
    checkpoint_module = _load_module(
        "checkpoint_utils", SCRIPTS / "lib" / "checkpoint.py"
    )
    payload = b"verified checkpoint fixture"
    checkpoint = tmp_path / "checkpoint.pt"
    checkpoint.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    calls = {}

    class FakeTorch:
        @staticmethod
        def load(path, map_location, weights_only):
            calls["weights_only"] = weights_only
            return {"model": {"ok": True}}

    state = checkpoint_module.load_checkpoint(
        checkpoint,
        torch=FakeTorch,
        expected_sha256=digest,
        expected_size=len(payload),
        repo_id="cuhkaih/rhofold",
        revision="fixed-revision",
        download_if_missing=False,
    )
    assert state == {"ok": True}
    assert calls["weights_only"] is True


def test_checkpoint_download_is_pinned_and_mismatch_fails(tmp_path, monkeypatch):
    """BUG-RHOFOLD-007: downloads are pinned and corrupt files are rejected."""
    checkpoint_module = _load_module(
        "checkpoint_utils_download", SCRIPTS / "lib" / "checkpoint.py"
    )
    payload = b"download fixture"
    target = tmp_path / "model" / "rhofold_pretrained_params.pt"
    calls = {}

    def fake_snapshot_download(**kwargs):
        calls.update(kwargs)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)

    import types

    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        types.SimpleNamespace(snapshot_download=fake_snapshot_download),
    )
    digest = hashlib.sha256(payload).hexdigest()
    resolved = checkpoint_module.resolve_checkpoint(
        target,
        expected_sha256=digest,
        expected_size=len(payload),
        revision="immutable-revision",
        download_if_missing=True,
    )
    assert resolved == target
    assert calls["revision"] == "immutable-revision"
    assert calls["allow_patterns"] == ["rhofold_pretrained_params.pt"]

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        checkpoint_module.verify_checkpoint(target, expected_sha256="0" * 64)


def test_checkpoint_requires_pins_and_rejects_symlink(tmp_path):
    """BUG-RHOFOLD-007: unpinned and symlinked checkpoints fail closed."""
    checkpoint_module = _load_module(
        "checkpoint_utils_pins", SCRIPTS / "lib" / "checkpoint.py"
    )
    payload = b"fixture"
    target = tmp_path / "checkpoint.pt"
    target.write_bytes(payload)

    class FakeTorch:
        @staticmethod
        def load(*args, **kwargs):
            return {"model": {}}

    with pytest.raises(ValueError, match="both SHA-256 and size"):
        checkpoint_module.load_checkpoint(
            target, torch=FakeTorch, download_if_missing=False
        )

    link = tmp_path / "checkpoint-link.pt"
    link.symlink_to(target)
    with pytest.raises(ValueError, match="must not be a symlink"):
        checkpoint_module.load_checkpoint(
            link,
            torch=FakeTorch,
            expected_sha256=hashlib.sha256(payload).hexdigest(),
            expected_size=len(payload),
            download_if_missing=False,
        )


def test_single_sequence_numpy_alias_and_absolute_defaults(monkeypatch, tmp_path):
    """BUG-RHOFOLD-004/018: return np and anchor the default checkpoint."""
    single = _load_module("single_prediction", SCRIPTS / "rna_single_sequence_prediction.py")
    assert Path(single.DEFAULT_CONFIG["checkpoint_path"]).is_absolute()

    import numpy
    import types

    upstream = tmp_path / "repo" / "RhoFold" / "rhofold"
    upstream.mkdir(parents=True)
    (upstream / "rhofold.py").write_text("", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    monkeypatch.setattr(single, "__file__", str(tmp_path / "scripts" / "single.py"))

    for name in (
        "rhofold",
        "rhofold.rhofold",
        "rhofold.config",
        "rhofold.utils",
        "rhofold.utils.alphabet",
        "rhofold.relax",
        "rhofold.relax.relax",
    ):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules["rhofold.rhofold"].RhoFold = object
    sys.modules["rhofold.config"].rhofold_config = {}
    sys.modules["rhofold.utils"].get_device = lambda value: value
    sys.modules["rhofold.utils"].timing = lambda *args, **kwargs: None
    sys.modules["rhofold.utils"].save_ss2ct = lambda *args, **kwargs: None
    sys.modules["rhofold.utils.alphabet"].get_features = lambda *args, **kwargs: {}
    sys.modules["rhofold.relax.relax"].AmberRelaxation = object
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=None))

    loaded = single.load_rhofold_modules()
    assert loaded["np"] is numpy


def test_prediction_forward_passes_use_inference_mode():
    """BUG-RHOFOLD-002: real inference must not retain an autograd graph."""
    for name in (
        "rna_single_sequence_prediction.py",
        "rna_msa_prediction.py",
        "rna_batch_prediction.py",
    ):
        tree = ast.parse((SCRIPTS / name).read_text(encoding="utf-8"))
        contexts = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.With)
            and any(
                "inference_mode" in ast.unparse(item.context_expr)
                for item in node.items
            )
        ]
        assert contexts, f"{name} has no torch.inference_mode context"


def test_msa_validation_checks_identity_and_effective_depth(tmp_path):
    """BUG-RHOFOLD-017: validate alignment identity and report model depth."""
    msa = _load_module("msa_prediction", SCRIPTS / "rna_msa_prediction.py")
    fasta = tmp_path / "query.fasta"
    fasta.write_text(">query\nACGUACGU\n", encoding="utf-8")
    valid = tmp_path / "valid.a3m"
    valid.write_text(
        ">query\nACGUACGU\n>homolog1\nACGUACGA\n>homolog2\nACGUACGC\n",
        encoding="utf-8",
    )
    metadata = msa.validate_msa_alignment(fasta, valid, model_depth=2)
    assert metadata["file_sequences"] == 3
    assert metadata["effective_sequences"] == 2

    invalid = tmp_path / "invalid.a3m"
    invalid.write_text(">query\nACGUACGU\n>bad\nACGUAC\n", encoding="utf-8")
    with pytest.raises(ValueError, match="aligned length"):
        msa.validate_msa_alignment(fasta, invalid, model_depth=128)

    mismatch = tmp_path / "mismatch.a3m"
    mismatch.write_text(">other\nAAAACCCC\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not match FASTA"):
        msa.validate_msa_alignment(fasta, mismatch, model_depth=128)


def test_structure_analysis_uses_npz_plddt_not_zero_bfactors(tmp_path):
    """BUG-RHOFOLD-015: NPZ pLDDT is canonical confidence evidence."""
    analysis = _load_module("structure_analysis", SCRIPTS / "rna_structure_analysis.py")
    prediction = tmp_path / "prediction"
    prediction.mkdir()
    pdb = prediction / "unrelaxed_model.pdb"
    pdb.write_text(
        "".join(
            f"ATOM  {i:5d}  C4'   A A{i:4d}    {float(i):8.3f}{0.0:8.3f}{0.0:8.3f}"
            f"{1.0:6.2f}{0.0:6.2f}           C\n"
            for i in (1, 2)
        )
        + "END\n",
        encoding="utf-8",
    )
    import numpy as np

    np.savez_compressed(prediction / "results.npz", plddt=np.array([[0.8, 0.9]]))
    result = analysis.run_structure_analysis(
        input_dirs=[str(prediction)],
        output_file=str(tmp_path / "analysis"),
        export_csv=False,
    )
    quality = result["analyses"][0]["structure_quality"]
    assert quality["confidence_source"] == "npz_plddt"
    assert quality["avg_confidence"] == pytest.approx(85.0)
    assert quality["very_low_conf_residues"] == 0
    assert quality["confident_residues"] == 1
    assert quality["very_high_conf_residues"] == 1


def test_structure_analysis_marks_zero_bfactors_unavailable(tmp_path):
    """BUG-RHOFOLD-015: missing confidence must not become zero."""
    analysis = _load_module("structure_analysis_unavailable", SCRIPTS / "rna_structure_analysis.py")
    prediction = tmp_path / "prediction"
    prediction.mkdir()
    (prediction / "unrelaxed_model.pdb").write_text(
        "".join(
            f"ATOM  {i:5d}  C4'   A A{i:4d}    {float(i):8.3f}{0.0:8.3f}{0.0:8.3f}"
            f"{1.0:6.2f}{0.0:6.2f}           C\n"
            for i in (1, 2)
        )
        + "END\n",
        encoding="utf-8",
    )
    result = analysis.run_structure_analysis(
        input_dirs=[str(prediction)],
        output_file=str(tmp_path / "analysis"),
        export_csv=True,
    )
    quality = result["analyses"][0]["structure_quality"]
    assert quality["confidence_source"] == "not_available"
    assert quality["avg_confidence"] is None
    assert (tmp_path / "analysis" / "analysis_report.txt").is_file()


def test_analyze_wrapper_uses_implementation_signature(tmp_path):
    """BUG-RHOFOLD-008: adapter passes input_dirs rather than input_dir."""
    server = _load_module("rhofold_server", SRC / "server.py")
    empty = tmp_path / "empty"
    empty.mkdir()
    result = server.analyze_rna_structures(
        input_dir=str(empty), output_file=str(tmp_path / "analysis")
    )
    assert result["status"] == "error"
    assert "missing 1 required positional argument" not in result["error"]


def test_requirements_and_docs_match_runtime_contract():
    """BUG-RHOFOLD-019/021: declared dependencies and documented CLI match."""
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for dependency in ("numpy", "pandas"):
        assert dependency in requirements.lower()

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    examples_readme = (ROOT / "examples" / "README.md").read_text(encoding="utf-8")
    assert "relaxed_model.pdb" not in readme
    assert "--relax_steps" not in readme
    assert "86 nt" not in examples_readme
    assert "88 nt" in examples_readme
    stale = (
        "/home/xux",
        "RFOLD/RhoFold",
        "11 tools",
        "15 tools",
        "12 tools",
        "output_format",
        "parallel_jobs",
        "msa_params",
        "quality_metrics",
    )
    combined = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (
            ROOT / "README.md",
            ROOT / "examples" / "README.md",
            ROOT / "tests" / "test_prompts.md",
            ROOT / "tests" / "manual_test_session.md",
            ROOT / "reports" / "step6_completion_summary.md",
        )
    )
    for value in stale:
        assert value not in combined

    setup = (ROOT / "quick_setup.sh").read_text(encoding="utf-8")
    assert "pytorch=1.13.1" in setup
    assert "status --porcelain" in setup
    assert "pytest-runner" in setup
    assert "--no-build-isolation" in setup
    assert "https://pypi.tuna.tsinghua.edu.cn/simple" in setup
    assert "RHOFOLD_REPO_COMMIT=" in setup
    assert "RHOFOLD_REPO_COMMIT:-" not in setup


def test_quick_setup_provisions_pinned_source(tmp_path):
    """BUG-RHOFOLD-001: setup must fetch a pinned upstream or fail."""
    setup = tmp_path / "quick_setup.sh"
    setup.write_bytes((ROOT / "quick_setup.sh").read_bytes())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git_log = tmp_path / "git.log"
    fake_git = bin_dir / "git"
    fake_git.write_text(
        textwrap.dedent(
            f"""
            #!/bin/sh
            echo "$@" >> "{git_log}"
            if [ "$1" = "clone" ]; then
              repo=""
              for arg in "$@"; do repo="$arg"; done
              mkdir -p "$repo/envs" "$repo/rhofold"
              printf 'name: fixture\\n' > "$repo/envs/environment_linux.yaml"
              printf '# fixture\\n' > "$repo/rhofold/rhofold.py"
              git_dir="$repo/.git"
              mkdir -p "$git_dir"
            fi
            if [ "$1" = "-C" ] && [ "$3" = "rev-parse" ]; then
              echo "6bdfbda720184409eb682ce08c05d258162ddc48"
            fi
            exit 0
            """
        ),
        encoding="utf-8",
    )
    fake_git.chmod(0o755)
    fake_mamba = bin_dir / "mamba"
    fake_mamba.write_text(
        textwrap.dedent(
            """
            #!/bin/sh
            if [ "$1" = "create" ] || [ "$1" = "env" ]; then
              mkdir -p env/bin
              printf '#!/bin/sh\\nexit 0\\n' > env/bin/pip
              chmod +x env/bin/pip
            fi
            exit 0
            """
        ),
        encoding="utf-8",
    )
    fake_mamba.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    (tmp_path / "requirements.txt").write_text("fixture\n", encoding="utf-8")
    completed = subprocess.run(
        ["bash", str(setup)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    calls = git_log.read_text(encoding="utf-8")
    assert "clone" in calls
    assert "checkout" in calls
    assert (tmp_path / "repo" / "RhoFold").is_dir()


def test_quick_setup_fails_closed_without_upstream(tmp_path):
    """BUG-RHOFOLD-001: setup must never print success after a skipped source."""
    setup = tmp_path / "quick_setup.sh"
    setup.write_bytes((ROOT / "quick_setup.sh").read_bytes())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_mamba = bin_dir / "mamba"
    fake_mamba.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_mamba.chmod(0o755)
    fake_git = bin_dir / "git"
    fake_git.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_git.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    (tmp_path / "requirements.txt").write_text("fixture\n", encoding="utf-8")
    completed = subprocess.run(
        ["bash", str(setup)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    combined = completed.stdout + completed.stderr
    assert completed.returncode != 0
    assert "Setup complete" not in combined


def test_sync_prediction_tools_delegate_to_project_environment(monkeypatch, tmp_path):
    """BUG-RHOFOLD-005: sync tools must not import RhoFold into the MCP process."""
    server = _load_module("rhofold_server_delegate", SRC / "server.py")
    output = tmp_path / "prediction"
    calls = []

    def fake_run(script_name, command_args, output_dir, timeout=3600):
        calls.append((script_name, command_args, output_dir, timeout))
        return {"status": "success", "output_dir": str(output_dir), "result": {}}

    monkeypatch.setattr(server, "_run_prediction_cli", fake_run)
    fasta = tmp_path / "query.fasta"
    fasta.write_text(">query\nACGU\n", encoding="utf-8")
    result = server.predict_rna_structure(
        input_file=str(fasta),
        output_file=str(output),
        device="cpu",
        relax_steps=0,
    )
    assert result["status"] == "success"
    assert calls[0][0] == "rna_single_sequence_prediction.py"
    assert "--relax-steps" in calls[0][1]


@pytest.mark.skipif(os.name != "posix", reason="POSIX process-group semantics")
def test_sync_timeout_kills_child_process_group(monkeypatch, tmp_path):
    """P2-009: synchronous timeout must clean the whole process tree."""
    server = _load_module("rhofold_server_timeout", SRC / "server.py")
    server.SCRIPTS_DIR = tmp_path
    server.MCP_ROOT = tmp_path
    monkeypatch.setattr(server, "_prediction_python", lambda: Path(sys.executable))
    child_pid_file = tmp_path / "child.pid"
    script = tmp_path / "fake_timeout.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],"
        "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
        f"Path({str(child_pid_file)!r}).write_text(str(child.pid))\n"
        "while True: time.sleep(1)\n",
        encoding="utf-8",
    )
    result = server._run_prediction_cli(
        "fake_timeout.py", [], tmp_path / "out", timeout=1
    )
    assert result["status"] == "error"
    assert "timed out" in result["error"]
    child_pid = int(child_pid_file.read_text(encoding="utf-8"))
    assert not Path(f"/proc/{child_pid}").exists()


def test_concurrent_jobs_reject_shared_output_root(tmp_path):
    """P2-010: an output root cannot be owned by two active jobs."""
    manager = _load_module("jobs_manager_output_lock", SRC / "jobs" / "manager.py")
    script = tmp_path / "sleep.py"
    _write_sleep_fixture(script)
    output = tmp_path / "shared"
    job_manager = manager.JobManager(tmp_path / "jobs", python_executable=sys.executable)
    first = job_manager.submit_job(
        str(script),
        {"sleep": 20, "output": str(output)},
        output_dir=str(output),
        command_args=["--sleep", "20"],
    )
    assert first["status"] == "submitted"
    deadline = time.time() + 5
    while time.time() < deadline:
        if job_manager.get_job_status(first["job_id"]).get("status") == "running":
            break
        time.sleep(0.05)
    second = job_manager.submit_job(
        str(script),
        {"sleep": 20, "output": str(output)},
        output_dir=str(output),
        command_args=["--sleep", "20"],
    )
    assert second["status"] == "error"
    assert "reserved" in second["error"].lower()
    job_manager.cancel_job(first["job_id"])


@pytest.mark.parametrize(
    ("module_name", "filename"),
    [
        ("rna_single_sequence_prediction", "log.txt"),
        ("rna_msa_prediction", "log.txt"),
        ("rna_batch_prediction", "batch_log.txt"),
        ("rna_structure_analysis", "analysis_log.txt"),
    ],
)
def test_script_logging_does_not_follow_symlinks(tmp_path, module_name, filename):
    """P2-011: script log files must reject pre-existing symlinks."""
    module = _load_module(f"log_probe_{module_name}", SCRIPTS / f"{module_name}.py")
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("SENTINEL\n", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    (output / filename).symlink_to(sentinel)
    with pytest.raises((OSError, ValueError)):
        module.setup_logging(output, "INFO")
    assert sentinel.read_text(encoding="utf-8") == "SENTINEL\n"


def test_server_cli_log_does_not_follow_symlink(monkeypatch, tmp_path):
    """P2-011: MCP sync log publication must not follow symlinks."""
    server = _load_module("rhofold_server_log_symlink", SRC / "server.py")
    server.SCRIPTS_DIR = tmp_path
    server.MCP_ROOT = tmp_path
    monkeypatch.setattr(server, "_prediction_python", lambda: Path(sys.executable))
    (tmp_path / "fake_ok.py").write_text("print('ok')\n", encoding="utf-8")
    output = tmp_path / "out"
    output.mkdir()
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("SENTINEL\n", encoding="utf-8")
    (output / "mcp_cli.log").symlink_to(sentinel)
    result = server._run_prediction_cli("fake_ok.py", [], output, timeout=5)
    assert result["status"] == "error"
    assert sentinel.read_text(encoding="utf-8") == "SENTINEL\n"


def test_quick_setup_env_create_is_noninteractive():
    """P2-012: the documented setup command must not wait for a prompt."""
    setup = (ROOT / "quick_setup.sh").read_text(encoding="utf-8")
    env_create_lines = [
        line for line in setup.splitlines() if "env create" in line
    ]
    assert env_create_lines
    assert all("-y" in line for line in env_create_lines)


def test_integration_runner_does_not_write_tracked_reports(tmp_path):
    """BUG-RHOFOLD-016: smoke evidence must not overwrite release claims."""
    report_dir = tmp_path / "reports"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tests" / "run_integration_tests.py"),
            "--report-dir",
            str(report_dir),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (report_dir / "step7_integration_raw.json").exists()
    generated = json.loads(
        (report_dir / "step7_integration_raw.json").read_text(encoding="utf-8")
    )
    assert generated["summary"]["smoke_passed"] is True
    assert generated["summary"]["ready_for_production"] is False
