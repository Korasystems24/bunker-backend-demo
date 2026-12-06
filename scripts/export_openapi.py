"""Выгрузка схемы OpenAPI в contracts/openapi.json (ADR 0001, edge-agent).

Фронтенд генерирует из этого файла типы. БД не нужна: приложение
создаётся, но не запускается.

Запуск из корня репозитория: uv run python -m scripts.export_openapi
"""

import json
from pathlib import Path
from typing import Any

CONTRACT_PATH = Path(__file__).resolve().parent.parent / "contracts" / "openapi.json"


def render_openapi() -> str:
    from src.main import create_app

    schema: dict[str, Any] = create_app().openapi()
    return json.dumps(schema, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONTRACT_PATH.write_text(render_openapi(), encoding="utf-8")
    print(f"written {CONTRACT_PATH}")


if __name__ == "__main__":
    main()
