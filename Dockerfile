FROM condaforge/miniforge3:24.11.3-2

ENV DEBIAN_FRONTEND=noninteractive
WORKDIR /app

# Single env (/app/env): MCP server + RhoFold model stack. Sync tools import RhoFold
# in-process; the job manager runs prediction scripts with `mamba run -p ./env_py37`,
# so /app/env_py37 is a symlink to the same prefix.
# OpenMM 7.7 keeps the `simtk.openmm` namespace that rhofold/relax/relax.py imports.
RUN mamba create -y -p /app/env -c conda-forge python=3.10 pip openmm=7.7.0 \
    && mamba clean -afy \
    && ln -s /app/env /app/env_py37
RUN /app/env/bin/pip install --no-cache-dir \
      torch==2.0.1 --index-url https://download.pytorch.org/whl/cu118
RUN /app/env/bin/pip install --no-cache-dir \
      "numpy<2" pandas scipy biopython==1.79 einops==0.5.0 ml-collections==0.1.1 dm-tree \
      "huggingface_hub<1" matplotlib tqdm fastmcp==2.14.1 "mcp<2" loguru

# RhoFold source (scripts add MCP_ROOT/repo/RhoFold to sys.path), pinned commit
ARG RHOFOLD_COMMIT=6bdfbda720184409eb682ce08c05d258162ddc48
RUN for i in 1 2 3; do git clone https://github.com/ml4bio/RhoFold /app/repo/RhoFold && break || (rm -rf /app/repo/RhoFold; sleep 5); done \
    && git -C /app/repo/RhoFold checkout ${RHOFOLD_COMMIT} \
    && rm -rf /app/repo/RhoFold/.git

# Bake RhoFold+ weights at the default checkpoint_path (./pretrained/..., cwd=/app)
RUN mkdir -p /app/pretrained \
    && wget -q --tries=3 -O /app/pretrained/rhofold_pretrained_params.pt \
       https://huggingface.co/cuhkaih/rhofold/resolve/main/rhofold_pretrained_params.pt \
    && echo "3adb621978dfcd7ea0dc0edeb520d249f423d61530df85ff58a1fad2f33e5608  /app/pretrained/rhofold_pretrained_params.pt" | sha256sum -c -

COPY --chmod=a+rX src/ ./src/
COPY --chmod=a+rX scripts/ ./scripts/
COPY --chmod=a+rX configs/ ./configs/
COPY --chmod=a+rX examples/ ./examples/

RUN mkdir -p /app/jobs /app/results /app/tmp \
    && chmod a+rwx /app/jobs /app/results /app/tmp

ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/matplotlib \
    NUMBA_CACHE_DIR=/tmp/numba_cache \
    TORCHINDUCTOR_CACHE_DIR=/tmp/torch_cache \
    PATH=/app/env/bin:$PATH
ENTRYPOINT []
CMD ["/app/env/bin/python", "src/server.py"]
