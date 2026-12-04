"""Connect Studio's approved specifications to the existing 序图 service."""
from __future__ import annotations

import json
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import NAMESPACE_URL, uuid4, uuid5

import requests
from flask import Blueprint, Response, redirect, render_template, request, url_for

from config import load_settings

from .source import approved_spec, is_approved_spec, saved_states, source_bp

ADDON_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ADDON_DIR.parents[1]
bp = Blueprint("decomposition", __name__, template_folder="templates", static_folder="static",
               static_url_path="/studio-addons/task-decomposition")
SOURCE_API = "/api/integrations/requirements"
PLANS_API = "/api/task-plans"
DEFAULT_API_URL = "http://127.0.0.1:8010"
DEMO_ID = "course-demo"
DEMO_DIR = ADDON_DIR / "fixtures" / "course-demo"
CONNECTION_NAME = "SE Workflow Studio"
SOURCE_CONFIG = {
    "name": CONNECTION_NAME,
    "projects_path": "/api/integration/projects",
    "versions_path": "/api/integration/projects/{project_id}/requirements/versions",
    "latest_path": "/api/integration/projects/{project_id}/requirements/latest-approved",
    "version_path": "/api/integration/projects/{project_id}/requirements/{version}",
    "field_map": {},
}
_connection_lock = Lock()


class TaskServiceError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def call(path, *, body=None, timeout=20, raw=False):
    base = os.getenv("TASK_DECOMPOSITION_API_URL", DEFAULT_API_URL).rstrip("/")
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.request("GET" if body is None else "POST", base + path,
                                       json=body, timeout=(5, timeout), allow_redirects=False)
    except requests.Timeout as exc:
        raise TaskServiceError("序图服务响应超时。可在当前页面重试，已保存的结果会按原请求编号取回。", 504) from exc
    except requests.RequestException as exc:
        raise TaskServiceError("无法连接任务分解后端，请检查 Studio 启动终端里的日志。", 503) from exc
    if 200 <= response.status_code < 300 and raw:
        return response.content
    try:
        data = response.json()
    except ValueError as exc:
        raise TaskServiceError("序图服务返回了无法读取的响应，请检查接口地址。") from exc
    if 200 <= response.status_code < 300:
        return data
    detail = data.get("detail") if isinstance(data, dict) else None
    status = response.status_code if 400 <= response.status_code < 600 else 502
    raise TaskServiceError(detail if isinstance(detail, str) else "序图服务未能完成请求。", status)


def studio_connection():
    settings = load_settings()
    source_url = os.getenv("STUDIO_REQUIREMENTS_SOURCE_URL", f"http://127.0.0.1:{settings.port}").rstrip("/")
    config = {**SOURCE_CONFIG, "base_url": source_url}
    with _connection_lock:
        for connection in call(SOURCE_API + "/connections"):
            if not connection["has_token"] and all(connection.get(key) == value for key, value in config.items()):
                return connection["id"]
        return call(SOURCE_API + "/connect", body=config)["id"]


@contextmanager
def local_backend():
    """Start only the backend when Studio is run locally and none is listening."""
    process = None
    if not os.getenv("TASK_DECOMPOSITION_API_URL"):
        try:
            call("/api/health", timeout=1)
        except TaskServiceError as exc:
            if exc.status == 503:
                project = PROJECT_ROOT
                python = project / "backend/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
                if python.is_file() and (project / "backend/app/main.py").is_file():
                    try:
                        process = subprocess.Popen([
                            str(python), "-m", "uvicorn", "app.main:app", "--app-dir", str(project / "backend"),
                            "--host", "127.0.0.1", "--port", "8010",
                        ], cwd=project)
                    except OSError:
                        print("  无法启动任务分解后端，请检查 TASK_DECOMPOSITION_DIR。", flush=True)
                else:
                    print("  未找到任务分解后端或其 Python 环境，请检查 TASK_DECOMPOSITION_DIR。", flush=True)
    try:
        yield
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def panel_context(*, selected=None, request_id=None, error=""):
    specs = []
    for state in saved_states():
        for spec in reversed(state.specs):
            if is_approved_spec(state, spec):
                specs.append({"value": f"{state.run_id}:{spec.version}", "name": spec.overview.product_name,
                              "version": spec.version, "count": len(spec.requirements)})
    if selected is None:
        selected = f"{request.args.get('run', '')}:{request.args.get('version', '')}"
    plan_id = request.args.get("task_plan")
    demo_available = all((DEMO_DIR / f"TaskPlan.{fmt}").is_file() for fmt in ("json", "md"))
    if not plan_id and not specs and demo_available:
        plan_id = DEMO_ID
    plan = None
    if plan_id:
        try:
            if plan_id == DEMO_ID and demo_available:
                plan = json.loads((DEMO_DIR / "TaskPlan.json").read_bytes())
            elif re.fullmatch(r"[0-9a-f]{32}", plan_id):
                plan = call(PLANS_API + f"/{plan_id}")
            else:
                error = "没有找到该任务计划。"
        except TaskServiceError as exc:
            error = str(exc)
        except (ValueError, OSError):
            error = "演示任务计划文件无法读取。"
    return {"specs": specs, "selected": selected, "request_id": request_id or uuid4().hex,
            "error": error, "plan": plan, "plan_id": plan_id,
            "is_demo": plan_id == DEMO_ID, "demo_available": demo_available}


@bp.app_context_processor
def studio_context():
    if request.endpoint not in {"index", "planner_page", "analyze_route"}:
        return {}
    return {"task_decomposition": panel_context(),
            "decomposition_origin": "workspace" if request.endpoint == "index" else "planner"}


def install(app):
    app.register_blueprint(bp)
    app.register_blueprint(source_bp)
    return local_backend


@bp.get("/tools/decomposition")
def page():
    return redirect(url_for("index", run=request.args.get("run"), version=request.args.get("version"),
                            _anchor="task-decomposition"))


@bp.post("/tools/planner/decomposition")
def generate():
    selection = request.form.get("source", "")
    run_id, _, version = selection.partition(":")
    request_id = request.form.get("request_id", "")

    def render_error(message, status):
        return render_template("workspace.html", task_decomposition=panel_context(
            selected=selection, request_id=request_id, error=message), focus_decomposition=True), status

    if not (re.fullmatch(r"[1-9][0-9]*", version) and re.fullmatch(r"[0-9a-f]{32}", request_id)):
        return render_error("请选择一个已审批冻结的需求版本。", 400)

    # Reuse the browser's request number for retries, scoped to the chosen version.
    generation_id = uuid5(NAMESPACE_URL, f"studio/{request_id}/{run_id}/{version}").hex
    try:
        approved_spec(run_id, version)
        snapshot = call(SOURCE_API + "/sync", body={
            "connection_id": studio_connection(), "project_id": run_id, "version": version,
        })
        plan = call(PLANS_API + "/generate", body={
            "snapshot_id": snapshot["id"], "request_id": generation_id,
            "reason": f"由 SE Workflow Studio 的已审批需求 V{version} 生成",
        }, timeout=900)
    except (LookupError, ValueError) as exc:
        return render_error(str(exc), 409)
    except TaskServiceError as exc:
        return render_error(str(exc), exc.status)
    endpoint = "planner_page" if request.form.get("origin") == "planner" else "index"
    return redirect(url_for(endpoint, task_plan=plan["plan_id"], _anchor="task-decomposition"), code=303)


@bp.get("/tools/decomposition/<plan_id>")
def previous_result(plan_id):
    return redirect(url_for("index", task_plan=plan_id, _anchor="task-decomposition"))


@bp.get("/tools/decomposition/<plan_id>/download/<fmt>")
@bp.get("/tools/planner/decomposition/<plan_id>/download/<fmt>")
def download(plan_id, fmt):
    if fmt not in {"json", "md"} or (plan_id != DEMO_ID and not re.fullmatch(r"[0-9a-f]{32}", plan_id)):
        return render_template("message.html", title="没有找到任务计划", message="请检查计划链接。"), 404
    try:
        if plan_id == DEMO_ID:
            data = (DEMO_DIR / f"TaskPlan.{fmt}").read_bytes()
        else:
            endpoint = PLANS_API + f"/{plan_id}" + ("/documents/download" if fmt == "md" else "")
            revision = request.args.get("revision", type=int)
            if fmt == "md" and revision is not None:
                endpoint += f"?revision={revision}"
            data = call(endpoint, raw=True)
    except OSError:
        return render_template("message.html", title="没有找到演示文档", message="请检查计划文件。"), 404
    except TaskServiceError as exc:
        return render_template("message.html", title="无法读取任务计划", message=str(exc)), exc.status
    return Response(data, mimetype="text/markdown" if fmt == "md" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="TaskPlan.{fmt}"'})
