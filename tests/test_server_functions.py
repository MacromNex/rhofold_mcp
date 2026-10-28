#!/usr/bin/env python3
"""
Direct server function testing without MCP wrapper.
"""

import sys
import os
from pathlib import Path

# Add paths
current_dir = Path(__file__).parent.parent
sys.path.insert(0, str(current_dir / "src"))
sys.path.insert(0, str(current_dir))

def test_validate_function():
    """Test the validate function directly."""
    print("Testing validate_rna_sequence function...")

    import asyncio
    import json
    import server

    sequence_file = Path(__file__).parent.parent / "examples/data/3owzA/3owzA.fasta"
    call = asyncio.run(
        server.mcp.call_tool(
            "validate_rna_sequence", {"sequence_file": str(sequence_file)}
        )
    )
    result = call.structured_content or json.loads(call.content[0].text)
    assert result["status"] == "success"
    assert result["valid"] is True
    assert result["sequence_length"] == 88

def test_example_data_function():
    """Test the example data function directly."""
    print("\nTesting get_example_data_info function...")

    import asyncio
    import json
    import server

    call = asyncio.run(server.mcp.call_tool("get_example_data_info", {}))
    result = call.structured_content or json.loads(call.content[0].text)
    assert result["status"] == "success"
    assert result["total_examples"] == 16
    assert len(result["examples"]) == 16

def test_job_manager():
    """Test job manager functionality."""
    print("\nTesting job manager...")

    from jobs.manager import JobManager

    manager = JobManager(Path(__file__).parent.parent / "jobs")
    jobs = manager.list_jobs()
    assert jobs.get("status") == "success"
    assert isinstance(jobs.get("jobs"), list)

if __name__ == "__main__":
    print("Testing RhoFold Server Functions Directly")
    print("=" * 50)

    tests_passed = 0
    total_tests = 3

    for test in (test_validate_function, test_example_data_function, test_job_manager):
        try:
            test()
            tests_passed += 1
        except Exception as exc:
            print(f"FAIL: {test.__name__}: {exc}")

    print("\n" + "=" * 50)
    print(f"Direct function tests: {tests_passed}/{total_tests} passed")

    if tests_passed == total_tests:
        print("✅ All core functions working correctly")
        print("The MCP server should work properly when loaded in a fresh Claude Code session")
    else:
        print("❌ Some issues found in core functions")
