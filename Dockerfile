# One image for both the API and the workers.
#
# simc is compiled from GitHub source at an exact commit (SIMC_REF), the same way
# the official simulationcraftorg/simc image is built. The Docker Hub nightlies
# stopped updating in Oct 2026, so building from source is how to get current
# game data. scripts/update_simc.sh picks the newest commit and rebuilds.

# ---- build simc ------------------------------------------------------------
FROM alpine:latest AS simc
ARG SIMC_REF=midnight
ARG BUILD_THREADS=4
# 1 = profile-guided build: compiles twice, faster sims. 0 = one plain optimized
# build, roughly half the build time.
ARG PGO=1
# Set to 1 to tune for this machine's CPU (faster, but the image then only runs on
# CPUs with the same instruction sets; leave empty if you'll move it to a server).
ARG MARCH_NATIVE=

RUN apk add --no-cache git make g++ clang clang-dev llvm compiler-rt lld ccache

WORKDIR /src
# Fetch just the one commit (a full SHA) or branch head.
RUN git init -q && \
    git fetch -q --depth 1 https://github.com/simulationcraft/simc.git "${SIMC_REF}" && \
    git checkout -q FETCH_HEAD && \
    git log --oneline -1

# ccache keeps compiled objects in a BuildKit cache that survives between builds,
# so an update only recompiles the files that changed. (The final PGO pass uses a
# fresh profile each time, so it still recompiles everything.)
ENV CCACHE_DIR=/ccache CCACHE_MAXSIZE=5G CCACHE_COMPILERCHECK=content \
    CCACHE_BASEDIR=/src CCACHE_NOHASHDIR=1 CCACHE_SLOPPINESS=time_macros,include_file_mtime,include_file_ctime
RUN --mount=type=cache,target=/ccache \
    set -e; \
    build() { make -C engine release CXX="ccache clang++" -j${BUILD_THREADS} LTO_THIN=1 \
              SC_NO_NETWORKING=1 MARCH_NATIVE=${MARCH_NATIVE} "$@"; }; \
    if [ "${PGO}" = "1" ]; then \
      build LLVM_PGO_GENERATE=1; \
      LLVM_PROFILE_FILE="/tmp/pgo-%p.profraw" ./engine/simc CI.simc single_actor_batch=1 iterations=100 >/dev/null; \
      llvm-profdata merge -output=engine/code.profdata /tmp/pgo-*.profraw; \
      make -C engine clean; \
      build LLVM_PGO_USE=./code.profdata; \
    else \
      build; \
    fi; \
    ccache -s | grep -iE "hits|misses" || true; \
    ./engine/simc | head -1

# Item types (two-handers, armor types) from this exact commit's item data,
# used by Top Gear's weapon and class rules.
# (python3 is installed here, after the compile, so adding it doesn't invalidate that cache.)
RUN apk add --no-cache python3
COPY scripts/extract_item_data.py scripts/extract_tier_sets.py /tools/
RUN python3 /tools/extract_item_data.py engine/dbc/generated/item_data.inc /src/item_data.json && \
    python3 /tools/extract_tier_sets.py engine/dbc/generated/item_set_bonus.inc \
        engine/dbc/generated/item_data.inc /src/tier_sets.json

# ---- runtime ---------------------------------------------------------------
FROM python:3.13-alpine

ARG SIMC_REF=midnight
ENV SIMC_REF=${SIMC_REF} \
    SIMC_RUNNER=local \
    SIMC_PATH=/opt/simc/simc \
    SIMC_ITEM_DATA=/opt/simc/item_data.json \
    SIMC_TIER_SETS=/opt/simc/tier_sets.json \
    PYTHONUNBUFFERED=1

RUN apk add --no-cache libgcc libstdc++
COPY --from=simc /src/engine/simc /opt/simc/simc
COPY --from=simc /src/item_data.json /src/tier_sets.json /opt/simc/

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# Files keep their host permissions when copied; make sure the non-root user can read them.
RUN chmod -R a+rX /srv /opt/simc

RUN adduser -D -H sim && /opt/simc/simc | head -1 && \
    mkdir -p /data/blizzard && chown sim /data/blizzard
USER sim

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
