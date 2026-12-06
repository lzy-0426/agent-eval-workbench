"""评测结果与人工标注的读写。每次运行存为 runs/<run_id>.json，人工标注存为 annotations/<run_id>.json。"""

import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "runs"
ANN_DIR = ROOT / "annotations"


def _read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path, data):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def list_runs():
    runs = [_read(p, None) for p in RUNS_DIR.glob("*.json")]
    runs = [r for r in runs if r]
    return sorted(runs, key=lambda r: r["created_at"], reverse=True)


def load_run(run_id):
    return _read(RUNS_DIR / f"{run_id}.json", None)


def save_run(run):
    _write(RUNS_DIR / f"{run['run_id']}.json", run)


def load_annotations(run_id):
    return _read(ANN_DIR / f"{run_id}.json", {})


def save_annotation(run_id, case_id, ann):
    data = load_annotations(run_id)
    ann["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    data[case_id] = ann
    _write(ANN_DIR / f"{run_id}.json", data)


SOURCE_TAG = {"demo": "【演示】", "import": "【线上日志】", "test": ""}


def run_label(run):
    from src.scenarios import scenario_name
    tag = SOURCE_TAG.get(run.get("source"), "")
    unfinished = "（未完成）" if run.get("status") == "running" else ""
    return f"{tag}{scenario_name(run.get('scenario'))} · {run['name']}{unfinished} · {run['created_at']}"
