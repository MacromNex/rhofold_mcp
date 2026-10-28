# RhoFold MCP Integration Test Results

## Test Information
- **Test Date**: 2026-10-28T23:59:22.529429
- **Server Name**: RhoFold
- **Server Path**: src/server.py

## Summary

| Metric | Value |
|--------|-------|
| Total Tests | 6 |
| Passed | 6 |
| Failed | 0 |
| Pass Rate | 100.0% |
| Ready for Production | ❌ No (historical smoke only) |

## Detailed Test Results

### server_startup
- **Status**: ✅ Passed
- **Output**: Server imports and initializes correctly

### tool_availability
- **Status**: ✅ Passed
- **Expected**: 14
- **Found**: 14

### examples_availability
- **Status**: ✅ Passed
- **Example_Dirs**: 16
- **Fasta_Files**: 3

### job_system
- **Status**: ✅ Passed
- **Jobs_Dir**: /data1024/macromnex/mcp/rhofold_mcp/jobs
- **Existing_Jobs**: 0

### sync_tool_validate_rna_sequence
- **Status**: ✅ Passed
- **Result_Status**: success

### sync_tool_get_example_data_info
- **Status**: ✅ Passed
- **Result_Status**: success

