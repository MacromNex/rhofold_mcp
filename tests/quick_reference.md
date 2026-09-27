# RhoFold MCP Quick Reference

## Installation Commands

```bash
# Navigate to rhofold_mcp directory
cd /path/to/rhofold_mcp

# Register with Claude Code
claude mcp add RhoFold -- $(which python) $(pwd)/src/server.py

# Verify
claude mcp list | grep RhoFold
# Should show: RhoFold: ... - ✓ Connected
```

## First Time Testing

Start a **new Claude Code session** and try:

```
"What RhoFold tools are available?"
```

Expected: List of 14 tools with descriptions.

## Quick Test Commands

### 1. Basic Validation
```
"Validate the RNA sequence in examples/data/3owzA/3owzA.fasta"
```

### 2. Show Examples
```
"Show me available example datasets using get_example_data_info"
```

### 3. Simple Prediction
```
"Predict the structure of examples/data/3owzA/3owzA.fasta"
```

### 4. Submit Batch Job
```
"Submit batch prediction for examples/data directory with max_sequences=2"
```

### 5. Check Job Status
```
"Check the status of job [job_id]"
```

## Tool Categories

| Type | Tools | Use Case |
|------|-------|----------|
| **Job Mgmt** | get_job_status, get_job_result, get_job_log, cancel_job, list_jobs | Track background jobs |
| **Sync Predict** | predict_rna_structure, predict_rna_structure_with_msa | Fast single predictions |
| **Analysis** | analyze_rna_structures, validate_rna_sequence | Structure validation |
| **Submit Jobs** | submit_batch_rna_prediction, submit_large_sequence_prediction | Background processing |
| **Utilities** | get_example_data_info | Dataset discovery |

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Tools not visible | Restart Claude Code session |
| Server not connected | Run `claude mcp list` to check |
| File not found | Use absolute paths |
| Prediction fails | Check with `get_job_log` |

## File Paths

All paths relative to MCP server directory:
- Examples: `examples/data/3owzA/3owzA.fasta`
- Output: Will be created in specified output directories
- Jobs: Stored in `jobs/` directory

## Success Criteria

✅ Tools discoverable in Claude
✅ Validation works with example files
✅ Structure prediction executes
✅ Job submission returns job_id
✅ Job status tracking works
✅ Error handling is informative

---

**Ready for production use!** 🚀