"""contracts/openapi.json совпадает со схемой приложения (ADR 0001, edge-agent).

Если тест упал: uv run python -m scripts.export_openapi и закоммитить файл,
затем перегенерировать типы во фронтенде (npm run gen:api).
"""

from scripts.export_openapi import CONTRACT_PATH, render_openapi


def test_openapi_contract_is_up_to_date() -> None:
    assert CONTRACT_PATH.exists(), (
        "нет contracts/openapi.json — запустите scripts/export_openapi.py"
    )
    assert CONTRACT_PATH.read_text(encoding="utf-8") == render_openapi(), (
        "contracts/openapi.json устарел — запустите uv run python -m scripts.export_openapi"
    )
