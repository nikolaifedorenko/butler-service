#!/usr/bin/env bash
# Сервер для сценариев Playwright: свежая демо-база PostgreSQL и uvicorn на переднем плане.
# Использование: tools/e2e_server.sh [порт] [имя базы] [night]   (запускает playwright.config.mjs; нужен `docker compose up -d db`)
# night — часовой пояс подбирается так, чтобы «сейчас» было ~23:00: идёт ночная смена 20:00–08:00, и сценарии
# ночного обхода работают в любое время суток (Etc/GMT±N использует ОБРАТНЫЙ знак: Etc/GMT-5 = UTC+5).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PORT="${1:-8180}"
DB="${2:-e2e}"
MODE="${3:-}"
cd "$ROOT"
DATABASE_URL="$(python3 "$HERE/scenario_db.py" "$DB")"
export DEMO_SEED=1 DATABASE_URL
# Сценарии проверяют сохранение секретов на свежей демо-базе.
# Ключ этого запуска нужен только тестовому серверу.
if [ -z "${NOTIFY_SECRET_KEY:-}" ]; then
  NOTIFY_SECRET_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
  export NOTIFY_SECRET_KEY
fi
APP_TZ="Europe/Moscow"
if [ "$MODE" = "night" ]; then
  APP_TZ="$(python3 - <<'PY'
import datetime as dt
shift = (23 - dt.datetime.now(dt.timezone.utc).hour) % 24
if shift > 12:
    shift -= 24
print("Etc/UTC" if shift == 0 else f"Etc/GMT{-shift:+d}")
PY
)"
fi
export APP_TZ PYTHONPATH="$ROOT"
if [ "$DB" = "e2e" ]; then
  # Сценарии архива берут реальную закрытую смену. На свежей установке
  # истории нет. Только для этой тестовой базы сдвигаем начало учёта
  # на два дня назад, чтобы при старте uvicorn прошла обычная синхронизация.
  python3 - <<'PY'
import datetime as dt

from app.core.time import local_date
from app.main import SessionLocal, init_db
from app.modules.night.application.night import report_store

init_db()
with SessionLocal() as db:
    store = report_store(db)
    with store.transaction():
        store.lock_schedule()
        store.save_start_date(local_date() - dt.timedelta(days=2))
PY
fi
target=app.main:app
if [ -n "${BUTLER_COVERAGE_STATIC:-}" ]; then
  target=e2e_coverage_app:app
fi
exec python3 -m uvicorn "$target" --app-dir "$HERE" --host 127.0.0.1 --port "$PORT" --log-level warning
