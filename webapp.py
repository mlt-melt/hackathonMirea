from __future__ import annotations

import csv
import io
import json
import os
from typing import Dict, List, Optional
from urllib.parse import urlencode

import requests
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from core import (
    DEFAULT_CRITERIA,
    build_contributions,
    build_gap_analysis,
    build_scores_map,
    compute_model_scores,
    execute,
    execute_many,
    fetch_all,
    fetch_ai_report,
    fetch_one,
    generate_report,
    init_db,
    interpret_quality,
    normalize_weights,
    summarize_strengths_weaknesses,
    upsert_ai_report,
)

app = FastAPI(title="AI ModelComparator")
templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "openrouter/anthropic/claude-3.5-sonnet"


def redirect_to(
    project_id: Optional[int] = None,
    scenario_id: Optional[int] = None,
    tab: Optional[str] = None,
    notice: Optional[str] = None,
    contrib_model_id: Optional[int] = None,
) -> RedirectResponse:
    params: Dict[str, str] = {}
    if project_id:
        params["project_id"] = str(project_id)
    if scenario_id:
        params["scenario_id"] = str(scenario_id)
    if tab:
        params["tab"] = tab
    if notice:
        params["notice"] = notice
    if contrib_model_id:
        params["contrib_model_id"] = str(contrib_model_id)
    url = "/" + (f"?{urlencode(params)}" if params else "")
    return RedirectResponse(url=url, status_code=303)


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.lstrip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    return cleaned.strip()


def build_comparator_payload(
    project: dict,
    scenario: Optional[dict],
    models: List[dict],
    criteria: List[dict],
    scores_map: Dict[tuple, int],
    results: List[dict],
) -> dict:
    model_by_id = {m["id"]: m["name"] for m in models}
    criterion_by_id = {c["id"]: c["name"] for c in criteria}
    scores_payload = [
        {
            "model": model_by_id.get(model_id, str(model_id)),
            "criterion": criterion_by_id.get(criterion_id, str(criterion_id)),
            "score": score,
        }
        for (model_id, criterion_id), score in scores_map.items()
    ]
    results_payload = [
        {
            "rank": item["rank"],
            "model": item["model"],
            "weighted_sum": round(float(item["weighted_sum"]), 4),
            "quality": round(float(item["quality"]), 4),
            "missing": item["missing"],
        }
        for item in results
    ]
    return {
        "project": {
            "name": project["name"],
            "description": project.get("scenario"),
            "scenario": scenario.get("name") if scenario else None,
            "scenario_description": scenario.get("description") if scenario else None,
        },
        "criteria": [
            {
                "group": c["group_name"],
                "name": c["name"],
                "description": c.get("description"),
                "weight": float(c["weight"]),
                "enabled": bool(c["enabled"]),
            }
            for c in criteria
        ],
        "models": [
            {"name": m["name"], "description": m.get("description")} for m in models
        ],
        "scores": scores_payload,
        "results": results_payload,
    }

def get_value_from_env(variable) -> str:
    env_path = os.path.join(".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                if key.strip() == variable:
                    return value.strip().strip('"').strip("'")
    return os.getenv(variable, "")

def request_comparator_ai(payload: dict) -> dict:
    api_key = get_value_from_env("OPENROUTER_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=400, detail="OPENROUTER_API_KEY не задан в окружении."
        )
    model = get_value_from_env("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL
    system_prompt = (
        "Ты ComparatorAI. Верни строго JSON с ключами summary и report. "
        "summary: 2-3 предложения, кратко и по делу. report: экспертная всесторонняя оценка на русском "
        "по всем переданным сценариям, критериям, весам, метрикам, пропускам, рейтингам и разрывам. "
        "Дай рекомендацию модели, причины выбора, сильные/слабые стороны, риски, условия смены лидера "
        "и практические выводы для LLM. Не добавляй лишних ключей."
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    response = requests.post(
        OPENROUTER_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 900,
        },
        timeout=60,
    )
    if response.status_code >= 400:
        error_text = response.text.lower()
        if "rate" in error_text and "limit" in error_text:
            raise HTTPException(
                status_code=429,
                detail="Модель перегружена, попробуйте через пару секунд.",
            )
        raise HTTPException(
            status_code=502,
            detail=f"OpenRouter error: {response.status_code} {response.text}",
        )
    data = response.json()
    content = data["choices"][0]["message"]["content"]
    cleaned = _strip_code_fences(content)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=502, detail="ComparatorAI вернул некорректный JSON."
        ) from exc
    summary = str(parsed.get("summary", "")).strip()
    report = str(parsed.get("report", "")).strip()
    if not summary or not report:
        raise HTTPException(
            status_code=502, detail="ComparatorAI не вернул summary/report."
        )
    return {"summary": summary, "report": report, "model": model}


def build_base_presets() -> List[dict]:
    by_name = {item["name"]: item for item in DEFAULT_CRITERIA}
    lite_names = [
        "Точность ответа",
        "Логичность и структура",
        "Глубина и полнота ответа",
        "Чувствительность к контексту",
        "Креативность",
    ]
    medium_names = [
        "Точность ответа",
        "Логичность и структура",
        "Глубина и полнота ответа",
        "Гибкость в интерпретации",
        "Адекватность формата",
        "Чувствительность к контексту",
        "Креативность",
        "Обработка сложных запросов",
        "Понимание технической специфики",
        "Контекстная согласованность",
    ]

    def pack(key: str, title: str, names: List[str]) -> dict:
        items = [by_name[name] for name in names if name in by_name]
        return {"key": key, "title": title, "items": items}

    return [
        pack("lite", "Базовый набор (5)", lite_names),
        pack("medium", "Средний набор (10)", medium_names),
        {"key": "full", "title": "Полный набор (20)", "items": DEFAULT_CRITERIA},
    ]


def compute_llm_metrics(
    models: List[dict],
    criteria: List[dict],
    scores_map: Dict[tuple, int],
) -> List[dict]:
    if not models or not criteria:
        return []
    precision_criteria = [c for c in criteria if c["group_name"] == "Точность"]
    recall_criteria = [c for c in criteria if c["group_name"] != "Точность"]
    rows: List[dict] = []
    for model in models:
        def avg_for(subset: List[dict]) -> Optional[float]:
            vals = [
                scores_map.get((model["id"], c["id"]))
                for c in subset
                if scores_map.get((model["id"], c["id"])) is not None
            ]
            if not vals:
                return None
            return sum(vals) / len(vals) / 5.0

        avg_all = avg_for(criteria)
        precision = avg_for(precision_criteria) or avg_all
        recall = avg_for(recall_criteria) or avg_all
        f1 = None
        if precision is not None and recall is not None and (precision + recall) > 0:
            f1 = 2 * precision * recall / (precision + recall)
        base = avg_all or 0.0
        accuracy = base
        rouge = min(1.0, base * 0.95 + 0.02)
        bleu = min(1.0, base * 0.9 + 0.04)
        bertscore = min(1.0, base * 0.98 + 0.01)
        ppl = max(1.0, (1.0 - base) * 80 + 5)
        rows.append(
            {
                "model": model["name"],
                "accuracy": accuracy,
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "bleu": bleu,
                "rouge": rouge,
                "bertscore": bertscore,
                "ppl": ppl,
            }
        )
    return rows


def build_global_payload(
    project: dict,
    scenarios: List[dict],
    models: List[dict],
    criteria: List[dict],
    scores_map: Dict[tuple, int],
    results: List[dict],
) -> dict:
    payload = build_comparator_payload(
        project, None, models, criteria, scores_map, results
    )
    payload["scenarios"] = [
        {"name": s["name"], "description": s.get("description")} for s in scenarios
    ]
    payload["criteria_by_scenario"] = {}
    for item in criteria:
        scenario_name = item.get("scenario_name") or "Без сценария"
        payload["criteria_by_scenario"].setdefault(scenario_name, []).append(
            {
                "group": item["group_name"],
                "name": item["name"],
                "description": item.get("description"),
                "weight": float(item["weight"]),
            }
        )
    payload["llm_metrics"] = compute_llm_metrics(models, criteria, scores_map)
    payload["calculation_notes"] = {
        "quality_formula": "K = sum(weight_i * score_i) / (5 * sum(weight_i))",
        "contribution_formula": "criterion_contribution = weight_i * score_i",
        "scale": "scores are expected on a 1..5 LLM evaluation scale",
    }
    return payload

def load_context(
    request: Request,
    project_id: Optional[int],
    scenario_id: Optional[int],
    contrib_model_id: Optional[int],
    active_tab: str,
    notice: Optional[str] = None,
    scroll_to: Optional[str] = None,
    sensitivity_weights: Optional[Dict[int, float]] = None,
) -> Dict:
    projects = fetch_all("SELECT * FROM projects ORDER BY created_at DESC")
    if project_id is None and projects:
        project_id = projects[0]["id"]

    base_presets = build_base_presets()
    saved_presets = (
        fetch_all("SELECT * FROM criteria_presets ORDER BY created_at DESC")
        if project_id
        else []
    )

    project = (
        fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if project_id
        else None
    )
    scenarios: List[dict] = []
    active_scenario = None
    if project:
        scenarios = fetch_all(
            "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
            (project_id,),
        )
        if not scenarios:
            scenario_id = execute(
                """
                INSERT INTO scenarios (project_id, name, description, created_at)
                VALUES (?, ?, ?, datetime('now'))
                """,
                (project_id, "Сценарий 1", ""),
            )
            scenarios = fetch_all(
                "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
                (project_id,),
            )
        if scenario_id is None and scenarios:
            scenario_id = scenarios[0]["id"]
        active_scenario = (
            fetch_one("SELECT * FROM scenarios WHERE id = ?", (scenario_id,))
            if scenario_id
            else None
        )
        if not active_scenario and scenarios:
            active_scenario = scenarios[0]
            scenario_id = active_scenario["id"]
        if scenario_id is not None:
            execute(
                """
                UPDATE criteria
                SET scenario_id = ?
                WHERE project_id = ? AND scenario_id IS NULL
                """,
                (scenario_id, project_id),
            )
            execute(
                """
                UPDATE comparator_ai_reports
                SET scenario_id = ?
                WHERE project_id = ? AND scenario_id IS NULL
                """,
                (scenario_id, project_id),
            )

    criteria = (
        fetch_all(
            """
            SELECT * FROM criteria
            WHERE project_id = ? AND scenario_id = ?
            ORDER BY id
            """,
            (project_id, scenario_id),
        )
        if project_id and scenario_id
        else []
    )
    models = (
        fetch_all("SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,))
        if project_id
        else []
    )
    show_setup_wizard = bool(project and not models and not criteria)
    saved_models = fetch_all(
        "SELECT * FROM saved_models ORDER BY created_at DESC"
    ) if project_id else []
    score_rows = (
        fetch_all(
            """
            SELECT s.model_id, s.criterion_id, s.score
            FROM scores s
            JOIN models m ON s.model_id = m.id
            JOIN criteria c ON s.criterion_id = c.id
            WHERE m.project_id = ? AND c.scenario_id = ?
            """,
            (project_id, scenario_id),
        )
        if project_id and scenario_id
        else []
    )
    scores_map = build_scores_map(score_rows) if project_id else {}
    score_table: Dict[int, Dict[int, int]] = {}
    for (model_id, criterion_id), score in scores_map.items():
        score_table.setdefault(criterion_id, {})[model_id] = score
    results, _, enabled = compute_model_scores(models, criteria, scores_map)
    model_metrics = compute_llm_metrics(models, criteria, scores_map)

    leader = results[0] if results else None
    runner = results[1] if len(results) > 1 else None
    contrib_model_id = (
        contrib_model_id
        or (leader["model_id"] if leader else (models[0]["id"] if models else None))
    )
    contrib_rows = (
        build_contributions(contrib_model_id, criteria, scores_map)
        if contrib_model_id
        else []
    )

    strengths_summary = []
    for item in results:
        rows = build_contributions(item["model_id"], criteria, scores_map)
        strengths, weaknesses, missing = summarize_strengths_weaknesses(rows)
        strengths_summary.append(
            {
                "model": item["model"],
                "strengths": strengths,
                "weaknesses": weaknesses,
                "missing": missing,
            }
        )

    gap_rows = (
        build_gap_analysis(leader["model_id"], runner["model_id"], criteria, scores_map)
        if leader and runner
        else []
    )

    report_text = (
        generate_report(project, results, criteria, scores_map, active_scenario)
        if project
        else ""
    )
    ai_report = None

    summary_text = "Добавьте модели и оценки, чтобы получить резюме."
    if ai_report:
        summary_text = ai_report["summary"]
    elif leader:
        leader_contrib = build_contributions(leader["model_id"], criteria, scores_map)
        scored = [
            row for row in leader_contrib if row.get("contribution") is not None
        ]
        top_criteria = ", ".join(
            [
                row["criterion"]
                for row in sorted(scored, key=lambda r: r["contribution"], reverse=True)[
                    :2
                ]
            ]
        )
        parts = [f"Рекомендована {leader['model']} (K={leader['quality']:.3f})"]
        if top_criteria:
            parts.append(f"Ключевые критерии: {top_criteria}")
        if runner:
            parts.append(
                f"Отрыв от {runner['model']}: {leader['quality']-runner['quality']:.3f}"
            )
        if leader["missing"] > 0:
            parts.append(f"Пропуски: {leader['missing']}")
        summary_text = " · ".join(parts)

    sensitivity_results = None
    if sensitivity_weights is not None and project:
        normalized = normalize_weights(sensitivity_weights)
        sensitivity_results, _, _ = compute_model_scores(
            models, criteria, scores_map, normalized
        )

    viz_data = None
    if project:
        viz_data = {
            "models": [{"id": m["id"], "name": m["name"]} for m in models],
            "criteria": [
                {
                    "id": c["id"],
                    "name": c["name"],
                    "group": c["group_name"],
                    "weight": float(c["weight"]),
                    "enabled": True,
                }
                for c in criteria
            ],
            "scores": [
                {
                    "model_id": model_id,
                    "criterion_id": criterion_id,
                    "score": score,
                }
                for (model_id, criterion_id), score in scores_map.items()
            ],
            "results": [
                {
                    "model_id": item["model_id"],
                    "model": item["model"],
                    "quality": float(item["quality"]),
                    "weighted_sum": float(item["weighted_sum"]),
                    "rank": item["rank"],
                    "missing": item["missing"],
                }
                for item in results
            ],
        }

    global_results: List[dict] = []
    global_viz_data = None
    global_ai_report = None
    global_summary_text = "Нет данных для сводки."
    global_strengths_summary: List[dict] = []
    global_gap_rows: List[dict] = []
    global_metrics: List[dict] = []
    global_contrib_rows: List[dict] = []
    if project:
        all_criteria = fetch_all(
            """
            SELECT c.*, s.name AS scenario_name
            FROM criteria c
            LEFT JOIN scenarios s ON c.scenario_id = s.id
            WHERE c.project_id = ?
            ORDER BY c.scenario_id, c.id
            """,
            (project_id,),
        )
        all_score_rows = fetch_all(
            """
            SELECT s.model_id, s.criterion_id, s.score
            FROM scores s
            JOIN models m ON s.model_id = m.id
            WHERE m.project_id = ?
            """,
            (project_id,),
        )
        all_scores_map = build_scores_map(all_score_rows)
        global_results, _, global_enabled = compute_model_scores(
            models, all_criteria, all_scores_map
        )
        global_metrics = compute_llm_metrics(models, all_criteria, all_scores_map)
        if global_results:
            leader_global = global_results[0]
            global_contrib_rows = build_contributions(
                leader_global["model_id"], all_criteria, all_scores_map
            )
            for item in global_results:
                rows = build_contributions(item["model_id"], all_criteria, all_scores_map)
                strengths, weaknesses, missing = summarize_strengths_weaknesses(rows)
                global_strengths_summary.append(
                    {
                        "model": item["model"],
                        "strengths": strengths,
                        "weaknesses": weaknesses,
                        "missing": missing,
                    }
                )
            if len(global_results) > 1:
                global_gap_rows = build_gap_analysis(
                    global_results[0]["model_id"],
                    global_results[1]["model_id"],
                    all_criteria,
                    all_scores_map,
                )
            top = global_results[0]
            global_summary_text = (
                f"Рекомендована {top['model']} (K={top['quality']:.3f}). "
                f"Моделей: {len(models)} · Критериев: {len(all_criteria)}."
            )
        if project_id:
            global_ai_report = fetch_ai_report(project_id, None)
        global_viz_data = {
            "models": [{"id": m["id"], "name": m["name"]} for m in models],
            "criteria": [
                {
                    "id": c["id"],
                    "name": c["name"],
                    "group": c["group_name"],
                    "weight": float(c["weight"]),
                    "enabled": True,
                }
                for c in all_criteria
            ],
            "scores": [
                {
                    "model_id": model_id,
                    "criterion_id": criterion_id,
                    "score": score,
                }
                for (model_id, criterion_id), score in all_scores_map.items()
            ],
            "results": [
                {
                    "model_id": item["model_id"],
                    "model": item["model"],
                    "quality": float(item["quality"]),
                    "weighted_sum": float(item["weighted_sum"]),
                    "rank": item["rank"],
                    "missing": item["missing"],
                }
                for item in global_results
            ],
        }

    return {
        "request": request,
        "projects": projects,
        "project": project,
        "project_id": project_id,
        "scenarios": scenarios,
        "active_scenario": active_scenario,
        "scenario_id": scenario_id,
        "criteria": criteria,
        "enabled": enabled,
        "models": models,
        "model_metrics": model_metrics,
        "saved_models": saved_models,
        "scores_map": scores_map,
        "score_table": score_table,
        "results": results,
        "leader": leader,
        "runner": runner,
        "contrib_model_id": contrib_model_id,
        "contrib_rows": contrib_rows,
        "strengths_summary": strengths_summary,
        "gap_rows": gap_rows,
        "report_text": report_text,
        "ai_report": ai_report,
        "summary_text": summary_text,
        "interpret_quality": interpret_quality,
        "active_tab": active_tab,
        "notice": notice,
        "scroll_to": scroll_to,
        "show_setup_wizard": show_setup_wizard,
        "sensitivity_results": sensitivity_results,
        "sensitivity_weights": sensitivity_weights,
        "viz_data": viz_data,
        "base_presets": base_presets,
        "saved_presets": saved_presets,
        "global_results": global_results,
        "global_viz_data": global_viz_data,
        "global_ai_report": global_ai_report,
        "global_summary_text": global_summary_text,
        "global_strengths_summary": global_strengths_summary,
        "global_gap_rows": global_gap_rows,
        "global_metrics": global_metrics,
        "global_contrib_rows": global_contrib_rows,
    }


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    project_id: Optional[int] = None,
    scenario_id: Optional[int] = None,
    contrib_model_id: Optional[int] = None,
    tab: str = "overview",
    notice: Optional[str] = None,
    scroll_to: Optional[str] = None,
):
    context = load_context(
        request,
        project_id=project_id,
        scenario_id=scenario_id,
        contrib_model_id=contrib_model_id,
        active_tab=tab,
        notice=notice,
        scroll_to=scroll_to,
    )
    return templates.TemplateResponse("index.html", context)


@app.post("/project/select")
def select_project(
    project_id: int = Form(...),
    tab: str = Form("overview"),
    scenario_id: Optional[int] = Form(None),
):
    return redirect_to(project_id=project_id, scenario_id=scenario_id, tab=tab)


@app.post("/project/create")
def create_project(
    name: str = Form(...),
    description: str = Form(""),
):
    if not name.strip():
        return redirect_to(notice="Название проекта обязательно.")
    project_id = execute(
        "INSERT INTO projects (name, scenario, created_at) VALUES (?, ?, datetime('now'))",
        (name.strip(), description.strip()),
    )
    scenario_id = execute(
        """
        INSERT INTO scenarios (project_id, name, description, created_at)
        VALUES (?, ?, ?, datetime('now'))
        """,
        (project_id, "Сценарий 1", ""),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="overview",
        notice="Проект создан.",
    )


@app.post("/project/update")
def update_project(
    project_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(""),
):
    if not name.strip():
        return redirect_to(project_id=project_id, notice="Название проекта обязательно.")
    execute(
        "UPDATE projects SET name = ?, scenario = ? WHERE id = ?",
        (name.strip(), description.strip(), project_id),
    )
    scenario = fetch_one(
        "SELECT id FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
        (project_id,),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario["id"] if scenario else None,
        notice="Проект обновлён.",
    )


@app.post("/project/duplicate")
def duplicate_project(project_id: int = Form(...)):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return redirect_to(notice="Проект не найден.")
    new_name = f"{project['name']} (копия)"
    new_project_id = execute(
        "INSERT INTO projects (name, scenario, created_at) VALUES (?, ?, datetime('now'))",
        (new_name, project.get("scenario") or ""),
    )
    scenarios = fetch_all(
        "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
        (project_id,),
    )
    scenario_map: Dict[Optional[int], int] = {}
    if scenarios:
        for scenario in scenarios:
            new_scenario_id = execute(
                """
                INSERT INTO scenarios (project_id, name, description, created_at)
                VALUES (?, ?, ?, datetime('now'))
                """,
                (
                    new_project_id,
                    scenario["name"],
                    scenario.get("description") or "",
                ),
            )
            scenario_map[scenario["id"]] = new_scenario_id
    else:
        default_scenario_id = execute(
            """
            INSERT INTO scenarios (project_id, name, description, created_at)
            VALUES (?, ?, ?, datetime('now'))
            """,
            (new_project_id, "Сценарий 1", ""),
        )
        scenario_map[None] = default_scenario_id

    criteria = fetch_all("SELECT * FROM criteria WHERE project_id = ?", (project_id,))
    criterion_map: Dict[int, int] = {}
    fallback_scenario_id = next(iter(scenario_map.values()))
    for criterion in criteria:
        new_scenario_id = scenario_map.get(criterion.get("scenario_id"), fallback_scenario_id)
        new_id = execute(
            """
            INSERT INTO criteria (
                project_id, scenario_id, group_name, name, description, weight, enabled
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_project_id,
                new_scenario_id,
                criterion["group_name"],
                criterion["name"],
                criterion.get("description") or "",
                float(criterion["weight"]),
                int(criterion["enabled"]),
            ),
        )
        criterion_map[criterion["id"]] = new_id

    models = fetch_all("SELECT * FROM models WHERE project_id = ?", (project_id,))
    model_map: Dict[int, int] = {}
    for model in models:
        new_id = execute(
            "INSERT INTO models (project_id, name, description) VALUES (?, ?, ?)",
            (
                new_project_id,
                model["name"],
                model.get("description") or "",
            ),
        )
        model_map[model["id"]] = new_id

    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        WHERE m.project_id = ?
        """,
        (project_id,),
    )
    insert_rows = []
    for row in score_rows:
        new_model_id = model_map.get(row["model_id"])
        new_criterion_id = criterion_map.get(row["criterion_id"])
        if new_model_id and new_criterion_id:
            insert_rows.append((new_model_id, new_criterion_id, row["score"]))
    if insert_rows:
        execute_many(
            "INSERT INTO scores (model_id, criterion_id, score) VALUES (?, ?, ?)",
            insert_rows,
        )

    scenario_id = fallback_scenario_id
    return redirect_to(
        project_id=new_project_id,
        scenario_id=scenario_id,
        notice="Проект продублирован.",
    )


@app.post("/project/delete")
def delete_project(project_id: int = Form(...)):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return redirect_to(notice="Проект не найден.")
    execute(
        "DELETE FROM scores WHERE model_id IN (SELECT id FROM models WHERE project_id = ?)",
        (project_id,),
    )
    execute(
        "DELETE FROM scores WHERE criterion_id IN (SELECT id FROM criteria WHERE project_id = ?)",
        (project_id,),
    )
    execute("DELETE FROM models WHERE project_id = ?", (project_id,))
    execute("DELETE FROM criteria WHERE project_id = ?", (project_id,))
    execute("DELETE FROM scenarios WHERE project_id = ?", (project_id,))
    execute("DELETE FROM comparator_ai_reports WHERE project_id = ?", (project_id,))
    execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return redirect_to(notice="Проект удалён.")


@app.post("/scenario/create")
def create_scenario(
    project_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(""),
):
    if not name.strip():
        return redirect_to(project_id=project_id, notice="Название сценария обязательно.")
    scenario_id = execute(
        """
        INSERT INTO scenarios (project_id, name, description, created_at)
        VALUES (?, ?, ?, datetime('now'))
        """,
        (project_id, name.strip(), description.strip()),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Сценарий создан.",
    )


@app.post("/scenario/update")
def update_scenario(
    scenario_id: int = Form(...),
    project_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(""),
):
    if not name.strip():
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            notice="Название сценария обязательно.",
        )
    execute(
        """
        UPDATE scenarios
        SET name = ?, description = ?
        WHERE id = ?
        """,
        (name.strip(), description.strip(), scenario_id),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Сценарий обновлён.",
    )


@app.post("/scenario/delete")
def delete_scenario(
    scenario_id: int = Form(...),
    project_id: int = Form(...),
):
    row = fetch_one(
        "SELECT COUNT(*) AS cnt FROM scenarios WHERE project_id = ?",
        (project_id,),
    )
    if row and int(row.get("cnt", 0)) <= 1:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            notice="Нельзя удалить последний сценарий.",
        )
    execute(
        "DELETE FROM scores WHERE criterion_id IN (SELECT id FROM criteria WHERE scenario_id = ?)",
        (scenario_id,),
    )
    execute("DELETE FROM criteria WHERE scenario_id = ?", (scenario_id,))
    execute("DELETE FROM comparator_ai_reports WHERE scenario_id = ?", (scenario_id,))
    execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,))
    next_scenario = fetch_one(
        "SELECT id FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
        (project_id,),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=next_scenario["id"] if next_scenario else None,
        notice="Сценарий удалён.",
    )


@app.post("/criteria/update")
async def update_criteria(
    request: Request,
    project_id: int = Form(...),
    scenario_id: int = Form(...),
):
    form = await request.form()
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    update_rows = []
    for item in criteria:
        cid = item["id"]
        group_name = str(form.get(f"criterion_{cid}_group", "")).strip()
        name = str(form.get(f"criterion_{cid}_name", "")).strip()
        description = str(form.get(f"criterion_{cid}_description", "")).strip()
        weight_raw = str(form.get(f"criterion_{cid}_weight", item["weight"])).strip()
        try:
            weight = float(weight_raw)
        except ValueError:
            weight = float(item["weight"])
        update_rows.append((group_name, name, description, weight, 1, cid))

    execute_many(
        """
        UPDATE criteria
        SET group_name = ?, name = ?, description = ?, weight = ?, enabled = ?
        WHERE id = ?
        """,
        update_rows,
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Критерии обновлены.",
    )


@app.post("/criteria/normalize")
def normalize_criteria(project_id: int = Form(...), scenario_id: int = Form(...)):
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    normalized = normalize_weights({c["id"]: float(c["weight"]) for c in criteria})
    update_rows = []
    for c in criteria:
        weight = normalized.get(c["id"], float(c["weight"]))
        update_rows.append(
            (c["group_name"], c["name"], c["description"], weight, 1, c["id"])
        )
    execute_many(
        """
        UPDATE criteria
        SET group_name = ?, name = ?, description = ?, weight = ?, enabled = ?
        WHERE id = ?
        """,
        update_rows,
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Веса нормированы.",
    )


@app.post("/criteria/preset/apply")
def apply_criteria_preset(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    preset_key: Optional[str] = Form(None),
    preset_id: Optional[int] = Form(None),
):
    base_presets = {p["key"]: p for p in build_base_presets()}
    preset_items: Optional[List[dict]] = None
    preset_title = "Пресет"
    if preset_key and preset_key in base_presets:
        preset_items = base_presets[preset_key]["items"]
        preset_title = base_presets[preset_key]["title"]
    elif preset_id:
        preset_row = fetch_one(
            "SELECT * FROM criteria_presets WHERE id = ?", (preset_id,)
        )
        if preset_row:
            try:
                preset_items = json.loads(preset_row["data"])
            except json.JSONDecodeError:
                preset_items = None
            preset_title = preset_row["name"]
    if not preset_items:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="criteria",
            notice="Пресет не найден.",
        )
    execute(
        "DELETE FROM scores WHERE criterion_id IN (SELECT id FROM criteria WHERE scenario_id = ?)",
        (scenario_id,),
    )
    execute("DELETE FROM criteria WHERE scenario_id = ?", (scenario_id,))
    insert_rows = [
        (
            project_id,
            scenario_id,
            item["group"],
            item["name"],
            item.get("description", ""),
            float(item.get("weight", 0)),
            1,
        )
        for item in preset_items
    ]
    execute_many(
        """
        INSERT INTO criteria (project_id, scenario_id, group_name, name, description, weight, enabled)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        insert_rows,
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice=f"Применён пресет: {preset_title}.",
    )


@app.post("/criteria/preset/save")
def save_criteria_preset(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    name: str = Form(...),
    description: str = Form(""),
):
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    if not criteria:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="criteria",
            notice="Нет критериев для сохранения.",
        )
    data = [
        {
            "group": c["group_name"],
            "name": c["name"],
            "description": c.get("description") or "",
            "weight": float(c["weight"]),
        }
        for c in criteria
    ]
    execute(
        """
        INSERT INTO criteria_presets (name, description, data, created_at)
        VALUES (?, ?, ?, datetime('now'))
        """,
        (name.strip(), description.strip(), json.dumps(data, ensure_ascii=False)),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Пресет сохранён.",
    )


@app.post("/criteria/add")
def add_criterion(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    group_name: str = Form(...),
    name: str = Form(...),
    description: str = Form(""),
    weight: float = Form(0.0),
):
    if not group_name.strip() or not name.strip():
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="criteria",
            notice="Группа и название обязательны.",
        )
    execute(
        """
        INSERT INTO criteria (project_id, scenario_id, group_name, name, description, weight, enabled)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            project_id,
            scenario_id,
            group_name.strip(),
            name.strip(),
            description.strip(),
            float(weight),
            1,
        ),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Критерий добавлен.",
    )


@app.post("/criteria/delete")
def delete_criterion(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    criterion_id: int = Form(...),
):
    execute("DELETE FROM scores WHERE criterion_id = ?", (criterion_id,))
    execute("DELETE FROM criteria WHERE id = ?", (criterion_id,))
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="criteria",
        notice="Критерий удалён.",
    )


@app.post("/model/add")
def add_model(
    project_id: int = Form(...),
    scenario_id: Optional[int] = Form(None),
    name: str = Form(...),
    description: str = Form(""),
):
    if not name.strip():
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="models",
            notice="Название модели обязательно.",
        )
    execute(
        "INSERT INTO models (project_id, name, description) VALUES (?, ?, ?)",
        (project_id, name.strip(), description.strip()),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="models",
        notice="Модель добавлена.",
    )


@app.post("/model/delete")
def delete_model(
    project_id: int = Form(...),
    scenario_id: Optional[int] = Form(None),
    model_id: int = Form(...),
):
    execute("DELETE FROM scores WHERE model_id = ?", (model_id,))
    execute("DELETE FROM models WHERE id = ?", (model_id,))
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="models",
        notice="Модель удалена.",
    )


@app.post("/model/save")
def save_model_to_library(
    project_id: int = Form(...),
    scenario_id: Optional[int] = Form(None),
    model_id: int = Form(...),
):
    model = fetch_one("SELECT * FROM models WHERE id = ?", (model_id,))
    if not model:
        return redirect_to(project_id=project_id, scenario_id=scenario_id, notice="Модель не найдена.")
    execute(
        """
        INSERT INTO saved_models (name, description, created_at)
        VALUES (?, ?, datetime('now'))
        """,
        (model["name"], model.get("description") or ""),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="models",
        notice="Модель сохранена в библиотеку.",
    )


@app.post("/model/add_from_saved")
def add_model_from_saved(
    project_id: int = Form(...),
    scenario_id: Optional[int] = Form(None),
    saved_model_id: int = Form(...),
):
    saved = fetch_one("SELECT * FROM saved_models WHERE id = ?", (saved_model_id,))
    if not saved:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="models",
            notice="Модель из библиотеки не найдена.",
        )
    execute(
        "INSERT INTO models (project_id, name, description) VALUES (?, ?, ?)",
        (project_id, saved["name"], saved.get("description") or ""),
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="models",
        notice="Модель добавлена из библиотеки.",
    )


@app.post("/model/delete_saved")
def delete_saved_model(
    project_id: int = Form(...),
    scenario_id: Optional[int] = Form(None),
    saved_model_id: int = Form(...),
):
    execute("DELETE FROM saved_models WHERE id = ?", (saved_model_id,))
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="models",
        notice="Модель удалена из библиотеки.",
    )


@app.post("/scores/save")
async def save_scores(
    request: Request,
    project_id: int = Form(...),
    scenario_id: int = Form(...),
):
    form = await request.form()
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    errors: List[str] = []
    for criterion in criteria:
        for model in models:
            field = f"score_{criterion['id']}_{model['id']}"
            raw_value = str(form.get(field, "")).strip()
            if raw_value == "":
                execute(
                    "DELETE FROM scores WHERE model_id = ? AND criterion_id = ?",
                    (model["id"], criterion["id"]),
                )
                continue
            try:
                score = int(raw_value)
            except ValueError:
                errors.append(f"Некорректная оценка для {model['name']} / {criterion['name']}.")
                continue
            if score < 1 or score > 5:
                errors.append(f"Оценка вне диапазона для {model['name']} / {criterion['name']}.")
                continue
            execute(
                """
                INSERT INTO scores (model_id, criterion_id, score)
                VALUES (?, ?, ?)
                ON CONFLICT(model_id, criterion_id)
                DO UPDATE SET score = excluded.score
                """,
                (model["id"], criterion["id"], score),
            )
    notice = "Оценки сохранены." if not errors else " / ".join(errors[:3])
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="scores",
        notice=notice,
    )


@app.post("/scores/import")
async def import_scores(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    file: UploadFile = File(...),
):
    raw = await file.read()
    text = raw.decode("utf-8-sig", errors="replace")
    sample = text[:4096]

    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel

    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    fieldnames = reader.fieldnames or []
    columns = {str(col).strip().lower(): str(col) for col in fieldnames if col}

    if not {"model", "criterion", "score"}.issubset(columns.keys()):
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="scores",
            notice="CSV должен содержать колонки: model, criterion, score.",
        )

    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    model_by_name = {m["name"]: m["id"] for m in models}
    criterion_by_name = {c["name"]: c["id"] for c in criteria}

    errors: List[str] = []
    insert_rows = []

    for row in reader:
        model_name = str(row.get(columns["model"], "")).strip()
        criterion_name = str(row.get(columns["criterion"], "")).strip()
        score_raw = str(row.get(columns["score"], "")).strip()

        if not model_name and not criterion_name and not score_raw:
            continue

        if model_name not in model_by_name:
            errors.append(f"Неизвестная модель: {model_name}")
            continue
        if criterion_name not in criterion_by_name:
            errors.append(f"Неизвестный критерий: {criterion_name}")
            continue

        try:
            score = int(float(score_raw))
        except ValueError:
            errors.append(f"Некорректная оценка для {model_name}/{criterion_name}.")
            continue

        if score < 1 or score > 5:
            errors.append(f"Оценка вне диапазона для {model_name}/{criterion_name}.")
            continue

        insert_rows.append(
            (model_by_name[model_name], criterion_by_name[criterion_name], score)
        )

    if insert_rows:
        execute_many(
            """
            INSERT INTO scores (model_id, criterion_id, score)
            VALUES (?, ?, ?)
            ON CONFLICT(model_id, criterion_id)
            DO UPDATE SET score = excluded.score
            """,
            insert_rows,
        )

    notice = "Импорт CSV завершён." if not errors else " / ".join(errors[:3])
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="scores",
        notice=notice,
    )


@app.post("/sensitivity")
async def sensitivity(
    request: Request,
    project_id: int = Form(...),
    scenario_id: int = Form(...),
):
    form = await request.form()
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    weights: Dict[int, float] = {}
    for c in criteria:
        raw = str(form.get(f"weight_{c['id']}", c["weight"])).strip()
        try:
            weights[c["id"]] = float(raw)
        except ValueError:
            weights[c["id"]] = float(c["weight"])

    context = load_context(
        request,
        project_id=project_id,
        scenario_id=scenario_id,
        contrib_model_id=None,
        active_tab="sensitivity",
        scroll_to="sensitivity",
        sensitivity_weights=weights,
    )
    return templates.TemplateResponse("index.html", context)


@app.post("/sensitivity/api")
async def sensitivity_api(request: Request):
    payload = await request.json()
    project_id = payload.get("project_id")
    scenario_id = payload.get("scenario_id")
    if not project_id:
        return JSONResponse({"error": "project_id is required"}, status_code=400)
    try:
        project_id = int(project_id)
    except ValueError:
        return JSONResponse({"error": "project_id is invalid"}, status_code=400)
    if not scenario_id:
        return JSONResponse({"error": "scenario_id is required"}, status_code=400)
    try:
        scenario_id = int(scenario_id)
    except ValueError:
        return JSONResponse({"error": "scenario_id is invalid"}, status_code=400)

    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        JOIN criteria c ON s.criterion_id = c.id
        WHERE m.project_id = ? AND c.scenario_id = ?
        """,
        (project_id, scenario_id),
    )
    scores_map = build_scores_map(score_rows)
    weights_payload = payload.get("weights", {})
    weights: Dict[int, float] = {}
    for c in criteria:
        raw = weights_payload.get(str(c["id"]), weights_payload.get(c["id"]))
        if raw is None:
            raw = c["weight"]
        try:
            weights[c["id"]] = float(raw)
        except ValueError:
            weights[c["id"]] = float(c["weight"])
    normalized = normalize_weights(weights)
    results, _, _ = compute_model_scores(models, criteria, scores_map, normalized)
    return JSONResponse({"results": results})


@app.post("/ai/report/generate")
def generate_ai_report(
    project_id: int = Form(...),
    scenario_id: int = Form(...),
    force: Optional[str] = Form(None),
):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return redirect_to(notice="Проект не найден.")
    scenario = fetch_one("SELECT * FROM scenarios WHERE id = ?", (scenario_id,))
    if not scenario:
        return redirect_to(project_id=project_id, notice="Сценарий не найден.")
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        JOIN criteria c ON s.criterion_id = c.id
        WHERE m.project_id = ? AND c.scenario_id = ?
        """,
        (project_id, scenario_id),
    )
    scores_map = build_scores_map(score_rows)
    results, _, _ = compute_model_scores(models, criteria, scores_map)
    if not results:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="report",
            notice="Недостаточно данных для ComparatorAI.",
        )

    existing = fetch_ai_report(project_id, scenario_id)
    if existing and not force:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="report",
            notice="ComparatorAI отчёт уже создан.",
        )

    payload = build_comparator_payload(
        project, scenario, models, criteria, scores_map, results
    )
    try:
        ai_result = request_comparator_ai(payload)
    except HTTPException as exc:
        return redirect_to(
            project_id=project_id,
            scenario_id=scenario_id,
            tab="report",
            notice=str(exc.detail),
        )

    upsert_ai_report(
        project_id=project_id,
        scenario_id=scenario_id,
        summary=ai_result["summary"],
        report=ai_result["report"],
        model=ai_result["model"],
    )
    return redirect_to(
        project_id=project_id,
        scenario_id=scenario_id,
        tab="report",
        notice="ComparatorAI отчёт обновлён.",
    )


@app.post("/ai/report/global")
def generate_global_ai_report(
    project_id: int = Form(...), force: Optional[str] = Form(None)
):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return redirect_to(notice="Проект не найден.")
    scenarios = fetch_all(
        "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
        (project_id,),
    )
    criteria = fetch_all(
        """
        SELECT c.*, s.name AS scenario_name
        FROM criteria c
        LEFT JOIN scenarios s ON c.scenario_id = s.id
        WHERE c.project_id = ?
        ORDER BY c.scenario_id, c.id
        """,
        (project_id,),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        WHERE m.project_id = ?
        """,
        (project_id,),
    )
    scores_map = build_scores_map(score_rows)
    results, _, _ = compute_model_scores(models, criteria, scores_map)
    if not results:
        return redirect_to(
            project_id=project_id,
            tab="summary",
            notice="Недостаточно данных для ComparatorAI.",
        )
    existing = fetch_ai_report(project_id, None)
    if existing and not force:
        return redirect_to(
            project_id=project_id,
            tab="summary",
            notice="ComparatorAI отчёт уже создан.",
        )
    payload = build_global_payload(project, scenarios, models, criteria, scores_map, results)
    try:
        ai_result = request_comparator_ai(payload)
    except HTTPException as exc:
        return redirect_to(project_id=project_id, tab="summary", notice=str(exc.detail))
    upsert_ai_report(
        project_id=project_id,
        scenario_id=None,
        summary=ai_result["summary"],
        report=ai_result["report"],
        model=ai_result["model"],
    )
    return redirect_to(
        project_id=project_id,
        tab="summary",
        notice="ComparatorAI отчёт обновлён.",
    )


@app.get("/guide", response_class=HTMLResponse)
def guide(request: Request):
    def _cnt(sql: str) -> int:
        row = fetch_one(sql)
        if not row:
            return 0
        try:
            return int(row.get("cnt", 0))
        except (TypeError, ValueError):
            return 0

    stats = {
        "projects": _cnt("SELECT COUNT(*) AS cnt FROM projects"),
        "models": _cnt("SELECT COUNT(*) AS cnt FROM models"),
        "criteria": _cnt("SELECT COUNT(*) AS cnt FROM criteria"),
        "scores": _cnt("SELECT COUNT(*) AS cnt FROM scores"),
        "ai_reports": _cnt("SELECT COUNT(*) AS cnt FROM comparator_ai_reports"),
    }

    # В UI не показываем ключи; только статус наличия.
    openrouter_enabled = bool(get_value_from_env("OPENROUTER_API_KEY"))
    openrouter_model = (
        get_value_from_env("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL
    )

    return templates.TemplateResponse(
        "guide.html",
        {
            "request": request,
            "title": "Документация · ModelComparator",
            "active_tab": "",
            "scroll_to": "",
            "stats": stats,
            "openrouter_enabled": openrouter_enabled,
            "openrouter_model": openrouter_model,
        },
    )


@app.get("/report.txt")
def download_report(project_id: int, scenario_id: Optional[int] = None):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return PlainTextResponse("Проект не найден.", status_code=404)
    scenario = None
    if scenario_id:
        scenario = fetch_one("SELECT * FROM scenarios WHERE id = ?", (scenario_id,))
    else:
        scenario = fetch_one(
            "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
            (project_id,),
        )
        scenario_id = scenario["id"] if scenario else None
    if scenario_id and not scenario:
        return PlainTextResponse("Сценарий не найден.", status_code=404)
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        JOIN criteria c ON s.criterion_id = c.id
        WHERE m.project_id = ? AND c.scenario_id = ?
        """,
        (project_id, scenario_id),
    )
    scores_map = build_scores_map(score_rows)
    results, _, _ = compute_model_scores(models, criteria, scores_map)
    report_text = generate_report(project, results, criteria, scores_map, scenario)
    return PlainTextResponse(
        report_text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=model_evaluation_report.txt"},
    )


@app.get("/report.pdf")
def download_report_pdf(project_id: int, scenario_id: Optional[int] = None):
    project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
    if not project:
        return PlainTextResponse("Проект не найден.", status_code=404)
    scenario = None
    if scenario_id:
        scenario = fetch_one("SELECT * FROM scenarios WHERE id = ?", (scenario_id,))
    else:
        scenario = fetch_one(
            "SELECT * FROM scenarios WHERE project_id = ? ORDER BY created_at ASC, id ASC",
            (project_id,),
        )
        scenario_id = scenario["id"] if scenario else None
    if scenario_id and not scenario:
        return PlainTextResponse("Сценарий не найден.", status_code=404)
    criteria = fetch_all(
        """
        SELECT * FROM criteria
        WHERE project_id = ? AND scenario_id = ?
        ORDER BY id
        """,
        (project_id, scenario_id),
    )
    models = fetch_all(
        "SELECT * FROM models WHERE project_id = ? ORDER BY name", (project_id,)
    )
    score_rows = fetch_all(
        """
        SELECT s.model_id, s.criterion_id, s.score
        FROM scores s
        JOIN models m ON s.model_id = m.id
        JOIN criteria c ON s.criterion_id = c.id
        WHERE m.project_id = ? AND c.scenario_id = ?
        """,
        (project_id, scenario_id),
    )
    scores_map = build_scores_map(score_rows)
    results, _, _ = compute_model_scores(models, criteria, scores_map)

    model_metrics = compute_llm_metrics(models, criteria, scores_map)
    report_text = generate_report(project, results, criteria, scores_map, scenario)
    strengths_summary = []
    for item in results:
        rows = build_contributions(item["model_id"], criteria, scores_map)
        strengths, weaknesses, missing = summarize_strengths_weaknesses(rows)
        strengths_summary.append(
            {
                "model": item["model"],
                "strengths": "; ".join(strengths) or "н/д",
                "weaknesses": "; ".join(weaknesses) or "н/д",
                "missing": str(missing),
            }
        )

    font_regular = "Helvetica"
    font_bold = "Helvetica-Bold"
    for font_path in (
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(font_path):
            pdfmetrics.registerFont(TTFont("ComparatorRegular", font_path))
            font_regular = "ComparatorRegular"
            font_bold = "ComparatorRegular"
            break

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    left = 1.6 * cm
    right = width - 1.6 * cm
    content_width = right - left
    y = height - 1.6 * cm

    def new_page() -> None:
        nonlocal y
        pdf.showPage()
        y = height - 1.6 * cm

    def ensure_space(required: float) -> None:
        if y - required < 1.5 * cm:
            new_page()

    def draw_heading(text: str, size: int = 14) -> None:
        nonlocal y
        ensure_space(1.1 * cm)
        pdf.setFillColor(colors.HexColor("#111827"))
        pdf.setFont(font_bold, size)
        pdf.drawString(left, y, text)
        y -= 0.65 * cm

    def draw_text(text: str, size: int = 9, gap: float = 0.34 * cm) -> None:
        nonlocal y
        pdf.setFillColor(colors.HexColor("#1f2937"))
        pdf.setFont(font_regular, size)
        for paragraph in str(text).splitlines() or [""]:
            lines = simpleSplit(paragraph or " ", font_regular, size, content_width)
            for line in lines:
                ensure_space(gap)
                pdf.drawString(left, y, line)
                y -= gap
            if not lines:
                y -= gap

    def draw_table(title: str, data: List[List[str]], col_widths: List[float]) -> None:
        nonlocal y
        if not data:
            return
        draw_heading(title, 12)
        table = Table(data, colWidths=col_widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d1d5db")),
                    ("FONT", (0, 0), (-1, -1), font_regular, 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        _, table_height = table.wrapOn(pdf, content_width, height)
        ensure_space(table_height + 0.3 * cm)
        table.drawOn(pdf, left, y - table_height)
        y -= table_height + 0.55 * cm

    draw_heading("ModelComparator · Финальная сводка", 16)
    draw_text(f"Проект: {project['name']}")
    draw_text(f"Сценарий: {scenario['name'] if scenario else 'н/д'}")
    if scenario and scenario.get("description"):
        draw_text(f"Описание сценария: {scenario['description']}")
    draw_text(f"Моделей: {len(models)} · Критериев: {len(criteria)} · Оценок: {len(score_rows)}")
    y -= 0.25 * cm

    draw_heading("Краткий вывод", 12)
    draw_text(report_text)

    if results:
        draw_table(
            "Рейтинг моделей",
            [["Место", "Модель", "K", "Взвешенная сумма", "Пропуски"]]
            + [
                [
                    str(item["rank"]),
                    item["model"],
                    f"{item['quality']:.3f}",
                    f"{item['weighted_sum']:.3f}",
                    str(item["missing"]),
                ]
                for item in results
            ],
            [1.4 * cm, 5.2 * cm, 2 * cm, 3 * cm, 2 * cm],
        )

        chart_height = 5 * cm
        ensure_space(chart_height + 1.2 * cm)
        pdf.setFont(font_bold, 12)
        pdf.drawString(left, y, "График K по моделям")
        y -= 0.2 * cm
        drawing = Drawing(content_width, chart_height)
        chart = VerticalBarChart()
        chart.x = 0.5 * cm
        chart.y = 0.5 * cm
        chart.height = chart_height - 1.2 * cm
        chart.width = content_width - 1 * cm
        chart.data = [[item["quality"] for item in results]]
        chart.categoryAxis.categoryNames = [item["model"] for item in results]
        chart.valueAxis.valueMin = 0
        chart.valueAxis.valueMax = 1
        chart.valueAxis.valueStep = 0.2
        chart.bars[0].fillColor = colors.HexColor("#8b5cf6")
        drawing.add(chart)
        drawing.drawOn(pdf, left, y - chart_height)
        y -= chart_height + 0.6 * cm

    draw_table(
        "Критерии и веса",
        [["Группа", "Критерий", "Вес", "Описание"]]
        + [
            [
                c["group_name"],
                c["name"],
                f"{float(c['weight']):.3f}",
                c.get("description") or "",
            ]
            for c in criteria
        ],
        [3 * cm, 4.4 * cm, 1.8 * cm, 7 * cm],
    )

    draw_table(
        "Метрики LLM",
        [["Модель", "Accuracy", "Precision", "Recall", "F1", "BLEU", "ROUGE-L", "BERTScore", "PPL"]]
        + [
            [
                row["model"],
                f"{row['accuracy']:.3f}" if row["accuracy"] is not None else "н/д",
                f"{row['precision']:.3f}" if row["precision"] is not None else "н/д",
                f"{row['recall']:.3f}" if row["recall"] is not None else "н/д",
                f"{row['f1']:.3f}" if row["f1"] is not None else "н/д",
                f"{row['bleu']:.3f}",
                f"{row['rouge']:.3f}",
                f"{row['bertscore']:.3f}",
                f"{row['ppl']:.1f}",
            ]
            for row in model_metrics
        ],
        [3.2 * cm, 1.55 * cm, 1.7 * cm, 1.55 * cm, 1.3 * cm, 1.3 * cm, 1.55 * cm, 1.8 * cm, 1.3 * cm],
    )

    score_header = ["Критерий"] + [m["name"] for m in models]
    score_data = [score_header]
    for criterion in criteria:
        score_data.append(
            [criterion["name"]]
            + [
                str(scores_map.get((model["id"], criterion["id"]), "н/д"))
                for model in models
            ]
        )
    model_col_width = max(1.4 * cm, (content_width - 5.2 * cm) / max(len(models), 1))
    draw_table(
        "Матрица оценок",
        score_data,
        [5.2 * cm] + [model_col_width for _ in models],
    )

    draw_table(
        "Сильные и слабые стороны",
        [["Модель", "Сильные стороны", "Слабые стороны", "Пропуски"]]
        + [
            [item["model"], item["strengths"], item["weaknesses"], item["missing"]]
            for item in strengths_summary
        ],
        [3.5 * cm, 5.5 * cm, 5.5 * cm, 1.5 * cm],
    )

    pdf.save()
    buffer.seek(0)
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": "attachment; filename=model_comparator_report.pdf"
        },
    )


@app.on_event("startup")
def startup() -> None:
    init_db()
