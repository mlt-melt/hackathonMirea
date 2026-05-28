import sqlite3
from typing import Dict, List, Optional, Tuple

DB_PATH = "data.db"

DEFAULT_CRITERIA = [
    {
        "group": "Точность",
        "name": "Точность ответа",
        "description": "Насколько точно и уместно модель отвечает на запрос.",
        "weight": 0.30,
    },
    {
        "group": "Точность",
        "name": "Логичность и структура",
        "description": "Логичность, структурированность и последовательность ответа.",
        "weight": 0.20,
    },
    {
        "group": "Точность",
        "name": "Глубина и полнота ответа",
        "description": "Насколько полно и глубоко раскрыта тема запроса.",
        "weight": 0.20,
    },
    {
        "group": "Точность",
        "name": "Гибкость в интерпретации",
        "description": "Работа с неоднозначными или неточно сформулированными запросами.",
        "weight": 0.10,
    },
    {
        "group": "Точность",
        "name": "Адекватность формата",
        "description": "Соответствие формата ответа задаче (таблица, код, шаги и т.д.).",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Чувствительность к контексту",
        "description": "Учет предыдущих сообщений и контекста диалога.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Креативность",
        "description": "Способность предложить нестандартные решения или идеи.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Скорость ответа",
        "description": "Скорость реакции модели на запрос.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Адаптивность к стилю общения",
        "description": "Подстройка под стиль и тон пользователя.",
        "weight": 0.05,
    },
    {
        "group": "Устойчивость",
        "name": "Обработка сложных запросов",
        "description": "Работа с многоэтапными и сложными задачами.",
        "weight": 0.10,
    },
    {
        "group": "Устойчивость",
        "name": "Восприятие неоднозначности",
        "description": "Работа с двусмысленными и открытыми запросами.",
        "weight": 0.05,
    },
    {
        "group": "Контекст",
        "name": "Оценка релевантности источников",
        "description": "Наличие ссылок на релевантные и достоверные источники.",
        "weight": 0.05,
    },
    {
        "group": "Устойчивость",
        "name": "Эффективность исправления ошибок",
        "description": "Исправление опечаток без потери смысла запроса.",
        "weight": 0.05,
    },
    {
        "group": "Точность",
        "name": "Понимание технической специфики",
        "description": "Корректная работа со специализированными запросами.",
        "weight": 0.10,
    },
    {
        "group": "Устойчивость",
        "name": "Устойчивость к когнитивной нагрузке",
        "description": "Стабильность при больших объёмах данных и сложных вводах.",
        "weight": 0.10,
    },
    {
        "group": "Контекст",
        "name": "Интерактивность",
        "description": "Умение поддерживать диалог и задавать уточняющие вопросы.",
        "weight": 0.05,
    },
    {
        "group": "Точность",
        "name": "Анализ и синтез информации",
        "description": "Объединение данных из разных источников и обобщение.",
        "weight": 0.10,
    },
    {
        "group": "Контекст",
        "name": "Поддержка мультимодальных запросов",
        "description": "Работа с текстом, изображениями и другими форматами.",
        "weight": 0.10,
    },
    {
        "group": "Устойчивость",
        "name": "Работа с ограниченными данными",
        "description": "Осмысленные ответы при минимуме исходной информации.",
        "weight": 0.10,
    },
    {
        "group": "Контекст",
        "name": "Контекстная согласованность",
        "description": "Сохранение связности и согласованности контекста.",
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

            CREATE TABLE IF NOT EXISTS scenarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS saved_models (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS criteria_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT,
                data TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS criteria (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                scenario_id INTEGER,
                group_name TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                weight REAL NOT NULL DEFAULT 0,
                enabled INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (project_id) REFERENCES projects(id),
                FOREIGN KEY (scenario_id) REFERENCES scenarios(id)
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

            CREATE TABLE IF NOT EXISTS comparator_ai_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                scenario_id INTEGER,
                summary TEXT NOT NULL,
                report TEXT NOT NULL,
                model TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (project_id, scenario_id),
                FOREIGN KEY (project_id) REFERENCES projects(id),
                FOREIGN KEY (scenario_id) REFERENCES scenarios(id)
            );
            """
        )
        info = [row["name"] for row in conn.execute("PRAGMA table_info(criteria)")]
        if "scenario_id" not in info:
            conn.execute("ALTER TABLE criteria ADD COLUMN scenario_id INTEGER")
        report_info = [
            row["name"]
            for row in conn.execute("PRAGMA table_info(comparator_ai_reports)")
        ]
        if "scenario_id" not in report_info or "id" not in report_info:
            conn.executescript(
                """
                ALTER TABLE comparator_ai_reports RENAME TO comparator_ai_reports_old;
                CREATE TABLE comparator_ai_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    scenario_id INTEGER,
                    summary TEXT NOT NULL,
                    report TEXT NOT NULL,
                    model TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (project_id, scenario_id),
                    FOREIGN KEY (project_id) REFERENCES projects(id),
                    FOREIGN KEY (scenario_id) REFERENCES scenarios(id)
                );
                INSERT INTO comparator_ai_reports (
                    project_id,
                    scenario_id,
                    summary,
                    report,
                    model,
                    created_at,
                    updated_at
                )
                SELECT
                    project_id,
                    NULL,
                    summary,
                    report,
                    model,
                    created_at,
                    updated_at
                FROM comparator_ai_reports_old;
                DROP TABLE comparator_ai_reports_old;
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


def ensure_default_criteria(
    project_id: int, scenario_id: Optional[int] = None
) -> None:
    if scenario_id is None:
        existing = fetch_one(
            "SELECT COUNT(*) AS cnt FROM criteria WHERE project_id = ? AND scenario_id IS NULL",
            (project_id,),
        )
    else:
        existing = fetch_one(
            "SELECT COUNT(*) AS cnt FROM criteria WHERE project_id = ? AND scenario_id = ?",
            (project_id, scenario_id),
        )
    if existing and existing["cnt"] > 0:
        return
    rows = []
    for item in DEFAULT_CRITERIA:
        rows.append(
            (
                project_id,
                scenario_id,
                item["group"],
                item["name"],
                item["description"],
                item["weight"],
                1,
            )
        )
    execute_many(
        """
        INSERT INTO criteria (project_id, scenario_id, group_name, name, description, weight, enabled)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def fetch_ai_report(project_id: int, scenario_id: Optional[int]) -> Optional[dict]:
    if scenario_id is None:
        return fetch_one(
            "SELECT * FROM comparator_ai_reports WHERE project_id = ? AND scenario_id IS NULL",
            (project_id,),
        )
    return fetch_one(
        "SELECT * FROM comparator_ai_reports WHERE project_id = ? AND scenario_id = ?",
        (project_id, scenario_id),
    )


def upsert_ai_report(
    project_id: int, scenario_id: Optional[int], summary: str, report: str, model: str
) -> None:
    if scenario_id is None:
        existing = fetch_one(
            "SELECT id FROM comparator_ai_reports WHERE project_id = ? AND scenario_id IS NULL",
            (project_id,),
        )
        if existing:
            execute(
                """
                UPDATE comparator_ai_reports
                SET summary = ?, report = ?, model = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (summary, report, model, existing["id"]),
            )
            return
        execute(
            """
            INSERT INTO comparator_ai_reports (
                project_id,
                scenario_id,
                summary,
                report,
                model,
                created_at,
                updated_at
            )
            VALUES (?, NULL, ?, ?, ?, datetime('now'), datetime('now'))
            """,
            (project_id, summary, report, model),
        )
        return
    execute(
        """
        INSERT INTO comparator_ai_reports (
            project_id,
            scenario_id,
            summary,
            report,
            model,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(project_id, scenario_id)
        DO UPDATE SET
            summary = excluded.summary,
            report = excluded.report,
            model = excluded.model,
            updated_at = datetime('now')
        """,
        (project_id, scenario_id, summary, report, model),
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
    enabled = list(criteria)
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
    enabled = list(criteria)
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
    enabled = list(criteria)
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
    scenario: Optional[dict] = None,
) -> str:
    if not results:
        return "Недостаточно данных для формирования отчёта."
    leader = results[0]
    runner = results[1] if len(results) > 1 else None
    interpretation = interpret_quality(leader["quality"])
    enabled = list(criteria)
    weight_map = {c["id"]: float(c["weight"]) for c in enabled}
    leader_contrib = build_contributions(
        leader["model_id"], criteria, scores_map, weight_map
    )
    scored_contrib = [row for row in leader_contrib if row["contribution"] is not None]
    top_contributions = ", ".join(
        [
            row["criterion"]
            for row in sorted(
                scored_contrib, key=lambda r: r["contribution"], reverse=True
            )[:3]
        ]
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
            conditions.append(
                "Отрыв от второго места небольшой, поэтому выбор чувствителен к настройке весов."
            )
    if leader["missing"] > 0:
        conditions.append("Есть пропуски в оценках — при их заполнении итог может поменяться.")
    if not conditions:
        conditions.append("При текущих данных и весах смены лидера не ожидается.")
    strengths, weaknesses, missing = summarize_strengths_weaknesses(leader_contrib)
    scenario_name = "н/д"
    if scenario and scenario.get("name"):
        scenario_name = scenario["name"]
    elif project.get("scenario"):
        scenario_name = project.get("scenario") or "н/д"
    lines = [
        "Итоговый отчёт",
        f"Проект: {project['name']}",
        f"Сценарий: {scenario_name}",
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
