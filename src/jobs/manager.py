#!/usr/bin/env python3
"""Persistent, cancellable job management for RhoFold MCP."""

import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional


logger = logging.getLogger(__name__)
SAFE_JOB_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
TERMINAL_STATES = {"completed", "failed", "cancelled", "interrupted"}
MAX_LOG_BYTES = 16 * 1024 * 1024
OUTPUT_LOCK_NAME = ".rhofold-job-owner"


class JobStatus(Enum):
    """Job execution status states."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class JobManager:
    """Manages asynchronous job execution and persisted job state."""

    def __init__(
        self,
        jobs_dir: Optional[Path] = None,
        python_executable: Optional[str] = None,
        prediction_python: Optional[str] = None,
        analysis_python: Optional[str] = None,
    ):
        self.jobs_dir = Path(
            jobs_dir or Path(__file__).resolve().parent.parent.parent / "jobs"
        ).resolve()
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.python_executable = python_executable or sys.executable
        self.prediction_python = prediction_python or self.python_executable
        self.analysis_python = analysis_python or self.python_executable
        self._running_jobs: Dict[str, subprocess.Popen] = {}
        self._lock = threading.RLock()
        self._reconcile_jobs()
        logger.info("Job manager initialized with jobs directory: %s", self.jobs_dir)

    def _now(self) -> str:
        return datetime.now().isoformat()

    @staticmethod
    def _validate_job_id(job_id: str) -> str:
        if not isinstance(job_id, str) or not SAFE_JOB_ID.match(job_id):
            raise ValueError("invalid job_id")
        if job_id in {".", ".."}:
            raise ValueError("invalid job_id")
        return job_id

    def _job_dir(self, job_id: str) -> Path:
        job_id = self._validate_job_id(job_id)
        job_dir = self.jobs_dir / job_id
        if job_dir.is_symlink():
            raise ValueError("job directory must not be a symlink")
        try:
            job_dir.resolve().relative_to(self.jobs_dir)
        except ValueError as exc:
            raise ValueError("job path escapes jobs directory") from exc
        return job_dir

    def _metadata_path(self, job_id: str) -> Path:
        return self._job_dir(job_id) / "metadata.json"

    def _acquire_output_lock(self, output_dir: Path, job_id: str) -> None:
        lock_path = output_dir / OUTPUT_LOCK_NAME
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(str(lock_path), flags, 0o600)
        except FileExistsError as exc:
            raise ValueError(
                f"output directory is already reserved: {output_dir}"
            ) from exc
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(job_id)
            handle.flush()
            os.fsync(handle.fileno())

    def _release_output_lock(self, output_dir: Optional[Path], job_id: str) -> None:
        if output_dir is None:
            return
        lock_path = Path(output_dir) / OUTPUT_LOCK_NAME
        if lock_path.is_symlink() or not lock_path.is_file():
            return
        try:
            descriptor = os.open(
                str(lock_path),
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
            )
            with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                owner = handle.read().strip()
            if owner == job_id:
                lock_path.unlink()
        except OSError:
            logger.exception("Failed to release output lock for job %s", job_id)

    def _save_metadata(self, job_id: str, metadata: Dict[str, Any]) -> None:
        path = self._metadata_path(job_id)
        if path.is_symlink():
            raise ValueError("metadata file must not be a symlink")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)

    def _load_metadata(self, job_id: str) -> Optional[Dict[str, Any]]:
        try:
            path = self._metadata_path(job_id)
        except ValueError:
            return None
        if path.is_symlink() or not path.is_file():
            return None
        try:
            with open(path, "r", encoding="utf-8") as handle:
                metadata = json.load(handle)
        except (OSError, ValueError) as exc:
            logger.error("Failed to load metadata for job %s: %s", job_id, exc)
            return None
        if not isinstance(metadata, dict) or metadata.get("job_id") != job_id:
            return None
        return metadata

    def _python_for_script(self, script_path: str) -> str:
        name = Path(script_path).name
        if name.startswith(("rna_single_sequence_prediction", "rna_msa_prediction", "rna_batch_prediction")):
            return self.prediction_python
        return self.analysis_python

    @staticmethod
    def _serialize_args(script_path: str, args: Dict[str, Any]) -> List[str]:
        name = Path(script_path).name
        flag_map = {
            "input_file": "--input",
            "fasta_file": "--fasta",
            "msa_file": "--msa",
            "prediction_results_dir": "--input",
            "output_dir": "--output",
            "relax_steps": "--relax-steps",
            "export_csv": "--export_csv",
            "include_unrelaxed": "--include_unrelaxed",
        }
        if name.startswith("rna_structure_analysis"):
            flag_map.update(
                {
                    "input": "--input",
                    "output": "--output",
                    "config": "--config",
                    "export_csv": "--export_csv",
                    "include_unrelaxed": "--include_unrelaxed",
                }
            )
        elif name.startswith("rna_batch_prediction"):
            flag_map.update(
                {
                    "input": "--input_dir",
                    "output": "--output",
                    "config": "--config",
                    "checkpoint": "--checkpoint",
                    "max_sequences": "--max_sequences",
                    "include": "--include",
                    "exclude": "--exclude",
                }
            )
        else:
            flag_map.update(
                {
                    "input": "--input",
                    "output": "--output",
                    "config": "--config",
                    "checkpoint": "--checkpoint",
                    "no_validate": "--no-validate",
                }
            )

        command: List[str] = []
        for key, value in args.items():
            if value is None:
                continue
            flag = flag_map.get(key, f"--{key.replace('_', '-')}")
            if isinstance(value, bool):
                if value:
                    command.append(flag)
                continue
            if isinstance(value, (list, tuple)):
                command.append(flag)
                command.extend(str(item) for item in value)
                continue
            command.extend([flag, str(value)])
        return command

    def _effective_output(
        self, job_id: str, args: Dict[str, Any], output_dir: Optional[str]
    ) -> Path:
        candidate = output_dir
        if candidate is None:
            candidate = args.get("output")
        if candidate is None or str(candidate).strip() == "":
            candidate = self._job_dir(job_id) / "results"
        path = Path(candidate).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    def submit_job(
        self,
        script_path: str,
        args: Dict[str, Any],
        job_name: Optional[str] = None,
        output_dir: Optional[str] = None,
        command_args: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Submit an explicit argv command and persist its ownership metadata."""
        script = Path(script_path).expanduser().resolve()
        if not script.is_file():
            return {"status": "error", "error": f"Script not found: {script_path}"}

        job_id = uuid.uuid4().hex[:12]
        job_dir = self._job_dir(job_id)
        job_dir.mkdir(mode=0o700)
        effective_output = self._effective_output(job_id, args, output_dir)
        effective_output.mkdir(parents=True, exist_ok=True)
        try:
            self._acquire_output_lock(effective_output, job_id)
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        serialized = list(command_args or self._serialize_args(str(script), args))
        if not any(item == "--output" for item in serialized):
            serialized.extend(["--output", str(effective_output)])
        metadata = {
            "job_id": job_id,
            "job_name": job_name or f"rhofold_job_{job_id}",
            "script": str(script),
            "args": args,
            "command_args": serialized,
            "output_dir": str(effective_output),
            "status": JobStatus.PENDING.value,
            "submitted_at": self._now(),
            "started_at": None,
            "completed_at": None,
            "cancel_requested": False,
            "pid": None,
            "pgid": None,
            "process_start_token": None,
            "supervisor_pid": os.getpid(),
            "supervisor_start_token": self._proc_start_token(os.getpid()),
            "error": None,
        }
        try:
            self._save_metadata(job_id, metadata)
            self._start_job(job_id, str(script), metadata)
        except Exception as exc:
            self._release_output_lock(effective_output, job_id)
            return {"status": "error", "error": f"Failed to submit job: {exc}"}
        logger.info("Job %s submitted: %s", job_id, metadata["job_name"])
        return {
            "status": "submitted",
            "job_id": job_id,
            "message": f"Job submitted. Use get_job_status('{job_id}') to check progress.",
        }

    @staticmethod
    def _proc_start_token(pid: int) -> Optional[str]:
        try:
            fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").split()
            return fields[21]
        except (OSError, IndexError):
            return None

    @staticmethod
    def _proc_state(pid: int) -> Optional[str]:
        try:
            return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").split()[2]
        except (OSError, IndexError):
            return None

    @staticmethod
    def _pid_is_same(pid: Optional[int], token: Optional[str]) -> bool:
        if not pid or token is None:
            return False
        return (
            JobManager._proc_start_token(pid) == token
            and JobManager._proc_state(pid) != "Z"
        )

    def _supervisor_pid(self, metadata: Dict[str, Any]) -> Optional[int]:
        supervisor_pid = metadata.get("supervisor_pid")
        if not supervisor_pid:
            return None
        token = metadata.get("supervisor_start_token")
        if token is not None and not self._pid_is_same(supervisor_pid, token):
            return None
        return int(supervisor_pid)

    def _start_job(
        self, job_id: str, script_path: str, metadata: Dict[str, Any]
    ) -> None:
        def run_job() -> None:
            try:
                with self._lock:
                    current = self._load_metadata(job_id) or metadata
                    if current.get("cancel_requested"):
                        self._release_output_lock(
                            Path(current["output_dir"])
                            if current.get("output_dir")
                            else None,
                            job_id,
                        )
                        return
                    current["status"] = JobStatus.RUNNING.value
                    current["started_at"] = self._now()
                    self._save_metadata(job_id, current)
                    metadata = current
                command = [self._python_for_script(script_path), script_path]
                command.extend(metadata["command_args"])
                log_file = self._job_dir(job_id) / "job.log"
                with open(log_file, "w", encoding="utf-8") as log:
                    process = subprocess.Popen(
                        command,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        cwd=str(Path(script_path).parent.parent),
                        env=os.environ.copy(),
                        start_new_session=True,
                    )
                    with self._lock:
                        current = self._load_metadata(job_id) or metadata
                        current["pid"] = process.pid
                        current["pgid"] = os.getpgid(process.pid)
                        current["process_start_token"] = self._proc_start_token(process.pid)
                        if current.get("cancel_requested"):
                            current["status"] = JobStatus.CANCELLED.value
                        self._running_jobs[job_id] = process
                        self._save_metadata(job_id, current)
                        metadata = current
                    if metadata.get("cancel_requested"):
                        self._signal_process_group(process.pid, metadata.get("pgid"))
                    process.wait()

                with self._lock:
                    current = self._load_metadata(job_id) or metadata
                    if current.get("cancel_requested") or current.get("status") == JobStatus.CANCELLED.value:
                        current["status"] = JobStatus.CANCELLED.value
                    elif process.returncode == 0:
                        try:
                            self._create_output_summary(
                                job_id, Path(current["output_dir"])
                            )
                        except Exception as exc:
                            current["status"] = JobStatus.FAILED.value
                            current["error"] = f"Failed to publish results: {exc}"
                        else:
                            current["status"] = JobStatus.COMPLETED.value
                    else:
                        current["status"] = JobStatus.FAILED.value
                        current["error"] = f"Process exited with code {process.returncode}"
                    current["completed_at"] = self._now()
                    self._save_metadata(job_id, current)
                    self._release_output_lock(
                        Path(current["output_dir"]), job_id
                    )
            except Exception as exc:
                logger.exception("Job %s failed", job_id)
                with self._lock:
                    current = self._load_metadata(job_id) or metadata
                    if not current.get("cancel_requested"):
                        current["status"] = JobStatus.FAILED.value
                        current["error"] = str(exc)
                        current["completed_at"] = self._now()
                        self._save_metadata(job_id, current)
                        self._release_output_lock(
                            Path(current["output_dir"]), job_id
                        )
            finally:
                with self._lock:
                    self._running_jobs.pop(job_id, None)

        threading.Thread(target=run_job, daemon=True).start()

    def _create_output_summary(self, job_id: str, output_dir: Path) -> None:
        files = []
        total = 0
        if output_dir.is_dir():
            for path in output_dir.rglob("*"):
                if path.is_symlink() or not path.is_file():
                    continue
                if path.name == OUTPUT_LOCK_NAME:
                    continue
                size = path.stat().st_size
                files.append(
                    {"path": str(path.relative_to(output_dir)), "size_bytes": size}
                )
                total += size
        summary = {
            "job_id": job_id,
            "output_directory": str(output_dir),
            "files_created": files,
            "total_size_bytes": total,
        }
        summary_file = self._job_dir(job_id) / "output_summary.json"
        if summary_file.is_symlink():
            raise ValueError("output summary must not be a symlink")
        temp_file = summary_file.with_name(
            f".{summary_file.name}.{uuid.uuid4().hex}.tmp"
        )
        with open(temp_file, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_file, summary_file)

    def _reconcile_jobs(self) -> None:
        for job_dir in self.jobs_dir.iterdir():
            if job_dir.is_symlink() or not job_dir.is_dir():
                continue
            try:
                job_id = self._validate_job_id(job_dir.name)
            except ValueError:
                continue
            metadata = self._load_metadata(job_id)
            if not metadata:
                continue
            status = metadata.get("status")
            if status not in {JobStatus.PENDING.value, JobStatus.RUNNING.value}:
                continue
            process_alive = self._pid_is_same(
                metadata.get("pid"), metadata.get("process_start_token")
            )
            if status == JobStatus.RUNNING.value and process_alive:
                # A fresh manager must remain able to cancel a surviving child.
                continue
            metadata["status"] = JobStatus.INTERRUPTED.value
            metadata["completed_at"] = self._now()
            metadata["error"] = "Job was interrupted because its process is no longer running"
            self._save_metadata(job_id, metadata)
            self._release_output_lock(
                Path(metadata["output_dir"]) if metadata.get("output_dir") else None,
                job_id,
            )

    def get_job_status(self, job_id: str) -> Dict[str, Any]:
        try:
            self._validate_job_id(job_id)
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        metadata = self._load_metadata(job_id)
        if not metadata:
            return {"status": "error", "error": f"Job {job_id} not found"}
        if metadata.get("status") in {
            JobStatus.PENDING.value,
            JobStatus.RUNNING.value,
        }:
            pid = metadata.get("pid")
            token = metadata.get("process_start_token")
            if pid and not self._pid_is_same(pid, token) and self._supervisor_pid(metadata) is None:
                metadata["status"] = JobStatus.INTERRUPTED.value
                metadata["completed_at"] = self._now()
                metadata["error"] = "Job process was not running"
                with self._lock:
                    self._save_metadata(job_id, metadata)
                    self._release_output_lock(
                        Path(metadata["output_dir"])
                        if metadata.get("output_dir")
                        else None,
                        job_id,
                    )
        result = {
            "job_id": job_id,
            "job_name": metadata.get("job_name"),
            "status": metadata.get("status"),
            "submitted_at": metadata.get("submitted_at"),
            "started_at": metadata.get("started_at"),
            "completed_at": metadata.get("completed_at"),
            "output_dir": metadata.get("output_dir"),
        }
        if metadata.get("error"):
            result["error"] = metadata["error"]
        return result

    def get_job_result(self, job_id: str) -> Dict[str, Any]:
        try:
            self._validate_job_id(job_id)
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        metadata = self._load_metadata(job_id)
        if not metadata:
            return {"status": "error", "error": f"Job {job_id} not found"}
        if metadata.get("status") != JobStatus.COMPLETED.value:
            return {
                "status": "error",
                "error": f"Job not completed. Current status: {metadata.get('status')}",
                "job_status": metadata.get("status"),
            }
        summary_file = self._job_dir(job_id) / "output_summary.json"
        if summary_file.is_file() and not summary_file.is_symlink():
            try:
                with open(summary_file, "r", encoding="utf-8") as handle:
                    summary = json.load(handle)
            except (OSError, ValueError) as exc:
                return {
                    "status": "error",
                    "error": f"Failed to read output summary: {exc}",
                    "result_available": False,
                }
            if not summary.get("files_created"):
                return {
                    "status": "error",
                    "error": "No output files found",
                    "result_available": False,
                }
            return {"status": "success", "result": summary}
        output_dir = Path(metadata.get("output_dir", self._job_dir(job_id) / "results"))
        if not output_dir.is_dir():
            return {"status": "error", "error": "No output files found"}
        files = [
            str(path.relative_to(output_dir))
            for path in output_dir.rglob("*")
            if path.is_file() and not path.is_symlink()
        ]
        return {
            "status": "success",
            "result": {
                "job_id": job_id,
                "output_directory": str(output_dir),
                "files_created": files,
                "total_size_bytes": sum((output_dir / item).stat().st_size for item in files),
            },
        }

    def get_job_log(self, job_id: str, tail: int = 50) -> Dict[str, Any]:
        try:
            self._validate_job_id(job_id)
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        if isinstance(tail, bool) or not isinstance(tail, int) or tail < 0:
            return {"status": "error", "error": "tail must be a non-negative integer"}
        log_file = self._job_dir(job_id) / "job.log"
        if log_file.is_symlink() or not log_file.is_file():
            return {"status": "error", "error": f"Log not found for job {job_id}"}
        if log_file.stat().st_size > MAX_LOG_BYTES:
            return {"status": "error", "error": "Job log exceeds the safe read limit"}
        try:
            with open(log_file, "r", encoding="utf-8", errors="replace") as handle:
                all_lines = handle.readlines()
        except OSError as exc:
            return {"status": "error", "error": f"Failed to read log: {exc}"}
        total = len(all_lines)
        returned = all_lines if tail == 0 else all_lines[-tail:]
        return {
            "status": "success",
            "job_id": job_id,
            "log_lines": returned,
            "total_lines": total,
            "returned_lines": len(returned),
            "truncated": len(returned) < total,
        }

    @staticmethod
    def _signal_process_group(pid: int, pgid: Optional[int]) -> None:
        group = pgid or pid
        try:
            os.killpg(group, signal.SIGTERM)
        except ProcessLookupError:
            return
        except PermissionError:
            os.kill(pid, signal.SIGTERM)

    @staticmethod
    def _process_group_alive(pgid: int) -> bool:
        try:
            os.killpg(pgid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def _terminate_process(
        self,
        pid: int,
        pgid: Optional[int],
        process: Optional[subprocess.Popen] = None,
        token: Optional[str] = None,
    ) -> None:
        """Terminate a process group with bounded SIGKILL escalation."""
        group = pgid or pid
        self._signal_process_group(pid, group)
        deadline = time.time() + 1.0
        while time.time() < deadline:
            if not self._process_group_alive(group):
                if process is not None:
                    try:
                        process.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
                return
            time.sleep(0.05)
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            return
        deadline = time.time() + 1.0
        while time.time() < deadline:
            if not self._process_group_alive(group):
                break
            time.sleep(0.05)
        if process is not None:
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                logger.error("Process group %s survived SIGKILL", group)
        elif self._process_group_alive(group):
            logger.error("Process group %s survived SIGKILL", group)

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        try:
            self._validate_job_id(job_id)
        except ValueError as exc:
            return {"status": "error", "error": str(exc)}
        with self._lock:
            metadata = self._load_metadata(job_id)
            if not metadata:
                return {"status": "error", "error": f"Job {job_id} not found"}
            if metadata.get("status") == JobStatus.CANCELLED.value:
                return {"status": "success", "message": f"Job {job_id} already cancelled"}
            if metadata.get("status") in TERMINAL_STATES:
                return {
                    "status": "error",
                    "error": f"Job {job_id} is not running",
                    "job_status": metadata.get("status"),
                }
            process = self._running_jobs.get(job_id)
            pid = process.pid if process else metadata.get("pid")
            pgid = metadata.get("pgid")
            process_alive = self._pid_is_same(pid, metadata.get("process_start_token"))
            if not process and pid is None and metadata.get("status") in {
                JobStatus.PENDING.value,
                JobStatus.RUNNING.value,
            }:
                # Cancellation can arrive after the worker publishes RUNNING
                # but before Popen has registered its PID.
                metadata["cancel_requested"] = True
                metadata["status"] = JobStatus.CANCELLED.value
                metadata["completed_at"] = self._now()
                self._save_metadata(job_id, metadata)
                return {"status": "success", "message": f"Job {job_id} cancelled"}
            if not process and not process_alive:
                metadata["status"] = JobStatus.INTERRUPTED.value
                metadata["completed_at"] = self._now()
                metadata["error"] = "Job or supervisor process was not running"
                self._save_metadata(job_id, metadata)
                self._release_output_lock(
                    Path(metadata["output_dir"])
                    if metadata.get("output_dir")
                    else None,
                    job_id,
                )
                return {"status": "error", "error": f"Job {job_id} not running"}

            metadata["cancel_requested"] = True
            metadata["status"] = JobStatus.CANCELLED.value
            metadata["completed_at"] = self._now()
            metadata["supervisor_pid"] = None
            metadata["supervisor_start_token"] = None
            self._save_metadata(job_id, metadata)
            if pid:
                self._terminate_process(
                    pid,
                    pgid,
                    process=process,
                    token=metadata.get("process_start_token"),
                )
            self._release_output_lock(
                Path(metadata["output_dir"]) if metadata.get("output_dir") else None,
                job_id,
            )
            logger.info("Job %s cancelled", job_id)
            return {"status": "success", "message": f"Job {job_id} cancelled"}

    def list_jobs(self, status: Optional[str] = None) -> Dict[str, Any]:
        jobs = []
        try:
            for job_dir in self.jobs_dir.iterdir():
                if job_dir.is_symlink() or not job_dir.is_dir():
                    continue
                try:
                    job_id = self._validate_job_id(job_dir.name)
                except ValueError:
                    continue
                metadata = self._load_metadata(job_id)
                if metadata and (status is None or metadata.get("status") == status):
                    jobs.append(
                        {
                            "job_id": metadata["job_id"],
                            "job_name": metadata.get("job_name"),
                            "status": metadata.get("status"),
                            "submitted_at": metadata.get("submitted_at"),
                        }
                    )
            jobs.sort(key=lambda item: item.get("submitted_at", ""), reverse=True)
            return {"status": "success", "jobs": jobs, "total": len(jobs)}
        except OSError as exc:
            return {"status": "error", "error": f"Failed to list jobs: {exc}"}


PROJECT_ROOT = Path(__file__).resolve().parents[2]
job_manager = JobManager(
    python_executable=sys.executable,
    prediction_python=os.environ.get(
        "RHOFOLD_PREDICTION_PYTHON", str(PROJECT_ROOT / "env_py37" / "bin" / "python")
    ),
    analysis_python=os.environ.get("RHOFOLD_ANALYSIS_PYTHON", sys.executable),
)
