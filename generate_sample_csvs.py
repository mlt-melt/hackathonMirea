"""Generate 3 example CSV files for *this* Streamlit app.

The app imports scores from CSV with columns:
  model, criterion, score

Run:
  python generate_sample_csvs.py

It will create ./test_data_csv and write 3 different datasets there.
"""

from __future__ import annotations

import csv
import os
from typing import Dict, Iterable, List


CRITERIA: List[str] = [
    "Точность ответа",
    "Логичность и структура",
    "Глубина и полнота ответа",
    "Адекватность формата",
    "Обработка сложных запросов",
    "Восприятие неоднозначности",
    "Устойчивость к когнитивной нагрузке",
    "Эффективность исправления ошибок",
    "Чувствительность к контексту",
    "Адаптивность к стилю общения",
    "Контекстная согласованность",
]


def _write_scores_csv(path: str, rows: Iterable[Dict[str, object]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["model", "criterion", "score"])
        w.writeheader()
        for row in rows:
            w.writerow(row)


def _dataset_rows(model_scores: Dict[str, Dict[str, int]]) -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []
    for model, scores in model_scores.items():
        for criterion, score in scores.items():
            out.append({"model": model, "criterion": criterion, "score": score})
    return out


def main() -> None:
    out_dir = os.path.join(os.getcwd(), "test_data_csv")
    os.makedirs(out_dir, exist_ok=True)

    # 1) Полный пример: 2 модели × все критерии
    two_models_full = {
        "Модель A": {c: s for c, s in zip(CRITERIA, [5, 4, 4, 5, 4, 4, 4, 5, 4, 4, 4])},
        "Модель B": {c: s for c, s in zip(CRITERIA, [4, 4, 5, 4, 3, 4, 3, 4, 5, 4, 4])},
    }
    _write_scores_csv(
        os.path.join(out_dir, "case2_scores_2models_full.csv"),
        _dataset_rows(two_models_full),
    )

    # 2) Частичный пример: 3 модели, у одной модели есть пропуски по критериям
    three_models_partial = {
        "Модель A": {c: 4 for c in CRITERIA},
        "Модель B": {c: s for c, s in zip(CRITERIA, [3, 4, 4, 3, 4, 3, 3, 4, 4, 3, 4])},
        "Модель C": {c: s for c, s in zip(CRITERIA[:7], [5, 5, 4, 4, 4, 5, 4])},
    }
    _write_scores_csv(
        os.path.join(out_dir, "case2_scores_3models_partial.csv"),
        _dataset_rows(three_models_partial),
    )

    # 3) Минимальный пример: 1 модель и подмножество критериев
    one_model_minimal = {
        "Модель A": {c: s for c, s in zip(CRITERIA[:5], [5, 4, 5, 4, 4])}
    }
    _write_scores_csv(
        os.path.join(out_dir, "case2_scores_1model_minimal.csv"),
        _dataset_rows(one_model_minimal),
    )

    print(f"CSV-файлы созданы в папке: {out_dir}")


if __name__ == "__main__":
    main()
