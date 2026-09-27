# RhoFold MCP Integration Test Prompts

## Tool Discovery Tests

### Prompt 1: List All Tools
"What MCP tools are available from RhoFold? Give me a brief description of each."

Expected: Should list all 12 tools with descriptions.

### Prompt 2: Tool Details
"Explain how to use the predict_rna_structure tool, including all parameters."

Expected: Detailed explanation of the sync prediction tool.

## Sync Tool Tests

### Prompt 3: Basic Validation
"Use validate_rna_sequence to check the file examples/data/3owzA/3owzA.fasta"

Expected: Returns validation results with sequence info.

### Prompt 4: Example Data Info
"Use get_example_data_info to show me what example datasets are available"

Expected: Lists all available example data with file paths.

### Prompt 5: Single Sequence Prediction
"Use predict_rna_structure with input_file='examples/data/3owzA/3owzA.fasta' and output_file='test_output/3owzA_test'"

Expected: Executes prediction and returns results.

### Prompt 6: MSA Prediction (if MSA available)
"Use predict_rna_structure_with_msa for examples/data/3owzA/3owzA.fasta with msa examples/data/3owzA/3owzA.a3m"

Expected: Runs MSA-based prediction if .a3m file exists.

### Prompt 7: Structure Analysis
"Use analyze_rna_structures on the directory test_output/3owzA_test"

Expected: Analyzes predicted structures.

### Prompt 8: Error Handling - Invalid File
"Try running validate_rna_sequence with a non-existent file '/fake/nonexistent.fasta'"

Expected: Returns structured error message.

### Prompt 9: Error Handling - Invalid Parameters
"Use predict_rna_structure with input_file='examples/data/3owzA/3owzA.fasta' and relax_steps=-100"

Expected: Handles invalid parameter gracefully.

## Submit API Tests

### Prompt 10: Submit Long Task
"Submit a batch RNA prediction using submit_batch_rna_prediction with input_dir='examples/data' and max_sequences=2"

Expected: Returns job_id for tracking.

### Prompt 11: Check Job Status
"Check the status of job <job_id> using get_job_status"

Expected: Returns current job status with timestamps.

### Prompt 12: Get Results (when complete)
"Get the results of job <job_id> using get_job_result"

Expected: Returns actual results when job completes.

### Prompt 13: View Logs
"Show me the last 20 lines of logs for job <job_id> using get_job_log"

Expected: Returns recent log entries.

### Prompt 14: List All Jobs
"List all jobs with status 'completed' using list_jobs"

Expected: Shows filtered job list.

### Prompt 15: Submit Large Sequence
"Submit a large sequence prediction using submit_large_sequence_prediction with input_file='examples/data/3owzA/3owzA.fasta'"

Expected: Submits job for background processing.

### Prompt 16: Cancel Job (if applicable)
"Cancel the running job <job_id> using cancel_job"

Expected: Cancels job gracefully.

## Batch Processing Tests

### Prompt 17: Batch Processing Directory
"Submit batch processing for directory examples/data with submit_batch_rna_prediction, limit max_sequences to 3"

Expected: Processes multiple files in one job.

### Prompt 18: Submit Comprehensive Analysis
"Submit comprehensive analysis using submit_comprehensive_analysis for results from previous batch job"

Expected: Analyzes batch results.

## End-to-End Scenarios

### Prompt 19: Full Workflow - Small Sequence
"I have an RNA sequence in examples/data/3owzA/3owzA.fasta. First validate it, then predict its structure, and finally analyze the results."

Expected: Complete workflow execution.

### Prompt 20: Full Workflow - Batch Processing
"Process all RNA sequences in examples/data directory:
1. First get info about available examples
2. Submit batch prediction for the first 3 sequences
3. Monitor progress until complete
4. Analyze the results"

Expected: Multi-step workflow with monitoring.

### Prompt 21: Conditional Processing
"Check examples/data/3owzA/3owzA.fasta. If the sequence is longer than 100 nucleotides, submit it for batch processing. Otherwise, predict it directly."

Expected: Conditional logic based on sequence properties.

### Prompt 22: Error Recovery
"Submit a structure prediction job. If it fails, show me the error log and suggest what might be wrong."

Expected: Error handling and diagnosis.

### Prompt 23: Comparison Task
"Predict structures for examples/data/3owzA/3owzA.fasta and examples/data/3owzB/3owzB.fasta, then compare their analysis results."

Expected: Comparative analysis workflow.

### Prompt 24: Progress Monitoring
"Submit a batch prediction for examples/data directory. Check the progress every 30 seconds until it completes, then show me the final results."

Expected: Long-running job monitoring.

### Prompt 25: Resource Management
"List all running jobs, show their logs, and cancel any that have been running for more than 10 minutes."

Expected: Job management operations.

## Advanced Integration Tests

### Prompt 26: Chain Operations
"Submit batch prediction, and when it completes automatically submit comprehensive analysis of the results."

Expected: Chained asynchronous operations.

### Prompt 27: Multiple Job Tracking
"Submit 3 different jobs: single prediction, batch prediction, and comprehensive analysis. Track all of them and report when each completes."

Expected: Multiple job management.

### Prompt 28: Error Scenarios
"Test error handling by submitting jobs with various invalid parameters and show how the system responds to each."

Expected: Comprehensive error handling testing.

## Performance Validation

### Prompt 29: Timing Test
"Time how long it takes to validate a sequence, predict a small structure, and get job status."

Expected: Performance metrics for sync operations.

### Prompt 30: Resource Usage
"Submit several jobs and monitor their resource usage through the logs."

Expected: Resource monitoring capabilities.

---

## Test Categories Summary

- **Tool Discovery**: 2 prompts
- **Sync Tools**: 7 prompts
- **Submit API**: 7 prompts
- **Batch Processing**: 2 prompts
- **End-to-End**: 7 prompts
- **Advanced Integration**: 3 prompts
- **Performance**: 2 prompts

**Total: 30 test prompts**

---

## Expected Response Patterns

### Successful Sync Tool
```json
{
  "status": "success",
  "result": { ... },
  "execution_time": "X.X seconds"
}
```

### Successful Job Submission
```json
{
  "status": "submitted",
  "job_id": "abc12345",
  "message": "Job submitted. Use get_job_status('abc12345') to check progress."
}
```

### Job Status Response
```json
{
  "job_id": "abc12345",
  "status": "running",
  "submitted_at": "2024-01-01T12:00:00Z",
  "started_at": "2024-01-01T12:00:05Z",
  "progress": "Step 2/5: Processing sequence..."
}
```

### Error Response
```json
{
  "status": "error",
  "error": "File not found: /path/to/file",
  "error_code": "FILE_NOT_FOUND"
}
```