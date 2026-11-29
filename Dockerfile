FROM node:22-bookworm-slim

ENV PATH="/opt/venv/bin:${PATH}" \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    LOW_POLY_WORKSPACE_DIR=/workspace \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY package.json package-lock.json requirements.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg python3 python3-venv \
    && python3 -m venv /opt/venv \
    && pip install --no-cache-dir -r requirements.txt \
    && npm ci \
    && ./node_modules/.bin/playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir /workspace \
    && chown node:node /workspace

COPY server.py scene_spec.py references.py direction.py direction_method.py composition.py architecture.py architecture_spec.py architecture_volume.py crowds.py crowd_spec.py asset_rules.py choreography.py choreography_spec.py functional_spaces.py paths.py help_guide.py updates.py projects.py appearance.py camera_moves.py camera_library.json trajectories.py RELEASE_NOTES.md ./
COPY examples ./examples
COPY templates ./templates
COPY scripts ./scripts
COPY web ./web

USER node
ENTRYPOINT ["python3", "/app/server.py"]
