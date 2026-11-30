# RhoFold MCP

**RNA 3D structure prediction with RhoFold+ via Docker**

An MCP (Model Context Protocol) server for RNA 3D structure prediction using the RhoFold+ deep learning model. The RhoFold+ weights are baked into the image:
- Predict RNA 3D structures from a sequence plus a multiple sequence alignment (MSA)
- Single-sequence and batch prediction modes
- Secondary structure (CT), confidence (pLDDT), and unrelaxed/Amber-relaxed PDB outputs
- Analyze and validate predicted structures
- Background job submission and tracking for long-running predictions

## Quick Start with Docker

### Approach 1: Pull Pre-built Image from GitHub
```bash
docker pull ghcr.io/macromnex/rhofold_mcp:latest
claude mcp add rhofold -- docker run -i --rm --user `id -u`:`id -g` --gpus all --ipc=host -v `pwd`:`pwd` ghcr.io/macromnex/rhofold_mcp:latest
```

### Approach 2: Build Docker Image Locally
```bash
git clone https://github.com/MacromNex/rhofold_mcp.git
cd rhofold_mcp
docker build -t rhofold_mcp:latest .
claude mcp add rhofold -- docker run -i --rm --user `id -u`:`id -g` --gpus all --ipc=host -v `pwd`:`pwd` rhofold_mcp:latest
```

**Note:** Run from your project directory; `` `pwd` `` is mounted so the server can read your inputs and write outputs.
Use absolute paths under that directory for input and output files.
RhoFold+ weights (`rhofold_pretrained_params.pt`, from Hugging Face `cuhkaih/rhofold`) are baked into the image. Pass `device="cuda:0"` to use the GPU (the tools default to CPU).

**Requirements:**
- Docker with GPU support (`nvidia-docker` or Docker with NVIDIA runtime)
- Claude Code installed

**About the Docker Flags:**
- `-i` — Interactive mode for Claude Code
- `--rm` — Automatically remove container after exit
- `` --user `id -u`:`id -g` `` — Runs the container as your current user, so output files are owned by you (not root)
- `--gpus all` — Grants access to all available GPUs
- `--ipc=host` — Uses host IPC namespace for better performance
- `-v` — Mounts your project directory so the container can access your data

---

## Verify Installation

After adding the MCP server, you can verify it's working:

```bash
# List registered MCP servers
claude mcp list

# You should see 'rhofold' in the output
```

In Claude Code, you can now use all 14 RhoFold tools:
- `predict_rna_structure` — Predict RNA 3D structure from a single sequence
- `predict_rna_structure_with_msa` — Predict RNA 3D structure using a multiple sequence alignment
- `analyze_rna_structures` — Analyze and validate RNA structures from RhoFold outputs
- `validate_rna_sequence` — Validate RNA sequence file format and contents
- `get_example_data_info` — List available example datasets for testing
- `submit_batch_rna_prediction` — Submit batch RNA structure prediction as a background job
- `submit_large_sequence_prediction` — Submit single-sequence prediction for very large sequences as a background job
- `submit_msa_prediction` — Submit MSA-based prediction as a background job
- `submit_comprehensive_analysis` — Submit comprehensive structure analysis as a background job
- `get_job_status` — Get the status of a submitted job
- `get_job_result` — Get the results of a completed job
- `get_job_log` — Get log output from a running or completed job
- `cancel_job` — Cancel a running job
- `list_jobs` — List all submitted jobs

---

## Next Steps

- **Detailed documentation**: See [detail.md](detail.md) for comprehensive guides on:
  - Local conda environment setup (alternative to Docker)
  - Standalone scripts for single-sequence, MSA, and batch prediction and structure analysis
  - Full tool reference and example prompts
  - Demo data and configuration files
  - Performance guidelines and citation

---

## Usage Examples

Once registered, you can use the RhoFold tools directly in Claude Code. Here are some common workflows:

### Example 1: MSA-Based Structure Prediction

```
I have an RNA sequence in /path/to/rna.fasta and its alignment in /path/to/rna.a3m. Use predict_rna_structure_with_msa on device cuda:0 with relax_steps 100 and save the output to /path/to/results/rna_msa/. Report the average pLDDT and list the output files.
```

### Example 2: Analyze Predicted Structures

```
Use analyze_rna_structures on /path/to/results/ to assess the RhoFold outputs there, save the report to /path/to/results/analysis.json with CSV export enabled, and tell me which structures have the highest confidence.
```

### Example 3: Validate Input Before Predicting

```
Use validate_rna_sequence to check /path/to/rna.fasta, then use get_example_data_info to show me which example sequences and MSAs are bundled for testing.
```

---

## Troubleshooting

**Docker not found?**
```bash
docker --version  # Install Docker if missing
```

**GPU not accessible?**
- Ensure NVIDIA Docker runtime is installed
- Check with `docker run --gpus all ubuntu nvidia-smi`
- Tools default to `device="cpu"`; pass `device="cuda:0"` to use the GPU

**Claude Code not found?**
```bash
# Install Claude Code
npm install -g @anthropic-ai/claude-code
```

**`predict_rna_structure` fails with "name 'numpy' is not defined"?**
- Known limitation: single-sequence prediction is broken in this server. Use `predict_rna_structure_with_msa` instead (an MSA in A3M format is required).

**`submit_*` jobs exit with "unrecognized arguments"?**
- Known limitation: the job manager passes `--relax_steps` (and `--export_csv True`), which the scripts reject, so all four `submit_*` tools fail. Run the synchronous tools instead.

**Prediction is slow?**
- Amber relaxation runs on CPU with OpenMM inside the image. Use a small `relax_steps` (e.g. 100) for long RNAs.

---

## License

Based on [RhoFold](https://github.com/ml4bio/RhoFold) — Apache 2.0
