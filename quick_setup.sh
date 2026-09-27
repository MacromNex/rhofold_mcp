#!/bin/bash
# Quick setup script for RhoFold MCP
# RNA 3D structure prediction and analysis using RhoFold+

set -e
cd "$(dirname "$0")"

echo "Setting up RhoFold MCP..."

# Create main conda/mamba environment with Python 3.10
(command -v mamba >/dev/null 2>&1 && mamba create -p ./env python=3.10 -y) || \
(command -v conda >/dev/null 2>&1 && conda create -p ./env python=3.10 -y) || \
(echo "Warning: Neither mamba nor conda found, creating venv instead" && python3 -m venv ./env)

# Install main environment dependencies
./env/bin/pip install fastmcp loguru pandas numpy tqdm
./env/bin/pip install --ignore-installed fastmcp

# Create legacy Python 3.7 environment from RhoFold's environment file
if [ -f repo/RhoFold/envs/environment_linux.yaml ]; then
    (command -v mamba >/dev/null 2>&1 && mamba env create -f repo/RhoFold/envs/environment_linux.yaml -p ./env_py37) || \
    (command -v conda >/dev/null 2>&1 && conda env create -f repo/RhoFold/envs/environment_linux.yaml -p ./env_py37)
fi

# Install RhoFold package in legacy environment
if [ -d repo/RhoFold ]; then
    (command -v mamba >/dev/null 2>&1 && mamba run -p ./env_py37 pip install -e repo/RhoFold/) || \
    (command -v conda >/dev/null 2>&1 && conda run -p ./env_py37 pip install -e repo/RhoFold/)
fi

echo "Setup complete for RhoFold MCP!"
echo "To activate main env: conda activate ./env"
echo "To activate RhoFold env: conda activate ./env_py37"
