import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st

DB_PATH = "data.db"

DEFAULT_CRITERIA = [
    {
        "group": "Точность",
        "name": "Точность ответа",
        "description": "Насколько ответ корректен и релевантен запросу.",
        "weight": 0.20,
    },
    {
        "group": "Точность",
        "name": "Логичность и структура",
        "description": "Насколько ответ логичен, структурирован и последовательен.",
        "weight": 0.15,
    },
    {
        "group": "Точность",
        "name": "Глубина и полнота ответа",
        "description": "Покрытие всех аспектов запроса с достаточной детализацией.",
        "weight": 0.10,
    },
    {
        "group": "Точность",
        "name": "Адекватность формата",
        "description": "Соответствие формата ответа задаче (таблицы, код, шаги).",
        "weight": 0.05,
    },
    {
        "group": "Устойчивость",
        "name": "Обработка сложных запросов",
        "description": "Работа с многоэтапными или сложными запросами.",
        "weight": 0.10,
    },
    {
        "group": "Устойчивость",
        "name": "Восприятие неоднозначности",
        "description": "Обработка неясных или двусмысленных запросов.",
        "weight": 0.05,
    },
    {
        "group": "Устойчивость",
        "name": "Устойчивость к когнитивной нагрузке",
        "description": "Стабильность на больших объёмах и сложных входах.",
        "weight": 0.10,
    },
    {
        "group": "Устойчивость",
        "name": "Эффективность исправления ошибок",
        "description": "Исправление опечаток и ошибок без потери смысла.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Чувствительность к контексту",
        "description": "Учитывает предыдущие запросы и контекст диалога.",
        "weight": 0.10,
    },
    {
        "group": "Контекст",
        "name": "Адаптивность к стилю общения",
        "description": "Подстраивается под стиль общения пользователя.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Контекстная согласованность",
        "description": "Сохраняет связность и согласованность контекста.",
        "weight": 0.05,
    },
]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                scenario TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS criteria (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                group_name TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                weight REAL NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_id INTEGER NOT NULL,
                criterion_id INTEGER NOT NULL,
                score INTEGER NOT NULL,
                UNIQUE (model_id, criterion_id),
                FOREIGN KEY (model_id) REFERENCES models(id),
                FOREIGN KEY (criterion_id) REFERENCES criteria(id)
            );
            """
        )
        conn.commit()


def fetch_all(query: str, params: tuple = ()) -> List[dict]:
    with get_conn() as conn:
        cur = conn.execute(query, params)
        rows = cur.fetchall()
        return [dict(row) for row in rows]


def fetch_one(query: str, params: tuple = ()) -> Optional[dict]:
    with get_conn() as conn:
        cur = conn.execute(query, params)
        row = cur.fetchone()
        return dict(row) if row else None


def execute(query: str, params: tuple = ()) -> int:
    with get_conn() as conn:
        cur = conn.execute(query, params)
        conn.commit()
        return cur.lastrowid


def execute_many(query: str, params_list: List[tuple]) -> None:
    with get_conn() as conn:
        conn.executemany(query, params_list)
        conn.commit()


def ensure_default_criteria(project_id: int) -> None:
    existing = fetch_one(
        "SELECT COUNT(*) AS cnt FROM criteria WHERE project_id = ?", (project_id,)
    )
    if existing and existing["cnt"] > 0:
        return
    rows = [
        (
            project_id,
            item["group"],
            item["name"],
            item["description"],
            item["weight"],
            1,
        )
        for item in DEFAULT_CRITERIA
    ]
    execute_many(
        """
        INSERT INTO criteria (project_id, group_name, name, description, weight, enabled)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def interpret_quality(score: float) -> str:
    if score >= 0.90:
        return "Отличная модель, рекомендуется к применению."
    if score >= 0.75:
        return "Хорошая модель, подходит для большинства задач."
    if score >= 0.60:
        return "Приемлемая модель, требуется доработка."
    if score >= 0.40:
        return "Слабая модель, нужна настройка или замена."
    return "Не рекомендуется к применению."


def build_scores_map(rows: List[dict]) -> Dict[Tuple[int, int], int]:
    return {(row["model_id"], row["criterion_id"]): row["score"] for row in rows}


def compute_model_scores(
    models: List[dict],
    criteria: List[dict],
    scores_map: Dict[Tuple[int, int], int],
    weights_override: Optional[Dict[int, float]] = None,
) -> Tuple[List[dict], float, List[dict]]:
    enabled = [c for c in criteria if c["enabled"]]
    if weights_override is None:
        weights_override = {c["id"]: float(c["weight"]) for c in enabled}
    weight_sum = sum(weights_override.values())
    if not models or not enabled or weight_sum <= 0:
        return [], 0.0, enabled
    smax = 5 * weight_sum
    results: List[dict] = []
    for model in models:
        total = 0.0
        missing = 0
        for criterion in enabled:
            score = scores_map.get((model["id"], criterion["id"]))
            if score is None:
                missing += 1
                continue
            total += weights_override.get(criterion["id"], 0.0) * float(score)
        quality = total / smax if smax else 0.0
        results.append(
            {
                "model_id": model["id"],
                "model": model["name"],
                "weighted_sum": total,
                "quality": quality,
                "missing": missing,
            }
        )
    results.sort(key=lambda item: item["quality"], reverse=True)
    for idx, item in enumerate(results, start=1):
        item["rank"] = idx
    return results, smax, enabled


def normalize_weights(weights: Dict[int, float]) -> Dict[int, float]:
    total = sum(weights.values())
    if total <= 0:
        return weights
    return {key: value / total for key, value in weights.items()}


def build_contributions(
    model_id: int,
    criteria: List[dict],
    scores_map: Dict[Tuple[int, int], int],
    weights_override: Optional[Dict[int, float]] = None,
) -> List[dict]:
    enabled = [c for c in criteria if c["enabled"]]
    if weights_override is None:
        weights_override = {c["id"]: float(c["weight"]) for c in enabled}
    rows: List[dict] = []
    for criterion in enabled:
        weight = float(weights_override.get(criterion["id"], criterion["weight"]))
        score = scores_map.get((model_id, criterion["id"]))
        contribution = weight * float(score) if score is not None else None
        rows.append(
            {
                "criterion_id": criterion["id"],
                "criterion": criterion["name"],
                "weight": weight,
                "score": score,
                "contribution": contribution,
            }
        )
    return rows


def summarize_strengths_weaknesses(
    contribution_rows: List[dict], top_n: int = 3
) -> Tuple[List[str], List[str], int]:
    scored = [row for row in contribution_rows if row["score"] is not None]
    missing = len(contribution_rows) - len(scored)
    if not scored:
        return [], [], missing
    strengths = sorted(
        scored, key=lambda item: item["contribution"], reverse=True
    )[:top_n]
    weaknesses = sorted(scored, key=lambda item: item["contribution"])[:top_n]

    def format_item(item: dict) -> str:
        return (
            f"{item['criterion']} (оценка {item['score']}, вклад {item['contribution']:.2f})"
        )

    return (
        [format_item(item) for item in strengths],
        [format_item(item) for item in weaknesses],
        missing,
    )


def build_gap_analysis(
    leader_id: int,
    runner_id: int,
    criteria: List[dict],
    scores_map: Dict[Tuple[int, int], int],
    weights_override: Optional[Dict[int, float]] = None,
) -> List[dict]:
    enabled = [c for c in criteria if c["enabled"]]
    if weights_override is None:
        weights_override = {c["id"]: float(c["weight"]) for c in enabled}
    rows: List[dict] = []
    for criterion in enabled:
        leader_score = scores_map.get((leader_id, criterion["id"]))
        runner_score = scores_map.get((runner_id, criterion["id"]))
        if leader_score is None or runner_score is None:
            continue
        weight = float(weights_override.get(criterion["id"], criterion["weight"]))
        gap = (leader_score - runner_score) * weight
        rows.append(
            {
                "criterion": criterion["name"],
                "leader_score": leader_score,
                "runner_score": runner_score,
                "weight": weight,
                "gap": gap,
            }
        )
    return rows


def generate_report(
    project: dict,
    results: List[dict],
    criteria: List[dict],
    scores_map: Dict[Tuple[int, int], int],
) -> str:
    if not results:
        return "Недостаточно данных для формирования отчёта."
    leader = results[0]
    runner = results[1] if len(results) > 1 else None
    interpretation = interpret_quality(leader["quality"])
    enabled = [c for c in criteria if c["enabled"]]
    weight_map = {c["id"]: float(c["weight"]) for c in enabled}
    leader_contrib = build_contributions(
        leader["model_id"], criteria, scores_map, weight_map
    )
    scored_contrib = [row for row in leader_contrib if row["contribution"] is not None]
    top_contributions = ", ".join(
        [row["criterion"] for row in sorted(scored_contrib, key=lambda r: r["contribution"], reverse=True)[:3]]
    ) or "н/д"
    margin = 0.0
    if runner:
        margin = leader["quality"] - runner["quality"]
    stability = (
        "Выбор чувствителен к изменениям весов."
        if margin < 0.05
        else "Выбор выглядит стабильным."
    )
    conditions = []
    leader_advantages = []
    leader_weaknesses = []
    if runner:
        gaps = build_gap_analysis(
            leader["model_id"], runner["model_id"], criteria, scores_map, weight_map
        )
        leader_advantages = sorted(
            [g for g in gaps if g["gap"] > 0], key=lambda g: g["gap"], reverse=True
        )
        runner_adv = sorted([g for g in gaps if g["gap"] < 0], key=lambda g: g["gap"])
        leader_weaknesses = runner_adv
        if runner_adv:
            key_risks = ", ".join([g["criterion"] for g in runner_adv[:3]])
            conditions.append(
                f"Если повысить веса критериев, где сильнее {runner['model']} ({key_risks}), лидер может измениться."
            )
        if margin < 0.05:
            conditions.append("Отрыв от второго места небольшой, поэтому выбор чувствителен к настройке весов.")
    if leader["missing"] > 0:
        conditions.append("Есть пропуски в оценках — при их заполнении итог может поменяться.")
    if not conditions:
        conditions.append("При текущих данных и весах смены лидера не ожидается.")
    strengths, weaknesses, missing = summarize_strengths_weaknesses(leader_contrib)
    lines = [
        "Итоговый отчёт",
        f"Проект: {project['name']}",
        f"Сценарий: {project.get('scenario') or 'н/д'}",
        "",
        f"Рекомендуемая модель: {leader['model']}",
        f"Интегральная оценка (K): {leader['quality']:.3f}",
        f"Интерпретация: {interpretation}",
        "",
        "Почему именно эта модель:",
        f"- Ключевые критерии вклада: {top_contributions}",
        f"- Отрыв от второго места: {margin:.3f}",
        f"- {stability}",
    ]
    if runner:
        lines.extend(
            [
                f"- Ближайший конкурент: {runner['model']}",
            ]
        )
        if leader_advantages:
            leader_keys = ", ".join([g["criterion"] for g in leader_advantages[:3]])
            lines.append(f"- Наибольшее преимущество по критериям: {leader_keys}")
        if leader_weaknesses:
            weak_keys = ", ".join([g["criterion"] for g in leader_weaknesses[:3]])
            lines.append(f"- Где лидер уступает: {weak_keys}")
    if strengths:
        lines.append(f"- Сильные стороны лидера: {', '.join(strengths)}")
    if weaknesses:
        lines.append(f"- Слабые стороны лидера: {', '.join(weaknesses)}")
    if missing:
        lines.append(f"- Пропуски в оценках лидера: {missing}")
    lines.extend(
        [
            "",
            "Условия, при которых выбор может измениться:",
            *[f"- {item}" for item in conditions],
        ]
    )
    lines.append("")
    lines.append("Примечание: расчёт основан на включённых критериях и текущих весах.")
    return "\n".join(lines)


st.set_page_config(
    page_title="Платформа оценки моделей",
    layout="wide",
    page_icon="📊",
)

STYLES = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

:root {
    --bg: #f6f7fb;
    --card: #ffffff;
    --text: #0f172a;
    --muted: #64748b;
    --accent: #4f46e5;
    --accent-2: #22c55e;
    --border: #e5e7eb;
}

html, body, [class*="css"] {
    font-family: "Inter", system-ui, -apple-system, sans-serif;
    color: var(--text);
}

body {
    background: linear-gradient(180deg, #f7f8fc 0%, #eff2f7 100%);
}

.block-container {
    padding-top: 2.2rem;
    max-width: 1200px;
}

[data-testid="stHeader"] {
    background: transparent;
}

[data-testid="stSidebar"] {
    background: #ffffff;
    border-right: 1px solid var(--border);
}

[data-testid="stMetric"] {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 12px 16px;
    box-shadow: 0 6px 16px rgba(15, 23, 42, 0.06);
}

div[data-baseweb="tab-list"] {
    gap: 8px;
    background: #ffffff;
    padding: 8px;
    border-radius: 14px;
    border: 1px solid var(--border);
    box-shadow: 0 4px 12px rgba(15, 23, 42, 0.05);
}

button[data-baseweb="tab"] {
    border-radius: 10px;
    background: #f3f4f6;
    padding: 8px 14px;
    font-weight: 600;
}

button[data-baseweb="tab"][aria-selected="true"] {
    background: var(--accent);
    color: #ffffff;
}

.hero {
    background: linear-gradient(135deg, #4f46e5 0%, #2563eb 45%, #0ea5e9 100%);
    color: #ffffff;
    padding: 28px 32px;
    border-radius: 24px;
    margin-bottom: 18px;
    box-shadow: 0 18px 36px rgba(37, 99, 235, 0.25);
}

.hero-title {
    font-size: 32px;
    font-weight: 700;
    margin-bottom: 6px;
}

.hero-subtitle {
    font-size: 16px;
    opacity: 0.92;
    margin-bottom: 12px;
}

.hero-meta {
    font-size: 14px;
    opacity: 0.9;
}

.badge {
    display: inline-block;
    padding: 6px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    background: rgba(255, 255, 255, 0.18);
    margin-right: 8px;
}

.section-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 18px;
    padding: 18px 20px;
    box-shadow: 0 8px 18px rgba(15, 23, 42, 0.06);
    margin-bottom: 16px;
}

.section-title {
    font-size: 18px;
    font-weight: 700;
    margin-bottom: 8px;
}

.muted {
    color: var(--muted);
}

.stButton button {
    background: linear-gradient(135deg, #4f46e5 0%, #6366f1 100%);
    color: white;
    border-radius: 12px;
    padding: 8px 18px;
    border: none;
    font-weight: 600;
}

.stButton button:hover {
    filter: brightness(1.05);
}
</style>
"""

st.markdown(STYLES, unsafe_allow_html=True)

init_db()

projects = fetch_all("SELECT * FROM projects ORDER BY created_at DESC")

with st.sidebar:
    st.header("Проект")
    selected_project = None
    if projects:
        selected_project = st.selectbox(
            "Выберите проект",
            projects,
            format_func=lambda item: item["name"],
        )
    with st.expander("Создать новый проект"):
        with st.form("create_project"):
            name = st.text_input("Название проекта")
            scenario = st.text_area("Сценарий")
            submitted = st.form_submit_button("Создать проект")
            if submitted:
                if not name.strip():
                    st.warning("Название проекта обязательно.")
                else:
                    project_id = execute(
                        "INSERT INTO projects (name, scenario, created_at) VALUES (?, ?, ?)",
                        (name.strip(), scenario.strip(), datetime.utcnow().isoformat()),
                    )
                    ensure_default_criteria(project_id)
                    st.session_state["project_id"] = project_id
                    st.rerun()

if not projects and not st.session_state.get("project_id"):
    st.info("Создайте проект, чтобы начать.")
    st.stop()

project_id = st.session_state.get("project_id")
if selected_project:
    project_id = selected_project["id"]

if not project_id:
    st.info("Выберите проект, чтобы продолжить.")
    st.stop()

project = fetch_one("SELECT * FROM projects WHERE id = ?", (project_id,))
ensure_default_criteria(project_id)

criteria = fetch_all(
    "SELECT * FROM criteria WHERE project_id = ? ORDER BY id", (project_id,)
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

st.markdown(
    f"""
    <div class="hero">
        <div class="hero-title">Платформа оценки моделей</div>
        <div class="hero-subtitle">Сравнивайте модели по прозрачным критериям и получайте обоснованные рекомендации.</div>
        <div>
            <span class="badge">Рейтинг</span>
            <span class="badge">Вклад критериев</span>
            <span class="badge">Отчёт</span>
        </div>
        <div class="hero-meta">Проект: <b>{project['name']}</b> · Моделей: {len(models)} · Критериев: {len(criteria)}</div>
    </div>
    """,
    unsafe_allow_html=True,
)

if project.get("scenario"):
    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Сценарий проекта</div>', unsafe_allow_html=True)
    st.write(project["scenario"])
    st.markdown("</div>", unsafe_allow_html=True)

tabs = st.tabs(
    [
        "Обзор",
        "Критерии",
        "Модели",
        "Оценки",
        "Сравнение",
        "Чувствительность",
        "Отчёт",
    ]
)

with tabs[0]:
    st.subheader("Обзор проекта")
    model_count = len(models)
    criteria_count = len(criteria)
    results, _, _ = compute_model_scores(models, criteria, scores_map)
    leader = results[0]["model"] if results else "н/д"
    col1, col2, col3 = st.columns(3)
    col1.metric("Модели", model_count)
    col2.metric("Критерии", criteria_count)
    col3.metric("Текущий лидер", leader)
    st.caption(
        f"Последний расчёт: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}"
    )

with tabs[1]:
    st.subheader("Настройка критериев")
    if not criteria:
        st.info("Критерии не найдены.")
    else:
        st.caption("Изменяйте веса и включайте только значимые критерии.")
        criteria_df = pd.DataFrame(criteria)
        criteria_df = criteria_df[
            ["id", "group_name", "name", "description", "weight", "enabled"]
        ]
        edited = st.data_editor(
            criteria_df,
            column_config={
                "id": st.column_config.NumberColumn("ID", disabled=True),
                "group_name": st.column_config.TextColumn("Группа"),
                "name": st.column_config.TextColumn("Критерий"),
                "description": st.column_config.TextColumn("Описание"),
                "weight": st.column_config.NumberColumn(
                    "Вес", min_value=0.0, max_value=1.0, step=0.01
                ),
                "enabled": st.column_config.CheckboxColumn("Вкл."),
            },
            hide_index=True,
            use_container_width=True,
        )
        cols = st.columns(2)
        if cols[0].button("Сохранить изменения"):
            update_rows = []
            for _, row in edited.iterrows():
                update_rows.append(
                    (
                        row["group_name"],
                        row["name"],
                        row["description"],
                        float(row["weight"]),
                        int(row["enabled"]),
                        int(row["id"]),
                    )
                )
            execute_many(
                """
                UPDATE criteria
                SET group_name = ?, name = ?, description = ?, weight = ?, enabled = ?
                WHERE id = ?
                """,
                update_rows,
            )
            st.success("Критерии обновлены.")
            st.rerun()
        if cols[1].button("Нормировать веса"):
            weight_map = {
                int(row["id"]): float(row["weight"])
                for _, row in edited.iterrows()
                if int(row["enabled"]) == 1
            }
            normalized = normalize_weights(weight_map)
            update_rows = []
            for _, row in edited.iterrows():
                weight = (
                    normalized.get(int(row["id"]), float(row["weight"]))
                    if int(row["enabled"]) == 1
                    else float(row["weight"])
                )
                update_rows.append(
                    (
                        row["group_name"],
                        row["name"],
                        row["description"],
                        float(weight),
                        int(row["enabled"]),
                        int(row["id"]),
                    )
                )
            execute_many(
                """
                UPDATE criteria
                SET group_name = ?, name = ?, description = ?, weight = ?, enabled = ?
                WHERE id = ?
                """,
                update_rows,
            )
            st.success("Веса нормированы.")
            st.rerun()

    st.markdown("---")
    st.subheader("Добавить критерий")
    with st.form("add_criterion"):
        group_name = st.text_input("Группа")
        name = st.text_input("Название критерия")
        description = st.text_area("Описание")
        weight = st.number_input("Вес", min_value=0.0, max_value=1.0, step=0.01)
        enabled = st.checkbox("Включен", value=True)
        submitted = st.form_submit_button("Добавить критерий")
        if submitted:
            if not group_name.strip() or not name.strip():
                st.warning("Группа и название обязательны.")
            else:
                execute(
                    """
                    INSERT INTO criteria (project_id, group_name, name, description, weight, enabled)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project_id,
                        group_name.strip(),
                        name.strip(),
                        description.strip(),
                        float(weight),
                        1 if enabled else 0,
                    ),
                )
                st.success("Критерий добавлен.")
                st.rerun()

with tabs[2]:
    st.subheader("Модели")
    if models:
        st.dataframe(pd.DataFrame(models)[["id", "name", "description"]], hide_index=True)
    else:
        st.info("Модели ещё не добавлены.")
    with st.form("add_model"):
        name = st.text_input("Название модели")
        description = st.text_area("Описание")
        submitted = st.form_submit_button("Добавить модель")
        if submitted:
            if not name.strip():
                st.warning("Название модели обязательно.")
            else:
                execute(
                    "INSERT INTO models (project_id, name, description) VALUES (?, ?, ?)",
                    (project_id, name.strip(), description.strip()),
                )
                st.success("Модель добавлена.")
                st.rerun()

with tabs[3]:
    st.subheader("Ввод оценок")
    if not models or not criteria:
        st.info("Добавьте модели и критерии перед вводом оценок.")
    else:
        criteria_rows = sorted(criteria, key=lambda item: item["id"])
        score_df = pd.DataFrame(
            {
                "criterion_id": [c["id"] for c in criteria_rows],
                "criterion": [c["name"] for c in criteria_rows],
            }
        )
        for model in models:
            column_values = []
            for criterion in criteria_rows:
                column_values.append(scores_map.get((model["id"], criterion["id"])))
            score_df[model["name"]] = column_values

        edited_scores = st.data_editor(
            score_df,
            column_config={
                "criterion_id": st.column_config.NumberColumn(
                    "ID критерия", disabled=True
                ),
                "criterion": st.column_config.TextColumn("Критерий", disabled=True),
                **{
                    model["name"]: st.column_config.NumberColumn(
                        model["name"], min_value=1, max_value=5, step=1
                    )
                    for model in models
                },
            },
            hide_index=True,
            use_container_width=True,
        )
        if st.button("Сохранить оценки"):
            errors = []
            for _, row in edited_scores.iterrows():
                criterion_id = int(row["criterion_id"])
                for model in models:
                    value = row.get(model["name"])
                    if pd.isna(value):
                        execute(
                            "DELETE FROM scores WHERE model_id = ? AND criterion_id = ?",
                            (model["id"], criterion_id),
                        )
                        continue
                    score = int(value)
                    if score < 1 or score > 5:
                        errors.append(
                            f"Оценка вне диапазона для {model['name']} / {row['criterion']}."
                        )
                        continue
                    execute(
                        """
                        INSERT INTO scores (model_id, criterion_id, score)
                        VALUES (?, ?, ?)
                        ON CONFLICT(model_id, criterion_id)
                        DO UPDATE SET score = excluded.score
                        """,
                        (model["id"], criterion_id, score),
                    )
            if errors:
                st.warning("\n".join(errors))
            else:
                st.success("Оценки сохранены.")
            st.rerun()

    st.markdown("---")
    st.subheader("Импорт оценок из CSV")
    st.caption("Колонки CSV: model, criterion, score")
    upload = st.file_uploader("Загрузить CSV", type=["csv"])
    if upload is not None:
        df = pd.read_csv(upload)
        columns = {col.lower(): col for col in df.columns}
        if not {"model", "criterion", "score"}.issubset(columns.keys()):
            st.warning("CSV должен содержать колонки: model, criterion, score.")
        else:
            model_by_name = {m["name"]: m["id"] for m in models}
            criterion_by_name = {c["name"]: c["id"] for c in criteria}
            errors = []
            insert_rows = []
            for _, row in df.iterrows():
                model_name = str(row[columns["model"]]).strip()
                criterion_name = str(row[columns["criterion"]]).strip()
                score_value = row[columns["score"]]
                if model_name not in model_by_name:
                    errors.append(f"Неизвестная модель: {model_name}")
                    continue
                if criterion_name not in criterion_by_name:
                    errors.append(f"Неизвестный критерий: {criterion_name}")
                    continue
                try:
                    score = int(score_value)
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
            if errors:
                st.warning("\n".join(errors))
            else:
                st.success("Импорт CSV завершен.")
            st.rerun()

with tabs[4]:
    st.subheader("Сравнение моделей")
    if not models:
        st.info("Добавьте модели для расчёта.")
    else:
        results, smax, enabled = compute_model_scores(models, criteria, scores_map)
        if not enabled:
            st.warning("Нет включенных критериев.")
        elif not results:
            st.warning("Нет данных для оценки.")
        else:
            if any(item["missing"] > 0 for item in results):
                st.warning("Есть пропущенные оценки; результаты могут быть неполными.")
            leader = results[0]
            runner = results[1] if len(results) > 1 else None
            margin = leader["quality"] - runner["quality"] if runner else 0.0
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Лидер", leader["model"])
            col2.metric("K лидера", f"{leader['quality']:.3f}")
            col3.metric("Отрыв", f"{margin:.3f}" if runner else "н/д")
            col4.metric("Пропуски", leader["missing"])
            st.caption("K — нормированная интегральная оценка с учётом весов критериев.")

            score_tabs = st.tabs(
                [
                    "Рейтинг",
                    "Вклад критериев",
                    "Сильные/слабые стороны",
                    "Почему победила",
                ]
            )

            with score_tabs[0]:
                st.markdown("#### Таблица рейтинга")
                eval_df = pd.DataFrame(
                    [
                        {
                            "Место": item["rank"],
                            "Модель": item["model"],
                            "Взвешенная сумма": round(item["weighted_sum"], 3),
                            "K": round(item["quality"], 3),
                            "Интерпретация": interpret_quality(item["quality"]),
                            "Пропуски": item["missing"],
                        }
                        for item in results
                    ]
                )
                styled_eval = eval_df.style.format(
                    {"K": "{:.3f}", "Взвешенная сумма": "{:.3f}"}
                ).background_gradient(subset=["K"], cmap="Blues")
                st.dataframe(styled_eval, hide_index=True, use_container_width=True)

            with score_tabs[1]:
                st.markdown("#### Вклад критериев")
                selected_model = st.selectbox(
                    "Выберите модель",
                    results,
                    format_func=lambda item: item["model"],
                    key="contrib_model",
                )
                if selected_model:
                    contrib_rows = build_contributions(
                        selected_model["model_id"], criteria, scores_map
                    )
                    contrib_df = pd.DataFrame(
                        [
                            {
                                "Критерий": row["criterion"],
                                "Вес": round(row["weight"], 3),
                                "Оценка": row["score"] if row["score"] is not None else "н/д",
                                "Вклад": round(row["contribution"], 3)
                                if row["contribution"] is not None
                                else None,
                            }
                            for row in contrib_rows
                        ]
                    ).sort_values(by="Вклад", ascending=False, na_position="last")
                    styled_contrib = contrib_df.style.background_gradient(
                        subset=["Вклад"], cmap="Purples"
                    )
                    st.dataframe(
                        styled_contrib, hide_index=True, use_container_width=True
                    )
                    chart_df = contrib_df.set_index("Критерий")["Вклад"].fillna(0)
                    st.bar_chart(chart_df)

            with score_tabs[2]:
                st.markdown("#### Сильные и слабые стороны моделей")
                st.caption(
                    "Определяются по максимальному и минимальному вкладу критериев."
                )
                summary_rows = []
                for item in results:
                    contrib_rows = build_contributions(
                        item["model_id"], criteria, scores_map
                    )
                    strengths, weaknesses, missing = summarize_strengths_weaknesses(
                        contrib_rows
                    )
                    summary_rows.append(
                        {
                            "Модель": item["model"],
                            "Сильные стороны": "; ".join(strengths) or "н/д",
                            "Слабые стороны": "; ".join(weaknesses) or "н/д",
                            "Пропуски": missing,
                        }
                    )
                summary_df = pd.DataFrame(summary_rows)
                st.dataframe(summary_df, hide_index=True, use_container_width=True)

            with score_tabs[3]:
                st.markdown("#### Почему победила модель")
                st.success(
                    f"Победила {leader['model']} с K={leader['quality']:.3f}."
                )
                if runner:
                    gaps = build_gap_analysis(
                        leader["model_id"], runner["model_id"], criteria, scores_map
                    )
                    leader_adv = sorted(
                        [g for g in gaps if g["gap"] > 0],
                        key=lambda g: g["gap"],
                        reverse=True,
                    )
                    runner_adv = sorted(
                        [g for g in gaps if g["gap"] < 0], key=lambda g: g["gap"]
                    )
                    if leader_adv:
                        lead_list = ", ".join(
                            [g["criterion"] for g in leader_adv[:3]]
                        )
                        st.info(
                            f"Ключевые преимущества лидера: {lead_list}."
                        )
                    if runner_adv:
                        risk_list = ", ".join(
                            [g["criterion"] for g in runner_adv[:3]]
                        )
                        st.warning(
                            f"Риск смены лидера при росте весов: {risk_list}."
                        )
                    gap_df = pd.DataFrame(
                        [
                            {
                                "Критерий": g["criterion"],
                                "Лидер": g["leader_score"],
                                "Конкурент": g["runner_score"],
                                "Взвешенный разрыв": round(g["gap"], 3),
                            }
                            for g in sorted(
                                gaps, key=lambda g: abs(g["gap"]), reverse=True
                            )[:6]
                        ]
                    )
                    if not gap_df.empty:
                        st.dataframe(
                            gap_df, hide_index=True, use_container_width=True
                        )
                else:
                    st.info(
                        "В проекте только одна модель — сравнение по конкурентам недоступно."
                    )

with tabs[5]:
    st.subheader("Анализ чувствительности")
    if not models or not criteria:
        st.info("Добавьте модели и критерии для анализа чувствительности.")
    else:
        enabled = [c for c in criteria if c["enabled"]]
        if not enabled:
            st.warning("Включите хотя бы один критерий.")
        else:
            st.caption("Меняйте веса, чтобы увидеть изменение лидера.")
            slider_weights = {}
            for criterion in enabled:
                slider_weights[criterion["id"]] = st.slider(
                    criterion["name"],
                    min_value=0.0,
                    max_value=1.0,
                    value=float(criterion["weight"]),
                    step=0.01,
                )
            normalized = normalize_weights(slider_weights)
            base_results, _, _ = compute_model_scores(models, criteria, scores_map)
            new_results, _, _ = compute_model_scores(
                models, criteria, scores_map, normalized
            )
            if not base_results or not new_results:
                st.warning("Недостаточно данных для анализа чувствительности.")
            else:
                base_leader = base_results[0]["model"]
                new_leader = new_results[0]["model"]
                col1, col2 = st.columns(2)
                col1.metric("Базовый лидер", base_leader)
                col2.metric("Новый лидер", new_leader)
                if base_leader != new_leader:
                    st.warning("Лидер изменился после корректировки весов.")
                comparison = pd.DataFrame(
                    {
                        "Модель": [item["model"] for item in new_results],
                        "Базовый K": [item["quality"] for item in base_results],
                        "Новый K": [item["quality"] for item in new_results],
                    }
                )
                st.dataframe(comparison, hide_index=True, use_container_width=True)

with tabs[6]:
    st.subheader("Отчёт")
    results, _, _ = compute_model_scores(models, criteria, scores_map)
    report_text = generate_report(project, results, criteria, scores_map)
    if results:
        leader = results[0]
        runner = results[1] if len(results) > 1 else None
        margin = leader["quality"] - runner["quality"] if runner else 0.0
        col1, col2, col3 = st.columns(3)
        col1.metric("Рекомендована", leader["model"])
        col2.metric("K лидера", f"{leader['quality']:.3f}")
        col3.metric("Отрыв", f"{margin:.3f}" if runner else "н/д")

    st.markdown('<div class="section-card">', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Предпросмотр отчёта</div>', unsafe_allow_html=True)
    st.text_area("Предпросмотр отчёта", report_text, height=260)
    st.download_button(
        "Скачать отчёт",
        data=report_text,
        file_name="model_evaluation_report.txt",
    )
    st.markdown("</div>", unsafe_allow_html=True)
