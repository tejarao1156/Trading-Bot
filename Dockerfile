# The bot, containerised.
#
# `python:3.12-slim` rather than alpine: pandas, numpy, scipy, pyarrow and lxml
# all ship manylinux wheels and none ships a musl wheel, so alpine would build
# every one of them from source -- twenty minutes and a compiler toolchain in
# the image to save a few megabytes.
#
# **tzdata is verified present in this base, not assumed.** Every date in this
# system is the market's date, which is Eastern: `ZoneInfo("America/New_York")`
# is on the path of every price, every expiry and every session boundary, and
# `ZoneInfoNotFoundError` at that depth would not be a crash so much as a bot
# that cannot tell what day it is. Checked in the base image directly:
#
#     docker run --rm python:3.12-slim python -c \
#       "from zoneinfo import ZoneInfo; import datetime as dt; \
#        print(dt.datetime.now(ZoneInfo('America/New_York')))"
#     2026-09-08 17:10:12-04:00
#
# It resolves, and the offset is right. `tzdata` is reinstalled below anyway,
# because that is a property of today's base image and not a promise, and the
# cost of pinning it is one apt package.

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # The container clock stays UTC on purpose. The code never reads the host
    # zone -- it names Eastern explicitly wherever the market's date matters --
    # so setting TZ here would only paper over any place that forgot to, and
    # hide exactly the bug this repository's first rule exists to prevent.
    TZ=UTC

RUN apt-get update \
 && apt-get install --no-install-recommends -y tzdata ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

# A fixed uid/gid, because the durable state lives on a mounted volume and the
# ledger is the product of the run. A container that cannot write its volume is
# a container that trades and remembers nothing, and on a bind mount the uid
# has to match the directory's owner.
ARG UID=10001
ARG GID=10001
RUN groupadd -g "${GID}" tbot && useradd -m -u "${UID}" -g "${GID}" tbot

WORKDIR /app

# Dependencies first, so a source edit does not reinstall pandas.
COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir .

# ---------------------------------------------------------------- runtime
FROM base AS runtime

# The data directory is a mount point, created and owned before the volume is
# attached so a named volume inherits the ownership.
# Dry run ON in the image. Baking `false` into a layer means anyone who runs
# this image places orders by default, including a `docker run` typed to look
# at something. Live trading is a decision the operator makes per deployment,
# in compose or on the command line -- never a property of the artefact.
#
# 0.0.0.0 because uvicorn otherwise binds the container's own loopback and
# `-p 8787:8787` publishes a port nothing listens on: the healthcheck passes,
# because it runs inside the namespace, and only a human trying to open the
# page finds out. Publish it on the host's loopback (`127.0.0.1:8787:8787`),
# not on every interface: the dashboard has no authentication.
ENV TBOT_DATA_DIR=/data \
    TBOT_DRY_RUN=true \
    TBOT_BIND_HOST=0.0.0.0
RUN mkdir -p /data && chown -R tbot:tbot /data /app
VOLUME ["/data"]

USER tbot
EXPOSE 8787

# Cycling, not merely listening. A dashboard that answers 200 while the trading
# loop has stopped is the exact failure this repository has already shipped
# once, so the check reads the heartbeat age rather than the port.
HEALTHCHECK --interval=60s --timeout=10s --start-period=180s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8787/api/status \
      | python -c "import json,sys; d=json.load(sys.stdin); \
                   age=d.get('heartbeat_age_s'); \
                   sys.exit(0 if age is not None and age < 300 else 1)"

ENTRYPOINT ["tbot"]
CMD ["--serve", "--port", "8787"]

# ------------------------------------------------------------------- test
# Built and run in CI, never shipped. `pip install .[dev]` over the runtime
# layer so the suite runs against exactly the dependency set that ships.
FROM base AS test
COPY tests/ ./tests/
COPY scripts/ ./scripts/
RUN pip install --no-cache-dir ".[dev]"
ENV TBOT_DATA_DIR=/tmp/tbot-test
CMD ["python", "-m", "pytest", "tests/", "-q", "-p", "no:warnings"]
