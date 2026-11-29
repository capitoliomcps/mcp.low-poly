"""A background render process, independent of a single MCP tool request."""

import argparse
import os
from pathlib import Path

from render_jobs import JobStore, execute_job


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--revision-dir", required=True)
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    workspace, revision_dir = Path(args.workspace), Path(args.revision_dir)
    # Validate the job and its scope before importing the renderer or touching any scene.
    JobStore(workspace)._read(revision_dir, args.job_id)
    os.environ["LOW_POLY_WORKSPACE_DIR"] = str(workspace)
    def render(arguments, progress):
        from server import perform_render_job
        return perform_render_job(arguments, progress)
    execute_job(workspace, revision_dir, args.job_id, render)


if __name__ == "__main__":
    main()
