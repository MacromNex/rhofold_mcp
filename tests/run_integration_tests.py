#!/usr/bin/env python3
"""
Automated integration test runner for RhoFold MCP server.

This script tests the MCP server functionality by directly calling the tools
and validating their responses.
"""

import sys
import json
import argparse
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

# Add server to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

class MCPTestRunner:
    def __init__(self, server_path: str):
        self.server_path = Path(server_path)
        self.results = {
            "test_date": datetime.now().isoformat(),
            "server_name": "RhoFold",
            "server_path": str(server_path),
            "tests": {},
            "issues": [],
            "summary": {}
        }

    def log_test(self, test_name: str, status: str, **kwargs):
        """Log test result."""
        self.results["tests"][test_name] = {
            "status": status,
            "timestamp": datetime.now().isoformat(),
            **kwargs
        }
        print(f"  {test_name}: {status}")

    def log_issue(self, test_name: str, severity: str, description: str, fix_applied: str = None):
        """Log an issue found during testing."""
        self.results["issues"].append({
            "test": test_name,
            "severity": severity,
            "description": description,
            "fix_applied": fix_applied
        })

    def test_server_startup(self) -> bool:
        """Test that server starts without errors."""
        print("Testing server startup...")
        try:
            from server import mcp
            success = True
            self.log_test("server_startup", "passed",
                         output="Server imports and initializes correctly")
            return success
        except Exception as e:
            self.log_test("server_startup", "failed", error=str(e))
            return False

    def test_tool_availability(self) -> bool:
        """Test that expected tools are available through the MCP registry."""
        print("Testing tool availability...")
        try:
            import asyncio
            import server

            expected_tools = {
                "get_job_status", "get_job_result", "get_job_log", "cancel_job", "list_jobs",
                "predict_rna_structure", "predict_rna_structure_with_msa", "analyze_rna_structures",
                "submit_batch_rna_prediction", "submit_large_sequence_prediction",
                "submit_msa_prediction", "submit_comprehensive_analysis",
                "validate_rna_sequence", "get_example_data_info"
            }
            tools = asyncio.run(server.mcp.list_tools())
            available = {tool.name for tool in tools}
            missing = expected_tools - available
            unexpected = available - expected_tools
            if missing or unexpected:
                self.log_test(
                    "tool_availability", "failed", expected=len(expected_tools),
                    found=len(available), missing=sorted(missing),
                    unexpected=sorted(unexpected),
                )
                return False
            self.log_test("tool_availability", "passed", expected=len(expected_tools), found=len(available))
            return True
        except Exception as e:
            self.log_test("tool_availability", "error", error=str(e))
            return False

    def test_sync_tool(self, tool_name: str, params: dict) -> bool:
        """Invoke a tool through the MCP registry and evaluate its payload."""
        print(f"Testing sync tool: {tool_name}")
        try:
            import asyncio
            import server

            call = asyncio.run(server.mcp.call_tool(tool_name, params))
            result = call.structured_content
            if result is None:
                text = call.content[0].text if call.content else ""
                result = json.loads(text)
            if isinstance(result, dict) and "result" in result:
                result = result["result"]
            if result.get("status") != "success":
                self.log_test(
                    f"sync_tool_{tool_name}", "failed",
                    result_status=result.get("status"),
                    error=result.get("error", "Unknown error"),
                )
                return False
            self.log_test(f"sync_tool_{tool_name}", "passed", result_status="success")
            return True
        except Exception as e:
            self.log_test(f"sync_tool_{tool_name}", "error", error=str(e))
            return False

    def test_examples_availability(self) -> bool:
        """Test that example data is available."""
        print("Testing example data availability...")
        try:
            examples_dir = Path(__file__).resolve().parent.parent / "examples" / "data"
            if not examples_dir.exists():
                self.log_test("examples_availability", "failed",
                             error="Examples directory not found")
                return False

            example_dirs = [d for d in examples_dir.iterdir() if d.is_dir()]
            if len(example_dirs) == 0:
                self.log_test("examples_availability", "failed",
                             error="No example directories found")
                return False

            # Check for FASTA files
            fasta_files = []
            for example_dir in example_dirs[:3]:  # Check first 3
                fasta_file = example_dir / f"{example_dir.name}.fasta"
                if fasta_file.exists():
                    fasta_files.append(str(fasta_file))

            if len(fasta_files) == 0:
                self.log_test("examples_availability", "failed",
                             error="No FASTA files found in examples")
                return False

            self.log_test("examples_availability", "passed",
                         example_dirs=len(example_dirs),
                         fasta_files=len(fasta_files))
            return True

        except Exception as e:
            self.log_test("examples_availability", "error", error=str(e))
            return False

    def test_job_system(self) -> bool:
        """Test basic job management system."""
        print("Testing job management system...")
        try:
            from jobs.manager import job_manager

            # Test job manager initialization
            if not hasattr(job_manager, 'jobs_dir'):
                self.log_test("job_system", "failed",
                             error="Job manager not properly initialized")
                return False

            # Test that jobs directory exists or can be created
            jobs_dir = Path(job_manager.jobs_dir)
            jobs_dir.mkdir(exist_ok=True)

            # Test basic job operations
            jobs = job_manager.list_jobs()
            if not isinstance(jobs, dict):
                self.log_test("job_system", "failed",
                             error="list_jobs() doesn't return dict")
                return False

            self.log_test("job_system", "passed",
                         jobs_dir=str(jobs_dir),
                         existing_jobs=len(jobs.get("jobs", [])))
            return True

        except Exception as e:
            self.log_test("job_system", "error", error=str(e))
            return False

    def run_all_tests(self) -> Dict[str, Any]:
        """Run all tests and return results."""
        print("Starting RhoFold MCP Integration Tests")
        print("=" * 50)

        # Core functionality tests
        tests_passed = 0
        total_tests = 0

        # Test 1: Server startup
        total_tests += 1
        if self.test_server_startup():
            tests_passed += 1

        # Test 2: Tool availability
        total_tests += 1
        if self.test_tool_availability():
            tests_passed += 1

        # Test 3: Examples availability
        total_tests += 1
        if self.test_examples_availability():
            tests_passed += 1

        # Test 4: Job system
        total_tests += 1
        if self.test_job_system():
            tests_passed += 1

        # Test 5: Sample sync tool (validation)
        total_tests += 1
        if self.test_sync_tool("validate_rna_sequence",
                              {"sequence_file": "examples/data/3owzA/3owzA.fasta"}):
            tests_passed += 1

        # Test 6: Example data info
        total_tests += 1
        if self.test_sync_tool("get_example_data_info", {}):
            tests_passed += 1

        # Generate summary
        self.results["summary"] = {
            "total_tests": total_tests,
            "passed": tests_passed,
            "failed": total_tests - tests_passed,
            "pass_rate": f"{tests_passed/total_tests*100:.1f}%" if total_tests > 0 else "N/A",
            "smoke_passed": tests_passed == total_tests,
            # These smoke checks do not cover real prediction or L3 evidence.
            "ready_for_production": False,
        }

        print("\n" + "=" * 50)
        print(f"Tests completed: {tests_passed}/{total_tests} passed ({self.results['summary']['pass_rate']})")
        print(f"Smoke checks passed: {self.results['summary']['smoke_passed']}")

        return self.results

    def generate_report(self) -> str:
        """Generate markdown report."""
        return json.dumps(self.results, indent=2)

def main():
    """Run integration tests and write evidence outside tracked release reports."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-dir", required=True)
    args = parser.parse_args()
    report_dir = Path(args.report_dir).resolve()
    report_dir.mkdir(parents=True, exist_ok=True)

    runner = MCPTestRunner("src/server.py")
    results = runner.run_all_tests()
    json_report = runner.generate_report()
    (report_dir / "step7_integration_raw.json").write_text(json_report, encoding="utf-8")
    (report_dir / "step7_integration.md").write_text(
        generate_markdown_report(results), encoding="utf-8"
    )
    print(f"\nReports saved to: {report_dir}")
    return results["summary"]["smoke_passed"]

def generate_markdown_report(results: Dict[str, Any]) -> str:
    """Generate markdown report from test results."""
    report = f"""# RhoFold MCP Integration Test Results

## Test Information
- **Test Date**: {results['test_date']}
- **Server Name**: {results['server_name']}
- **Server Path**: {results['server_path']}

## Summary

| Metric | Value |
|--------|-------|
| Total Tests | {results['summary']['total_tests']} |
| Passed | {results['summary']['passed']} |
| Failed | {results['summary']['failed']} |
| Pass Rate | {results['summary']['pass_rate']} |
| Smoke Checks Passed | {'✅ Yes' if results['summary']['smoke_passed'] else '❌ No'} |
| Production Ready | ❌ No (requires full real-model and L3 evidence) |

## Detailed Test Results

"""

    for test_name, test_result in results['tests'].items():
        status_icon = "✅" if test_result['status'] == "passed" else "❌" if test_result['status'] == "failed" else "⚠️"
        report += f"### {test_name}\n"
        report += f"- **Status**: {status_icon} {test_result['status'].title()}\n"

        if 'error' in test_result:
            report += f"- **Error**: {test_result['error']}\n"

        for key, value in test_result.items():
            if key not in ['status', 'timestamp', 'error']:
                report += f"- **{key.title()}**: {value}\n"

        report += "\n"

    if results['issues']:
        report += "## Issues Found\n\n"
        for i, issue in enumerate(results['issues'], 1):
            report += f"### Issue #{i:03d}: {issue['description']}\n"
            report += f"- **Test**: {issue['test']}\n"
            report += f"- **Severity**: {issue['severity']}\n"
            if issue.get('fix_applied'):
                report += f"- **Fix Applied**: {issue['fix_applied']}\n"
            report += "\n"

    return report

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
