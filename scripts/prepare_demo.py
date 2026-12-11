"""Build and populate a persistent, isolated Docker Desktop demonstration."""

import secrets
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = [
    "docker",
    "compose",
    "--project-name",
    "travelcrm-demo",
    "--env-file",
    ".env.demo",
    "-f",
    "compose.yaml",
    "-f",
    "compose.demo.yaml",
]


def prepare_settings():
    destination = ROOT / ".env.demo"
    if not destination.exists():
        values = {
            "APP_ENV": "development",
            "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
            "POSTGRES_PORT": "15433",
            "JWT_SECRET_KEY": secrets.token_urlsafe(48),
            "COOKIE_SECURE": "false",
            "SEED_DEMO": "true",
            "DEMO_PASSWORD": secrets.token_urlsafe(18),
            "BACKEND_PORT": "18001",
            "PAYMENT_STUB_PORT": "18011",
            "WEB_PORT": "8080",
            "PUBLIC_APP_URL": "http://localhost:8080",
            "PAYMENT_STUB_KEY": secrets.token_urlsafe(48),
            "PAYMENT_TIMEOUT_SECONDS": "5",
        }
        with destination.open("x", encoding="utf-8", newline="\n") as output:
            output.write("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
    values = dict(
        line.split("=", 1)
        for line in destination.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    )
    # Kept under .env.* so credentials can never enter a normal git add.
    (ROOT / ".env.demo-login.txt").write_text(
        "TravelCRM — вход на локальный демонстрационный стенд\n\n"
        "Docker Desktop → Containers → travelcrm-demo → Start (▶).\n"
        "Подождите 30–60 секунд, откройте http://localhost:8080\n\n"
        "Менеджер: manager@example.com\n"
        "Руководитель: head@example.com\n"
        "Бухгалтер: accountant@example.com\n"
        "Общий локальный пароль: " + values["DEMO_PASSWORD"] + "\n\n"
        "Останавливайте группу кнопкой Stop (■). Данные сохраняются.\n"
        "Не запускайте одновременно старые группы project / travelcrm-issue24: порт 8080 общий.\n"
        "Сценарий показа: docs/demo-showcase.md\n",
        encoding="utf-8",
    )


def main():
    prepare_settings()
    for args in (
        ["up", "-d", "--build", "--wait", "--wait-timeout", "180"],
        ["exec", "-T", "backend", ".venv/bin/python", "-m", "app.showcase"],
        [
            "exec",
            "-T",
            "backend",
            ".venv/bin/python",
            "-m",
            "app.preflight",
            "--web-url",
            "http://web:8080",
        ],
    ):
        result = subprocess.run(COMPOSE + args, cwd=ROOT, check=False)
        if result.returncode:
            print("Подготовка не завершена. Исправьте причину и повторите эту команду.")
            return result.returncode
    print("Готово: Docker Desktop → travelcrm-demo. Приложение: http://localhost:8080")
    print("Данные для входа сохранены локально в .env.demo-login.txt; секреты не выводятся.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
