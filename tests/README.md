# NaaVRE E2E Python Tests

## Running Tests

The Python tests in `e2e/e2e-test.py` record browser videos in `videos/`
relative to the working directory. Videos are retained when a test fails and
named after its test function; tests that record multiple pages add a
`-page-N` suffix. In GitHub Actions, failed-test videos are moved to
`tests/e2e/videos/failed/` and uploaded as workflow artifacts. Videos are saved
when each test's browser context closes and may contain sensitive information.

Run the Python E2E tests from the repository root:

```bash
python -m pip install -r tests/requirements.txt
python -m playwright install --with-deps chromium
python -m pytest tests/e2e/e2e-test.py --browser chromium
```

The analysis and containerization tests create notebooks in the configured
workspace. The containerization test also submits cells to the catalogue and
may trigger container image builds. The workflow test containerizes all three
notebook cells, saves a workflow, and submits a run to the workflow engine.
It matches the reference layout: input list -> splitter -> processing -> merger
-> assertion.
Set `E2E_BASE_URL`, `E2E_WORKSPACE_URL`, `E2E_USERNAME`, and `E2E_PASSWORD` to
use a different deployment.
Set `E2E_WORKFLOW_PHASE_TIMEOUT_SECONDS` to increase/decrease how long the
workflow submission test waits for Argo to finish (default: `300`).

Run interactive/headed tests:

```bash
python -m pytest -s tests/e2e/e2e-test.py --headed --browser chromium
```
Use environment variables to target a different deployment and credentials:

```bash
E2E_BASE_URL="https://<host>/vreapp" \
E2E_WORKSPACE_URL="https://<host>/jupyter/user/<user>/lab/workspaces/openlab" \
E2E_OPENLAB_URL="https://<host>/vreapp/vl/openlab" \
E2E_USERNAME="<username>" \
E2E_PASSWORD="<password>" \
python -m pytest tests/e2e/e2e-test.py --browser chromium
```

For slower clusters, increase workflow wait time:

```bash
E2E_WORKFLOW_PHASE_TIMEOUT_SECONDS=900 \
python -m pytest tests/e2e/e2e-test.py --browser chromium
```

## Test Coverage

The following features are covered:

- [x] Basic navigation to VRE app
- [x] Login functionality
- [x] Browse labs
- [x] Create notebook
- [x] Create containers
- [x] Build workflow
- [x] Execute workflow

