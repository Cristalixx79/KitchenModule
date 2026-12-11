#!/usr/bin/env python3.12
"""Комплект соответствия модуля кухни контрактам контура (подготовка пакета 4.7).

Модуль кухни разрабатывается отдельно и пакетов `metrica-*` не подключает.
Чтобы его события не расходились с приёмом DBI — как расходились до сих
пор пути, подпись и состав полей, — контракт выдаётся ему в виде, не
требующем нашего кода, и проверяется средством, не требующим стенда.

Две команды:

`export КАТАЛОГ` — выпускает комплект: схемы JSON семи видов событий
модуля, файла метаданных видеофрагмента и команды обработки камеры;
перечень обращений DBI, доступных модулю; образцы допустимых сообщений.
Комплект порождается из `metrica_contracts` и перечня обращений DBI, а не
пишется руками: разойтись с приёмом он не может.

`check ФАЙЛ.jsonl` — проверяет сообщения модуля. Строка файла —
`{"kind": "sanitary_event", "payload": {…}}`: то, что модуль отправил бы
на `POST /ingest/{kind}`. Проверка та же, что выполняет приём DBI в части
состава полей: модель вида события и ключ идемпотентности. Разработчик
модуля записывает в файл выход своего шлюза и получает перечень
расхождений по полям, не поднимая контур.

Код завершения `check`: 0 — все сообщения приняты бы, 1 — есть отклонённые,
2 — файл не прочитан.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
for _source in (
    ROOT / "packages" / "metrica-contracts" / "src",
    ROOT / "packages" / "metrica-common" / "src",
    ROOT / "services" / "dbi" / "src",
):
    if str(_source) not in sys.path:
        sys.path.insert(0, str(_source))

from dbi.db.models.extensions import (  # noqa: E402
    KITCHEN_ZONE_KINDS,
    ZONE_KINDS,
    ZONE_STATUS_ROLES,
)
from metrica_contracts.external.kitchen import (  # noqa: E402
    CANONICAL_CLASSES,
    CLIP_META_SUFFIX,
    CLIP_PATH_TEMPLATE,
    ClipDetectionMeta,
)
from metrica_contracts.ingest import (  # noqa: E402
    EVENT_SOURCES,
    IDEMPOTENCY_KEYS,
    MODELS,
    EventKind,
)
from metrica_contracts.perception import (  # noqa: E402
    CAMERA_PROCESSING_PATH,
    CAMERA_SERVICE_KIND,
    MARKUP_CHANGED_KIND,
    ProcessingCommand,
    ProcessingRefusal,
)

__all__ = ["KITCHEN_KINDS", "check_lines", "examples", "export", "main"]

SOURCE = "kitchen-module"
#: Виды событий, которые порождает модуль кухни (`DB-I-05`).
KITCHEN_KINDS: tuple[EventKind, ...] = tuple(
    kind for kind, sources in EVENT_SOURCES.items() if SOURCE in sources
)

_MOMENT = "2026-11-14T10:15:30+03:00"


def examples() -> dict[str, dict[str, Any]]:
    """Образцы допустимых сообщений: по одному на вид события."""
    base = {"restaurant_id": 1, "occurred_at": _MOMENT}
    place = {"camera_id": "cam-kitchen-1", "zone_id": "zone-prep-01"}
    return {
        "action": {
            **base,
            **place,
            "action_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c01",
            "employee_id": 42,
            "action_type": "cutting",
            "object_class": "raw_meat",
            "carrying_type": "none",
            "started_at": "2026-11-14T10:15:10+03:00",
            "ended_at": _MOMENT,
            "end_reason": "left_zone",
            "confidence": 0.91,
            "model_versions": {"detector": "km-det-1.4.0", "tracker": "bytetrack-1"},
        },
        "hygiene_check": {
            **base,
            **place,
            "check_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c02",
            "action_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c01",
            "employee_id": 42,
            "hands": {"state": "gloved", "confidence": 0.88},
            "surface": {"state": "clean", "confidence": 0.8},
            "decision_status": "passed",
            "decision_confidence": 0.86,
            "latency_total_ms": 180,
        },
        "sanitary_event": {
            **base,
            **place,
            "event_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c03",
            "employee_id": None,
            "event_type": "no_cap",
            "severity": "violation",
            "severity_internal": "high",
            "escalation_category": None,
            "details": {"rule_id": "uniform.cap", "decision_mode": "SANITARY_VIOLATION_CONFIRMED"},
        },
        "process_event": {
            **base,
            **place,
            "event_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c04",
            "event_type": "food_handoff",
            "action_id": None,
            "employee_id": 42,
            "details": {},
        },
        "data_quality_event": {
            **base,
            **place,
            "event_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c05",
            "reason": "observation_lost",
        },
        "environment_state": {
            **base,
            **place,
            "state_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c06",
            "status": "clean",
            "surface_dirty_score": 0.05,
            "contact_zone_dirty_score": 0.02,
            "trash_score": 0.0,
            "contamination_score": 0.03,
            "open_container_detected": False,
        },
        "audit_clip": {
            **base,
            "clip_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c07",
            "storage_ref": "s3://audit-clips/1/2026-11-14/7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c07",
            "camera_id": "cam-kitchen-1",
            "duration_seconds": 20,
            "retention_until": "2026-12-14T10:15:30+03:00",
            # Фрагмент санитарного события несёт его опознаватель (5.26.5):
            # по нему DBI связывает нарушение с видео (пакет 2.11).
            "sanitary_event_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c03",
        },
    }


def clip_meta_example() -> dict[str, Any]:
    """Образец файла метаданных детекций при видеофрагменте."""
    return {
        "clip_id": "7f1c1e0e-6f0b-4b62-9d0a-0f5a3b1f6c07",
        "model_versions": {"detector": "km-det-1.4.0", "face_detector": "scrfd-10g"},
        "frames": [
            {
                "frame_index": 0,
                "boxes": [
                    # Опознанный работник назван при рамке человека (В-125):
                    # без этого поля кадр с человеком в обучающую партию не идёт.
                    {
                        "cls": "person",
                        "x1": 0.21,
                        "y1": 0.1,
                        "x2": 0.48,
                        "y2": 0.95,
                        "track_id": 3,
                        "score": 0.93,
                        "employee_id": 42,
                    },
                    {"cls": "face", "x1": 0.3, "y1": 0.12, "x2": 0.37, "y2": 0.24, "track_id": 3},
                    {"cls": "knife", "x1": 0.5, "y1": 0.6, "x2": 0.58, "y2": 0.66, "score": 0.7},
                ],
            }
        ],
    }


def check_message(kind: str, payload: Any) -> list[str]:
    """Расхождения сообщения с приёмом DBI. Пустой перечень — принято бы."""
    try:
        event_kind = EventKind(kind)
    except ValueError:
        known = ", ".join(str(item) for item in KITCHEN_KINDS)
        return [f"вид события {kind!r} приёму неизвестен; виды модуля кухни: {known}"]
    if event_kind not in KITCHEN_KINDS:
        return [f"вид события {kind!r} модулю кухни не принадлежит (`DB-I-05`)"]
    if not isinstance(payload, dict):
        return ["тело сообщения — не объект JSON"]
    try:
        event = MODELS[event_kind].model_validate(payload)
    except ValidationError as exc:
        return [
            f"{'.'.join(str(part) for part in error['loc']) or 'тело'}: {error['msg']}"
            for error in exc.errors()
        ]
    key = IDEMPOTENCY_KEYS[event_kind]
    if not str(getattr(event, key, "") or "").strip():
        return [f"{key}: ключ идемпотентности пуст"]
    return []


def check_lines(lines: list[str]) -> list[tuple[int, str, list[str]]]:
    """Проверяет строки файла. Возвращает номер строки, вид и расхождения."""
    found: list[tuple[int, str, list[str]]] = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            found.append((number, "?", ["строка — не JSON"]))
            continue
        if not isinstance(record, dict) or "kind" not in record:
            found.append((number, "?", ['нет поля "kind": строка — {"kind": …, "payload": {…}}']))
            continue
        kind = str(record["kind"])
        found.append((number, kind, check_message(kind, record.get("payload"))))
    return found


def _operations() -> list[dict[str, Any]]:
    """Обращения DBI, доступные модулю кухни (`DB-I-12`)."""
    from dbi.internal.registry import OPERATIONS, Caller  # noqa: PLC0415

    return [
        {
            "operation": name,
            "path": f"/internal/{name}",
            "title": operation.title,
            "mutating": operation.mutating,
        }
        for name, operation in OPERATIONS.items()
        if Caller.KITCHEN_MODULE in operation.callers
    ]


def export(target: Path) -> list[Path]:
    """Выпускает комплект в каталог. Возвращает записанные файлы."""
    written: list[Path] = []

    def put(relative: str, content: Any) -> None:
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (
            content
            if isinstance(content, str)
            else json.dumps(content, ensure_ascii=False, indent=2)
        )
        path.write_text(text + ("" if text.endswith("\n") else "\n"), encoding="utf-8")
        written.append(path)

    for kind in KITCHEN_KINDS:
        schema = MODELS[kind].model_json_schema()
        schema["x-ingest-path"] = f"/ingest/{kind}"
        schema["x-idempotency-key"] = IDEMPOTENCY_KEYS[kind]
        put(f"schemas/ingest/{kind}.schema.json", schema)
    put("schemas/clip_meta.schema.json", ClipDetectionMeta.model_json_schema())
    put(
        "schemas/camera_processing.json",
        {
            "path": CAMERA_PROCESSING_PATH,
            "method": "POST",
            "request": {
                "camera_id": "строка",
                "command": [str(item) for item in ProcessingCommand],
                "max_duration_sec": "целое, только для pause",
                "job_id": "строка, только для pause",
            },
            "response": {
                "accepted": "логическое",
                "reason": [str(item) for item in ProcessingRefusal],
                "paused_until": "отметка времени, при accepted для pause",
            },
        },
    )
    put(
        "contract.json",
        {
            "ingest": {
                "single": "POST /ingest/{kind}",
                "batch": 'POST /ingest с телом {"events": [{"kind": …, "payload": {…}}]}',
                "authorization": "Authorization: Bearer <служебный токен модуля кухни>",
                "kinds": {str(kind): IDEMPOTENCY_KEYS[kind] for kind in KITCHEN_KINDS},
                "answer": {
                    "verdict": ["accepted", "duplicate", "rejected"],
                    "reason": "при отказе",
                },
            },
            "internal_operations": _operations(),
            "internal_events": {
                "stream": "internal (Redis Streams)",
                "kinds": [
                    MARKUP_CHANGED_KIND,
                    CAMERA_SERVICE_KIND,
                    "action_card.changed",
                    "employee.reference.changed",
                    "employee.data.erasure",
                ],
            },
            "clips": {
                "path": CLIP_PATH_TEMPLATE,
                "meta_suffix": CLIP_META_SUFFIX,
                "canonical_classes": list(CANONICAL_CLASSES),
            },
            "camera_processing": CAMERA_PROCESSING_PATH,
            # Пакет разметки (`zones.markup_package`): виды зон модуля и оси
            # зоны, которые наладчик задаёт в портале (В-141).
            "zones": {
                "zone_kinds": [code for code, _, _ in KITCHEN_ZONE_KINDS],
                "legacy_zone_kinds": [code for code, _, production in ZONE_KINDS if production],
                "status_roles": list(ZONE_STATUS_ROLES),
                "zone": {
                    "zone_id": "строка",
                    "camera_id": "строка",
                    "zone_kind": "вид из zone_kinds",
                    "polygon": "[[x, y], …] в точках кадра",
                    "status_role": "роль либо null",
                    "priority": "целое; у вложенных зон побеждает большее",
                },
            },
        },
    )
    samples = examples()
    for kind in KITCHEN_KINDS:
        put(f"examples/{kind}.json", samples[str(kind)])
    put("examples/clip_meta.json", clip_meta_example())
    put(
        "examples/messages.jsonl",
        "\n".join(
            json.dumps({"kind": str(kind), "payload": samples[str(kind)]}, ensure_ascii=False)
            for kind in KITCHEN_KINDS
        ),
    )
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("export", help="выпустить комплект").add_argument("target", type=Path)
    commands.add_parser("check", help="проверить сообщения модуля").add_argument("file", type=Path)
    args = parser.parse_args(argv)

    if args.command == "export":
        for path in export(args.target):
            sys.stdout.write(f"{path.relative_to(args.target)}\n")
        return 0
    try:
        lines = args.file.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        sys.stderr.write(f"файл не прочитан: {exc}" + "\n")
        return 2
    results = check_lines(lines)
    rejected = 0
    for number, kind, problems in results:
        if not problems:
            continue
        rejected += 1
        sys.stdout.write(f"строка {number}, {kind}:\n")
        for problem in problems:
            sys.stdout.write(f"  {problem}\n")
    total = len(results)
    sys.stdout.write(f"сообщений: {total}, приняты бы: {total - rejected}, отклонены: {rejected}\n")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
