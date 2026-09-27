#!/usr/bin/env python3
"""
Job management for long-running RhoFold tasks.

This module manages asynchronous job execution for batch processing
and other long-running RhoFold operations.
"""

import uuid
import json
import subprocess
import threading
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any, List
from enum import Enum
import logging

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class JobStatus(Enum):
    """Job execution status states."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

class JobManager:
    """Manages asynchronous job execution for RhoFold operations."""

    def __init__(self, jobs_dir: Optional[Path] = None):
        """Initialize job manager.

        Args:
            jobs_dir: Directory to store job data (default: ./jobs)
        """
        self.jobs_dir = jobs_dir or Path(__file__).parent.parent.parent / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._running_jobs: Dict[str, subprocess.Popen] = {}
        logger.info(f"Job manager initialized with jobs directory: {self.jobs_dir}")

    def submit_job(
        self,
        script_path: str,
        args: Dict[str, Any],
        job_name: Optional[str] = None
    ) -> Dict[str, Any]:
        """Submit a new job for background execution.

        Args:
            script_path: Path to the script to run
            args: Arguments to pass to the script
            job_name: Optional name for the job

        Returns:
            Dict with job_id and status
        """
        job_id = str(uuid.uuid4())[:8]
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # Save job metadata
        metadata = {
            "job_id": job_id,
            "job_name": job_name or f"rhofold_job_{job_id}",
            "script": script_path,
            "args": args,
            "status": JobStatus.PENDING.value,
            "submitted_at": datetime.now().isoformat(),
            "started_at": None,
            "completed_at": None,
            "error": None
        }

        self._save_metadata(job_id, metadata)

        # Start job in background
        self._start_job(job_id, script_path, args, job_dir)

        logger.info(f"Job {job_id} submitted: {metadata['job_name']}")

        return {
            "status": "submitted",
            "job_id": job_id,
            "message": f"Job submitted. Use get_job_status('{job_id}') to check progress."
        }

    def _start_job(self, job_id: str, script_path: str, args: Dict, job_dir: Path):
        """Start job execution in background thread."""
        def run_job():
            metadata = self._load_metadata(job_id)
            metadata["status"] = JobStatus.RUNNING.value
            metadata["started_at"] = datetime.now().isoformat()
            self._save_metadata(job_id, metadata)

            logger.info(f"Starting job {job_id}: {metadata['job_name']}")

            try:
                # Determine package manager (prefer mamba over conda)
                import shutil
                pkg_mgr = "mamba" if shutil.which("mamba") else "conda"

                # Build command for RhoFold scripts (need Python 3.7 environment)
                if any(script in script_path for script in ["batch", "single", "msa"]):
                    # RhoFold prediction scripts need env_py37
                    cmd = [pkg_mgr, "run", "-p", "./env_py37", "python", script_path]
                else:
                    # Analysis scripts can use main env
                    cmd = [pkg_mgr, "run", "-p", "./env", "python", script_path]

                # Add arguments
                for key, value in args.items():
                    if value is not None:
                        cmd.extend([f"--{key}", str(value)])

                # Set output directory for job results
                output_dir = job_dir / "results"
                output_dir.mkdir(exist_ok=True)

                # Add output argument if not already specified
                if "output" not in args and "output_dir" not in args:
                    cmd.extend(["--output", str(output_dir)])

                # Run script
                log_file = job_dir / "job.log"
                with open(log_file, 'w') as log:
                    logger.info(f"Executing: {' '.join(cmd)}")
                    process = subprocess.Popen(
                        cmd,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        cwd=str(Path(script_path).parent.parent),  # Run from MCP root
                        env=None  # Use conda/mamba environment
                    )
                    self._running_jobs[job_id] = process
                    process.wait()

                # Update status based on exit code
                if process.returncode == 0:
                    metadata["status"] = JobStatus.COMPLETED.value
                    logger.info(f"Job {job_id} completed successfully")

                    # Create output summary
                    self._create_output_summary(job_id, output_dir)
                else:
                    metadata["status"] = JobStatus.FAILED.value
                    metadata["error"] = f"Process exited with code {process.returncode}"
                    logger.error(f"Job {job_id} failed with exit code {process.returncode}")

            except Exception as e:
                metadata["status"] = JobStatus.FAILED.value
                metadata["error"] = str(e)
                logger.error(f"Job {job_id} failed: {e}")

            finally:
                metadata["completed_at"] = datetime.now().isoformat()
                self._save_metadata(job_id, metadata)
                self._running_jobs.pop(job_id, None)

        thread = threading.Thread(target=run_job, daemon=True)
        thread.start()

    def _create_output_summary(self, job_id: str, output_dir: Path):
        """Create a summary of job outputs."""
        summary = {
            "job_id": job_id,
            "output_directory": str(output_dir),
            "files_created": [],
            "total_size_bytes": 0
        }

        if output_dir.exists():
            for file_path in output_dir.rglob("*"):
                if file_path.is_file():
                    size = file_path.stat().st_size
                    summary["files_created"].append({
                        "path": str(file_path.relative_to(output_dir)),
                        "size_bytes": size
                    })
                    summary["total_size_bytes"] += size

        # Save summary
        summary_file = self.jobs_dir / job_id / "output_summary.json"
        with open(summary_file, 'w') as f:
            json.dump(summary, f, indent=2)

    def get_job_status(self, job_id: str) -> Dict[str, Any]:
        """Get status of a submitted job."""
        metadata = self._load_metadata(job_id)
        if not metadata:
            return {"status": "error", "error": f"Job {job_id} not found"}

        result = {
            "job_id": job_id,
            "job_name": metadata.get("job_name"),
            "status": metadata["status"],
            "submitted_at": metadata.get("submitted_at"),
            "started_at": metadata.get("started_at"),
            "completed_at": metadata.get("completed_at")
        }

        if metadata["status"] == JobStatus.FAILED.value:
            result["error"] = metadata.get("error")

        return result

    def get_job_result(self, job_id: str) -> Dict[str, Any]:
        """Get results of a completed job."""
        metadata = self._load_metadata(job_id)
        if not metadata:
            return {"status": "error", "error": f"Job {job_id} not found"}

        if metadata["status"] != JobStatus.COMPLETED.value:
            return {
                "status": "error",
                "error": f"Job not completed. Current status: {metadata['status']}"
            }

        # Load output summary if available
        job_dir = self.jobs_dir / job_id
        summary_file = job_dir / "output_summary.json"

        if summary_file.exists():
            with open(summary_file) as f:
                summary = json.load(f)
            return {"status": "success", "result": summary}
        else:
            # Fallback: list output directory contents
            output_dir = job_dir / "results"
            if output_dir.exists():
                files = [str(p.relative_to(output_dir)) for p in output_dir.rglob("*") if p.is_file()]
                return {
                    "status": "success",
                    "result": {
                        "output_directory": str(output_dir),
                        "files_created": files
                    }
                }
            else:
                return {"status": "error", "error": "No output files found"}

    def get_job_log(self, job_id: str, tail: int = 50) -> Dict[str, Any]:
        """Get log output from a job."""
        job_dir = self.jobs_dir / job_id
        log_file = job_dir / "job.log"

        if not log_file.exists():
            return {"status": "error", "error": f"Log not found for job {job_id}"}

        try:
            with open(log_file) as f:
                lines = f.readlines()

            if tail > 0:
                lines = lines[-tail:]

            return {
                "status": "success",
                "job_id": job_id,
                "log_lines": lines,
                "total_lines": len(lines)
            }
        except Exception as e:
            return {"status": "error", "error": f"Failed to read log: {e}"}

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        """Cancel a running job."""
        if job_id in self._running_jobs:
            try:
                self._running_jobs[job_id].terminate()
                metadata = self._load_metadata(job_id)
                if metadata:
                    metadata["status"] = JobStatus.CANCELLED.value
                    metadata["completed_at"] = datetime.now().isoformat()
                    self._save_metadata(job_id, metadata)

                logger.info(f"Job {job_id} cancelled")
                return {"status": "success", "message": f"Job {job_id} cancelled"}
            except Exception as e:
                return {"status": "error", "error": f"Failed to cancel job: {e}"}

        return {"status": "error", "error": f"Job {job_id} not running"}

    def list_jobs(self, status: Optional[str] = None) -> Dict[str, Any]:
        """List all jobs, optionally filtered by status."""
        jobs = []
        try:
            for job_dir in self.jobs_dir.iterdir():
                if job_dir.is_dir() and len(job_dir.name) == 8:  # UUID prefix length
                    metadata = self._load_metadata(job_dir.name)
                    if metadata:
                        if status is None or metadata["status"] == status:
                            jobs.append({
                                "job_id": metadata["job_id"],
                                "job_name": metadata.get("job_name"),
                                "status": metadata["status"],
                                "submitted_at": metadata.get("submitted_at")
                            })

            # Sort by submission time (newest first)
            jobs.sort(key=lambda x: x.get("submitted_at", ""), reverse=True)

            return {"status": "success", "jobs": jobs, "total": len(jobs)}
        except Exception as e:
            return {"status": "error", "error": f"Failed to list jobs: {e}"}

    def _save_metadata(self, job_id: str, metadata: Dict):
        """Save job metadata to disk."""
        meta_file = self.jobs_dir / job_id / "metadata.json"
        meta_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(meta_file, 'w') as f:
                json.dump(metadata, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save metadata for job {job_id}: {e}")

    def _load_metadata(self, job_id: str) -> Optional[Dict]:
        """Load job metadata from disk."""
        meta_file = self.jobs_dir / job_id / "metadata.json"
        if meta_file.exists():
            try:
                with open(meta_file) as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Failed to load metadata for job {job_id}: {e}")
        return None

# Global job manager instance
job_manager = JobManager()