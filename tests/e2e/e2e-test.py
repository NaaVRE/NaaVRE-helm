import json
import os
import re
import uuid
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from playwright.sync_api import Page, expect

APP_URL = os.getenv("E2E_BASE_URL", "https://naavre-dev.minikube.test/vreapp")
JUPYTER_WORKSPACE_URL = os.getenv(
    "E2E_WORKSPACE_URL",
    "https://naavre-dev.minikube.test/jupyter/user/user/lab/workspaces/openlab",
)
OPENLAB_URL = os.getenv("E2E_OPENLAB_URL", APP_URL.rstrip("/") + "/vl/openlab")
USERNAME = os.getenv("E2E_USERNAME", "user")
PASSWORD = os.getenv("E2E_PASSWORD", "user")
WORKFLOW_PHASE_TIMEOUT_SECONDS = int(os.getenv("E2E_WORKFLOW_PHASE_TIMEOUT_SECONDS", "300"))
VIDEO_DIR = Path("tests/e2e/videos")
FAILED_VIDEO_DIR = VIDEO_DIR / "failed"

notebook_code = {
    'cell1': "# input-list\n\nstr_list = ['a', 'b', 'c', 'd', 'e',"
             " 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o', "
             "'p','q']",
    'cell2': "# str-parallel-processing\n\nnew_lines = []\n"
             "for line in str_list:\n    line += '_processed'"
             "\n    print(line)\n    new_lines.append(line)",
    'cell3': "# assert-new-lines\n"
             "\nassert new_lines == ['a_processed', 'b_processed', "
             "'c_processed','d_processed', 'e_processed', 'f_processed',"
                     "'g_processed', 'h_processed', 'i_processed',"
                     "'j_processed', 'k_processed', 'l_processed',"
                     "'m_processed', 'n_processed', 'o_processed',"
                     "'p_processed', 'q_processed']"}

@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {
        **browser_context_args,
        "ignore_https_errors": True,
        "record_video_dir": str(VIDEO_DIR),
    }


def _is_github_actions() -> bool:
    return os.getenv("GITHUB_ACTIONS", "").lower() == "true"


def _sanitize_test_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-") or "test"


def _next_available_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(2, 1000):
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Unable to generate unique video filename for {path.name}")


@pytest.hookimpl
def pytest_runtest_setup(item):
    if not _is_github_actions():
        return
    VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    item._video_files_before = {path.resolve() for path in VIDEO_DIR.glob("*.webm")}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)
    if not _is_github_actions() or report.when != "teardown":
        return
    test_report = getattr(item, "rep_call", None)
    if not test_report or not test_report.failed:
        return
    previous_files = getattr(item, "_video_files_before", set())
    new_files = [
        path for path in sorted(VIDEO_DIR.glob("*.webm"))
        if path.resolve() not in previous_files
    ]
    if not new_files:
        return
    FAILED_VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    base_name = _sanitize_test_name(item.name)
    multiple_files = len(new_files) > 1
    for index, source in enumerate(new_files, start=1):
        suffix = f"-page-{index}" if multiple_files else ""
        destination = FAILED_VIDEO_DIR / f"{base_name}{suffix}{source.suffix}"
        source.rename(_next_available_path(destination))


@pytest.fixture
def authenticated_page(page: Page) -> Page:
    page.goto(APP_URL)
    page.get_by_role("link", name="Login", exact=True).click()
    page.get_by_role("textbox", name="Username or email").fill(USERNAME)
    page.get_by_role("textbox", name="Password").fill(PASSWORD)
    page.get_by_role("textbox", name="Password").press("Enter")
    expect(page.get_by_text("Logged in as")).to_be_visible()

    page.goto(OPENLAB_URL)
    expect(page.get_by_role("button", name="Start Virtual Lab")).to_be_visible()
    return page


@pytest.fixture
def workspace_page(authenticated_page: Page) -> Page:
    with authenticated_page.expect_popup() as popup:
        authenticated_page.get_by_role("button", name="Start Virtual Lab").click()

    workspace = popup.value
    workspace.goto(JUPYTER_WORKSPACE_URL)

    lab_menu = workspace.get_by_role("menuitem", name="File", exact=True)
    launch = workspace.get_by_role("button", name="Launch Server")
    start = workspace.get_by_role("form").get_by_role("button", name="Start", exact=True)

    # JupyterLab already up, or the hub asks us to launch the server
    expect(lab_menu.or_(launch).or_(start)).to_be_visible(timeout=60_000)
    if launch.is_visible():
        launch.click()
        expect(lab_menu.or_(start)).to_be_visible(timeout=60_000)
    # Server Options form: the openlab profile is preselected
    if start.is_visible():
        start.click()

    # Spawn can be slow on a cold CI cluster
    expect(lab_menu).to_be_visible(timeout=600_000)
    workspace.goto(JUPYTER_WORKSPACE_URL)
    expect(lab_menu).to_be_visible(timeout=60_000)
    return workspace


@pytest.fixture
def notebook_page(workspace_page: Page) -> Page:
    workspace_page.get_by_role("menuitem", name="File", exact=True).click()
    workspace_page.get_by_role("menuitem", name="New Launcher").click()
    workspace_page.locator('.jp-LauncherCard[data-category="Notebook"]').get_by_title(
        "Python [conda env:vanilla]", exact=True
    ).click()
    expect(workspace_page.get_by_role("textbox").first).to_be_visible()
    dismiss_dialogs(workspace_page)
    return workspace_page


def test_user_can_sign_in_to_open_lab(authenticated_page: Page) -> None:
    expect(authenticated_page.get_by_role("button", name="Start Virtual Lab")).to_be_visible()

def dismiss_dialogs(page: Page) -> None:
    """Close JupyterLab error dialogs (e.g. 'Directory not found') that block clicks."""
    dialog = page.locator("dialog.jp-Dialog")
    page.wait_for_timeout(1000)
    while dialog.count():
        dialog.first.locator("button").last.click()
        page.wait_for_timeout(300)


def add_cell(page: Page, current_cell, code: str) -> None:
    """Insert a cell below, wait for it to exist, then fill it."""
    dismiss_dialogs(page)
    textboxes = page.get_by_role("textbox")
    count = textboxes.count()
    current_cell.click()
    page.get_by_role("feed", name="Cells").get_by_role(
        "button", name="Insert a cell below (B)").click()
    expect(textboxes).to_have_count(count + 1)
    new_cell = textboxes.last
    new_cell.click()
    expect(new_cell).to_be_focused()
    new_cell.fill(code)
    expect(new_cell.locator(".cm-line")).to_have_text(code.split("\n"))
    new_cell.press("ControlOrMeta+s")


@pytest.fixture
def created_notebook(notebook_page: Page) -> str:
    cell = notebook_page.get_by_role("textbox").first
    cell.fill(notebook_code['cell1'])
    cell.press("ControlOrMeta+s")

    notebook_name = f"notebook-{uuid.uuid4().hex}.ipynb"
    filename = notebook_page.get_by_role("textbox", name="File name")
    filename.fill(notebook_name)
    filename.press("Enter")
    dismiss_dialogs(notebook_page)
    expect(cell.locator(".cm-line")).to_have_text(
        notebook_code['cell1'].split("\n"))

    add_cell(notebook_page, cell, notebook_code['cell2'])
    add_cell(notebook_page, notebook_page.get_by_role("textbox").last,
             notebook_code['cell3'])
    return notebook_name


def test_user_can_create_new_notebook(notebook_page: Page, created_notebook: str) -> None:
    expect(notebook_page.get_by_role("tab", name=created_notebook)).to_be_visible()


def test_user_can_run_notebook(notebook_page: Page, created_notebook: str) -> None:
    tab = notebook_page.get_by_role("tab", name=created_notebook)
    expect(tab).not_to_have_class(re.compile(r"\bjp-mod-dirty\b"))
    tab.click(button="middle")
    expect(tab).to_have_count(0)
    file_browser = notebook_page.get_by_role("region", name="File Browser Section")
    if not file_browser.is_visible():
        notebook_page.get_by_role("tab", name=re.compile("File Browser")).click()
    file_browser.locator("span").filter(has_text=created_notebook).first.dblclick()
    last_cell = notebook_page.get_by_role("textbox").nth(2)
    last_cell.fill(notebook_code['cell3'] + "\nprint('notebook execution complete')")
    last_cell.press("ControlOrMeta+s")
    notebook_page.get_by_role("menuitem", name="Run", exact=True).click()
    notebook_page.get_by_role("menuitem", name="Restart Kernel and Run All Cells").click()
    notebook_page.get_by_role("button", name="Confirm Kernel Restart").click()

    cells = notebook_page.get_by_role("feed", name="Cells").locator(".jp-Cell")
    expect(cells).to_have_count(3)
    expect(cells.nth(2).locator(".jp-OutputArea-output")).to_contain_text(
        "notebook execution complete", timeout=120_000
    )
    expect(cells.nth(1).locator(".jp-OutputArea-output")).to_contain_text("q_processed")
    expect(notebook_page.locator(".jp-RenderedError")).to_have_count(0)


def analyze_cell(page: Page, index: int) -> dict:
    page.get_by_role("feed", name="Cells").get_by_role("textbox").nth(index).click()
    with page.expect_response(
        lambda response: (
            "naavre-communicator/external-service" in response.url
            and response.request.post_data_json["query"]["url"].endswith("/extract_cell")
        ),
        timeout=120_000,
    ) as response_info:
        page.get_by_role("button", name="Analyze cell").click()
    response = response_info.value
    assert response.ok
    result = response.json()
    assert result["status_code"] == 200, result["content"]
    cell = json.loads(result["content"])
    expect(page.locator("#combo-box-demo")).to_be_visible(timeout=120_000)
    return cell


def open_containerizer(page: Page) -> None:
    page.get_by_role("tab", name="NaaVRE containerizer").click()
    expect(page.get_by_role("button", name="Analyze cell")).to_be_visible()


def test_user_can_analyze_notebook_cells(notebook_page: Page, created_notebook: str) -> None:
    open_containerizer(notebook_page)
    expected_variables = (
        ("outputs", "str_list"),
        ("inputs", "str_list"),
        ("inputs", "new_lines"),
    )
    for index, (category, variable) in enumerate(expected_variables):
        cell = analyze_cell(notebook_page, index)
        assert variable in {item["name"] for item in cell[category]}


def containerize_cell(page: Page, index: int) -> None:
    cell = analyze_cell(page, index)
    page.locator("#combo-box-demo").click()
    page.get_by_role("option", name="python", exact=True).click()
    page.get_by_role("checkbox", name="Build the container image,").check()
    with page.expect_response(
        lambda response: (
            "naavre-communicator/external-service" in response.url
            and "/containerize" in (response.request.post_data_json or {}).get("query", {}).get("url", "")
        ),
        timeout=600_000,
    ) as response_info:
        page.get_by_role("button", name="Containerize", exact=True).click()
    response = response_info.value
    assert response.ok
    result = response.json()
    print(f"Containerization result for cell {index}: {result}")
    assert result["status_code"] == 200, result["content"]
    expect(page.get_by_text(cell["title"], exact=True)).to_be_visible(timeout=120_000)


def test_user_can_containerize_notebook_cells(notebook_page: Page, created_notebook: str) -> None:
    open_containerizer(notebook_page)
    for index in range(3):
        sleep(2)
        containerize_cell(notebook_page, index)


def build_and_save_workflow(page: Page) -> dict:
    """Containerize the notebook cells, compose the workflow in the Experiment
    Manager, save it, and return the saved chart as stored by Jupyter."""
    open_containerizer(page)
    for index in range(3):
        sleep(2)
        containerize_cell(page, index)

    page.set_viewport_size({"width": 2400, "height": 1000})
    page.get_by_role("menuitem", name="File", exact=True).click()
    page.get_by_role("menuitem", name="New Launcher").click()
    page.get_by_text("Experiment Manager", exact=True).click()

    editor = page.get_by_role("region", name="notebook content")
    canvas = editor.locator("div[tabindex='0'][config]")
    catalog_search = editor.get_by_role("textbox")
    for title, x, y in (
        ("input-list", 400, 260),
        ("Splitter", 720, 260),
        ("str-parallel-processing", 1040, 260),
        ("Merger", 1409, 254),
        ("assert-new-lines", 1686, 262),
    ):
        if title not in ("Splitter", "Merger"):
            with page.expect_response(
                lambda response: (
                    "naavre-communicator/external-service" in response.url
                    and "/workflow-cells/" in response.request.post_data_json["query"]["url"]
                    and parse_qs(urlsplit(
                        response.request.post_data_json["query"]["url"]
                    ).query).get("search") == [title]
                ),
                timeout=60_000,
            ) as search_info:
                catalog_search.fill(title)
            assert search_info.value.ok
            search_result = search_info.value.json()
            assert search_result["status_code"] == 200, search_result["content"]
        components_for_title = editor.locator('[draggable="true"]').filter(
            has=page.locator(f'[aria-label="{title}"]')
        )
        component = components_for_title
        if title not in ("Splitter", "Merger"):
            succeeded_component = components_for_title.filter(
                has=page.get_by_label("build succeeded")
            )
            if succeeded_component.count():
                component = succeeded_component
        expect(component.first).to_be_visible(timeout=60_000)
        component.first.scroll_into_view_if_needed()
        component.first.drag_to(canvas, target_position={"x": x, "y": y})
        expect(canvas.locator(".react-draggable").filter(
            has=page.get_by_label(title, exact=True)
        )).to_have_count(1)

    nodes = canvas.locator(".react-draggable")
    input_node = nodes.filter(has=page.get_by_label("input-list", exact=True))
    splitter = nodes.filter(has=page.get_by_label("Splitter", exact=True))
    processing = nodes.filter(has=page.get_by_label("str-parallel-processing", exact=True))
    merger = nodes.filter(has=page.get_by_label("Merger", exact=True))
    assertion = nodes.filter(has=page.get_by_label("assert-new-lines", exact=True))
    input_node.locator('[data-port-id="str_list"] [aria-label="str_list"] > div:last-child').drag_to(
        splitter.locator('[data-port-id="splitter_source"] [aria-label="splitter_source"] > div')
    )
    splitter.locator('[data-port-id="splitter_target"] [aria-label="splitter_target"] > div').drag_to(
        processing.locator('[data-port-id="str_list"] [aria-label="str_list"] > div:first-child')
    )
    processing.locator('[data-port-id="new_lines"] [aria-label="new_lines"] > div:last-child').drag_to(
        merger.locator('[data-port-id="merger_source"] [aria-label="merger_source"] > div')
    )
    merger.locator('[data-port-id="merger_target"] [aria-label="merger_target"] > div').drag_to(
        assertion.locator('[data-port-id="new_lines"] [aria-label="new_lines"] > div:first-child')
    )

    workflow_name = f"workflow-{uuid.uuid4().hex}.naavrewf"
    editor.press("ControlOrMeta+s")
    page.get_by_role("textbox", name="File name").fill(workflow_name)
    with page.expect_response(
        lambda response: "/api/contents/" in response.url and response.request.method == "PATCH"
    ) as rename_info:
        page.get_by_role("button", name="Rename").click()
    rename_response = rename_info.value
    assert rename_response.ok
    saved_path = rename_response.json()["path"]
    contents_url = (
        rename_response.url.split("/api/contents/", 1)[0]
        + "/api/contents/" + quote(saved_path, safe="/")
    )
    saved_response = page.request.get(contents_url)
    assert saved_response.ok
    return json.loads(saved_response.json()["content"])["chart"]


def test_user_can_compose_workflow(notebook_page: Page, created_notebook: str) -> None:
    chart = build_and_save_workflow(notebook_page)

    assert len(chart["nodes"]) == 5
    node_ids = {}
    for node_id, node in chart["nodes"].items():
        cell = node["properties"]["cell"]
        title = cell["title"]
        if cell.get("owner"):
            title = title.removesuffix(f"-{cell['owner']}")
        node_ids[title] = node_id
    assert set(node_ids) == {
        "input-list", "Splitter", "str-parallel-processing", "Merger", "assert-new-lines"
    }
    expected_nodes = {
        "input-list": ("workflow-cell", {"str_list": "right"}, (400, 260)),
        "Splitter": ("splitter", {"splitter_source": "left", "splitter_target": "right"}, (720, 260)),
        "str-parallel-processing": ("workflow-cell", {"str_list": "left", "new_lines": "right"}, (1040, 260)),
        "Merger": ("merger", {"merger_source": "left", "merger_target": "right"}, (1409, 254)),
        "assert-new-lines": ("workflow-cell", {"new_lines": "left"}, (1686, 262)),
    }
    for title, (node_type, ports, position) in expected_nodes.items():
        node = chart["nodes"][node_ids[title]]
        assert node["type"] == node_type
        assert {name: port["type"] for name, port in node["ports"].items()} == ports
        assert node["position"]["x"] == pytest.approx(position[0], abs=3)
        assert node["position"]["y"] == pytest.approx(position[1], abs=3)
    assert chart["properties"]["params"] == []
    links = {
        (link["from"]["nodeId"], link["from"]["portId"],
         link["to"]["nodeId"], link["to"]["portId"])
        for link in chart["links"].values()
    }
    assert links == {
        (node_ids["input-list"], "str_list", node_ids["Splitter"], "splitter_source"),
        (node_ids["Splitter"], "splitter_target", node_ids["str-parallel-processing"], "str_list"),
        (node_ids["str-parallel-processing"], "new_lines", node_ids["Merger"], "merger_source"),
        (node_ids["Merger"], "merger_target", node_ids["assert-new-lines"], "new_lines"),
    }


def test_user_can_submit_workflow(notebook_page: Page, created_notebook: str) -> None:
    page = notebook_page
    chart = build_and_save_workflow(page)

    dismiss_dialogs(page)
    page.get_by_role("button", name="Run", exact=True).click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text("Run Workflow")).to_be_visible()
    with page.expect_response(
        lambda response: (
            "naavre-communicator/external-service" in response.url
            and response.request.post_data_json["query"]["url"].endswith("/submit")
        ),
        timeout=120_000,
    ) as submit_info:
        dialog.get_by_role("button", name="Run", exact=True).click()
    submit_response = submit_info.value
    assert submit_response.ok
    submitted_chart = submit_response.request.post_data_json["query"]["data"]["naavrewf2"]
    assert set(submitted_chart["nodes"]) == set(chart["nodes"])
    assert submitted_chart["links"] == chart["links"]
    result = submit_response.json()
    assert result["status_code"] == 200, result["content"]
    run_url = json.loads(result["content"])["run_url"]
    expect(dialog.get_by_text("Workflow submitted")).to_be_visible()
    link = dialog.get_by_role("link", name="Show in workflow engine")
    expect(link).to_have_attribute("href", run_url)

    # Open the workflow execution in Argo
    with page.expect_popup() as workflow_popup:
        link.click()
    workflow_page = workflow_popup.value
    workflow_name = run_url.rstrip("/").rsplit("/", 1)[-1]
    details = workflow_page.get_by_text(re.compile(r"workflow details", re.I)).first
    login_buttons = workflow_page.get_by_role("button", name=re.compile(r"\blogin\b", re.I))
    login = login_buttons.first
    login_heading = workflow_page.get_by_role("heading", name=re.compile(r"\blogin\b", re.I)).first
    username_input = workflow_page.locator(
        'input[type="text"], input[type="email"], input[name*="user" i], input[id*="user" i]'
    ).first
    password_input = workflow_page.locator('input[type="password"]').first
    sign_in = workflow_page.get_by_role("button", name=re.compile(r"sign in|log ?in", re.I)).first
    continue_button = workflow_page.get_by_text("Continue", exact=True)
    workflow_link = workflow_page.get_by_role("link", name=re.compile(re.escape(workflow_name))).first
    graph_node = workflow_page.locator("svg .node-label").first

    auth_entry_deadline = monotonic() + 60
    while monotonic() < auth_entry_deadline:
        if (
            details.is_visible()
            or continue_button.is_visible()
            or workflow_link.is_visible()
            or login_heading.is_visible()
            or login.is_visible()
            or graph_node.is_visible()
        ):
            break
        workflow_page.wait_for_timeout(500)
    else:
        pytest.fail("Argo workflow page did not reach an expected visible state within 60 seconds")

    # Argo auth can show an SSO gateway first, then an IdP credentials page.
    for _ in range(12):
        if details.is_visible():
            break
        if continue_button.is_visible():
            continue_button.click()
            workflow_page.wait_for_timeout(500)
            continue
        if workflow_link.is_visible():
            workflow_link.click()
            workflow_page.wait_for_timeout(500)
            continue
        if login_heading.is_visible() and login_buttons.first.is_visible():
            login.click()
            workflow_page.wait_for_load_state("domcontentloaded")
            workflow_page.wait_for_timeout(800)
            continue
        if password_input.is_visible():
            username_input.fill(USERNAME)
            password_input.fill(PASSWORD)
            if sign_in.is_visible():
                sign_in.click()
            else:
                password_input.press("Enter")
            workflow_page.wait_for_load_state("domcontentloaded")
            workflow_page.wait_for_timeout(800)
            continue
        workflow_page.wait_for_timeout(500)
    expect(details).to_be_visible(timeout=60_000)
    expect(workflow_page).to_have_url(
        re.compile(rf"^{re.escape(run_url)}(?:[?#]|$)"))

    workflow_path = urlsplit(run_url).path.rstrip("/")
    workflow_match = re.search(r"^(?P<prefix>.*?)/workflows/(?P<namespace>[^/]+)/(?P<name>[^/]+)$", workflow_path)
    assert workflow_match, f"Unexpected Argo workflow URL: {run_url}"
    argo_api_path = (
        f"{workflow_match.group('prefix')}/api/v1/workflows/"
        f"{workflow_match.group('namespace')}/{workflow_match.group('name')}"
    )

    deadline = monotonic() + WORKFLOW_PHASE_TIMEOUT_SECONDS
    phase = ""
    while monotonic() < deadline and phase not in {"succeeded", "failed", "error"}:
        phase = str(
            workflow_page.evaluate(
                """async (apiPath) => {
                    try {
                        const response = await fetch(apiPath, { credentials: 'include' });
                        if (!response.ok) {
                            return '';
                        }
                        const payload = await response.json();
                        return String(
                            payload?.status?.phase ??
                            payload?.workflow?.status?.phase ??
                            payload?.items?.[0]?.status?.phase ??
                            ''
                        ).toLowerCase();
                    } catch (_) {
                        return '';
                    }
                }""",
                argo_api_path,
            )
        ).strip().lower()
        if phase in {"succeeded", "failed", "error"}:
            break
        workflow_page.wait_for_timeout(2_000)

    if phase == "":
        page_text = re.sub(r"\s+", " ", workflow_page.locator("body").inner_text())
        pytest.fail(f"Unable to read Argo workflow phase from API: {page_text}")
    if phase in {"failed", "error"}:
        pytest.fail("Argo workflow execution failed")
    if phase != "succeeded":
        print(
            "Workflow was submitted and is still in progress after "
            f"{WORKFLOW_PHASE_TIMEOUT_SECONDS} seconds (last phase: {phase})"
        )
