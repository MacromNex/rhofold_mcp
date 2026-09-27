# Manual Test Session for RhoFold MCP Server

Since the MCP server was registered after this Claude Code session started, the tools are not available in the current session. However, we can document the expected test session for a fresh Claude Code session.

## Test Session Instructions

### Prerequisites
1. Start a fresh Claude Code session after registering the MCP server
2. Verify RhoFold tools are available by asking Claude about available tools

### Test 1: Tool Discovery
**Prompt**: "What MCP tools are available from RhoFold? Give me a brief description of each."

**Expected Response**: Should list all 14 tools:
- Job Management: get_job_status, get_job_result, get_job_log, cancel_job, list_jobs
- Sync Tools: predict_rna_structure, predict_rna_structure_with_msa, analyze_rna_structures
- Submit Tools: submit_batch_rna_prediction, submit_large_sequence_prediction, submit_msa_prediction, submit_comprehensive_analysis
- Utilities: validate_rna_sequence, get_example_data_info

### Test 2: Basic Validation
**Prompt**: "Use the validate_rna_sequence tool to check the file examples/data/3owzA/3owzA.fasta"

**Expected Response**:
```json
{
  "status": "success",
  "sequence_length": 86,
  "sequence_preview": "GGCUCUGGAGAGAACCGUUUAAUCGGUCGCCGAAGGAGCAAGCUCUGCGGAA...",
  "valid": true
}
```

### Test 3: Example Data Discovery
**Prompt**: "Use get_example_data_info to show me what example datasets are available"

**Expected Response**: List of 16 example directories with FASTA files and MSA availability information.

### Test 4: Simple Structure Prediction
**Prompt**: "Use predict_rna_structure with input_file='examples/data/3owzA/3owzA.fasta' and output_file='test_output/3owzA_prediction'"

**Expected Response**: Should execute prediction and return paths to predicted structure files.

### Test 5: Job Submission
**Prompt**: "Submit a batch RNA prediction using submit_batch_rna_prediction with input_dir='examples/data' and max_sequences=2"

**Expected Response**:
```json
{
  "status": "submitted",
  "job_id": "batch_rna_prediction_xxxxx",
  "message": "Job submitted. Use get_job_status('job_id') to check progress."
}
```

### Test 6: Job Monitoring
**Prompt**: "Check the status of job [job_id] using get_job_status"

**Expected Response**: Job status with timing information and current progress.

### Test 7: Error Handling
**Prompt**: "Try running validate_rna_sequence with a non-existent file '/fake/nonexistent.fasta'"

**Expected Response**:
```json
{
  "status": "error",
  "error": "File not found: /fake/nonexistent.fasta"
}
```

## Verification Checklist

- [ ] Server appears in tool list
- [ ] validate_rna_sequence works with valid file
- [ ] get_example_data_info returns example information
- [ ] predict_rna_structure executes successfully
- [ ] submit_batch_rna_prediction returns job_id
- [ ] get_job_status shows job progress
- [ ] Error handling returns structured errors
- [ ] All 14 tools are discoverable
- [ ] Job management workflow complete

## Success Criteria

The integration is successful if:
1. All 14 tools are discoverable by Claude
2. Sync tools execute within reasonable time (< 5 minutes)
3. Submit tools return job IDs for tracking
4. Job management functions work correctly
5. Error handling provides useful feedback
6. Example data is accessible and valid

## Issues to Watch For

1. **Path Resolution**: Ensure relative paths work correctly
2. **Environment Issues**: Verify Python environment is properly activated
3. **Missing Dependencies**: Check for ImportError messages in responses
4. **Permission Issues**: Verify file access permissions
5. **Job Directory**: Ensure jobs directory is writable