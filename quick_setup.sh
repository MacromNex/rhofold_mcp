#!/bin/bash
# Quick setup script for RhoFold MCP
# RNA 3D structure prediction and analysis using RhoFold+

set -euo pipefail
cd "$(dirname "$0")"

echo "Setting up RhoFold MCP..."

RHOFOLD_REPO_URL="https://github.com/ml4bio/RhoFold.git"
RHOFOLD_REPO_COMMIT="6bdfbda720184409eb682ce08c05d258162ddc48"
PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"

if [ -L repo ] || [ -L repo/RhoFold ]; then
    echo "Refusing to use a symlinked repo or repo/RhoFold directory." >&2
    exit 1
fi

if [ ! -f repo/RhoFold/rhofold/rhofold.py ]; then
    echo "RhoFold source not found; fetching pinned upstream..."
    if [ -e repo/RhoFold ]; then
        echo "Refusing to overwrite a non-checkout repo/RhoFold directory." >&2
        exit 1
    fi
    mkdir -p repo
    git clone "$RHOFOLD_REPO_URL" repo/RhoFold
    git -C repo/RhoFold checkout --detach "$RHOFOLD_REPO_COMMIT"
fi

if [ "$(git -C repo/RhoFold rev-parse HEAD 2>/dev/null || true)" != "$RHOFOLD_REPO_COMMIT" ]; then
    git -C repo/RhoFold checkout --detach "$RHOFOLD_REPO_COMMIT"
fi

if [ ! -f repo/RhoFold/rhofold/rhofold.py ]; then
    echo "Pinned RhoFold checkout is incomplete." >&2
    exit 1
fi

if [ -n "$(git -C repo/RhoFold status --porcelain --untracked-files=no)" ]; then
    echo "Pinned RhoFold checkout has tracked modifications; refusing to install." >&2
    exit 1
fi

# Create main conda/mamba environment with Python 3.10
(command -v mamba >/dev/null 2>&1 && mamba create -p ./env python=3.10 -y) || \
(command -v conda >/dev/null 2>&1 && conda create -p ./env python=3.10 -y) || \
(echo "Warning: Neither mamba nor conda found, creating venv instead" && python3 -m venv ./env)

# Install main environment dependencies
./env/bin/pip install --index-url "$PIP_INDEX_URL" -r requirements.txt

# Create legacy Python 3.7 environment from RhoFold's environment file
(command -v mamba >/dev/null 2>&1 && mamba env create -f repo/RhoFold/envs/environment_linux.yaml -p ./env_py37 -y) || \
(command -v conda >/dev/null 2>&1 && conda env create -f repo/RhoFold/envs/environment_linux.yaml -p ./env_py37 -y)

# torch.load(weights_only=True) is the safe checkpoint boundary and exists in
# PyTorch >= 1.13. The historical upstream YAML pins 1.10.2.
(command -v mamba >/dev/null 2>&1 && mamba install -p ./env_py37 -c pytorch -c conda-forge 'pytorch=1.13.1' -y) || \
(command -v conda >/dev/null 2>&1 && conda install -p ./env_py37 -c pytorch -c conda-forge 'pytorch=1.13.1' -y)

# Install RhoFold package in legacy environment
(command -v mamba >/dev/null 2>&1 && mamba run -p ./env_py37 python -m pip install --index-url "$PIP_INDEX_URL" pytest-runner) || \
(command -v conda >/dev/null 2>&1 && conda run -p ./env_py37 python -m pip install --index-url "$PIP_INDEX_URL" pytest-runner)

(command -v mamba >/dev/null 2>&1 && mamba run -p ./env_py37 python -m pip install --index-url "$PIP_INDEX_URL" --no-build-isolation --no-deps -e repo/RhoFold/) || \
(command -v conda >/dev/null 2>&1 && conda run -p ./env_py37 python -m pip install --index-url "$PIP_INDEX_URL" --no-build-isolation --no-deps -e repo/RhoFold/)

echo "Setup complete for RhoFold MCP!"
echo "To activate main env: conda activate ./env"
echo "To activate RhoFold env: conda activate ./env_py37"
