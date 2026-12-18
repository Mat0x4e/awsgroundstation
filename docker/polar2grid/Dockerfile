# Polar2Grid side-by-side trial image (future OPTIONAL render branch "p2g").
#
# Separate from docker/viirs-visualization on purpose: Polar2Grid 3.3 from
# conda-forge runs on Python 3.14, the render image on Python 3.12, and the
# conda env (~1.3 GB) duplicates GDAL/HDF5/rasterio. Keeping them apart keeps
# the render image small and the Python versions unmixed.
#
# GPL RULE (GPL-3.0: polar2grid, satpy):
#   - This image stays in the PRIVATE ECR of this account. It is never
#     published and never shared with a third party (that would be "conveying"
#     and trigger the GPL source/licence obligations).
#   - Polar2Grid/satpy are invoked ONLY as a separate command (the
#     "polar2grid" CLI, from scripts/viirs/p2g_render.sh). Our own Python must
#     never import satpy or polar2grid. tests/test_p2g_render.py enforces this.
#   - Build: docker build -f docker/polar2grid/Dockerfile \
#              --build-arg CMGDEM_SHA256=<full sha256 of CMGDEM.hdf> .
#     (evidence: .agents/tasks/polar2grid-eval/environment.md records only the
#     prefix f33f1f86 and suffix 0604 of the hash; take the full value from
#     the first verified download and pin it. The build FAILS without it.)

FROM mambaorg/micromamba:1.5.10

USER root

# AWS CLI v2 (S3 sync + CloudWatch metrics), same method as the render image.
# The apt package 'time' provides /usr/bin/time -v (max RSS printed by p2g_render.sh after the polar2grid step).
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl unzip ca-certificates time \
    && curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o /tmp/awscliv2.zip \
    && unzip -q /tmp/awscliv2.zip -d /tmp \
    && /tmp/aws/install \
    && rm -rf /tmp/aws /tmp/awscliv2.zip /var/lib/apt/lists/*

# Polar2Grid 3.3.0 from conda-forge (the official CSPP tarball is behind a
# registration login). Pinned. gdal is explicit: p2g_render.sh uses
# gdal_translate for the GeoTIFF -> PNG step (Polar2Grid has no PNG writer).
RUN micromamba create -y -n p2g -c conda-forge \
        polar2grid=3.3.0 \
        satpy=0.60.0 \
        gdal \
    && micromamba clean -a -y

# CMGDEM.hdf (124 MB, CREFL/Rayleigh DEM) is NOT in the conda package and the
# URL baked into satpy 0.60.0 returns 404. Fetch from the current location and
# verify the pinned hash; fail the build on mismatch.
ARG CMGDEM_SHA256
ARG CMGDEM_URL=https://bin.ssec.wisc.edu/pub/CSPP/p2g/data/CMGDEM.hdf
ENV SATPY_DATA_DIR=/opt/satpy_data
RUN test -n "${CMGDEM_SHA256}" \
    && mkdir -p "${SATPY_DATA_DIR}/modifiers" \
    && curl -fL -o "${SATPY_DATA_DIR}/modifiers/CMGDEM.hdf" "${CMGDEM_URL}" \
    && echo "${CMGDEM_SHA256}  ${SATPY_DATA_DIR}/modifiers/CMGDEM.hdf" | sha256sum -c -

# Make the env's binaries (polar2grid, gdal_translate) the default commands.
ENV PATH=/opt/conda/envs/p2g/bin:${PATH}

# Pipeline scripts (shell only; no Python of ours runs in this image).
COPY scripts/ /opt/scripts/
RUN chmod +x /opt/scripts/viirs/p2g_render.sh

# Full-pass RGBs need 12-16+ GB (estimate): run on the 30 GiB render queue.
# Batch job command: ["/bin/bash", "/opt/scripts/viirs/p2g_render.sh"]
