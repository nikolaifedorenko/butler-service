#!/usr/bin/env bash
# Проверка восстановления бэкапа (раз в месяц, решение владельца В-12):
# расшифровать → поднять временный PostgreSQL → восстановить → показать, что данные на месте.
# Запускать там, где лежит ЗАКРЫТЫЙ ключ age (не на боевом сервере). Нужны docker и age.
#   deploy/restore_check.sh <копия .sql.gz.age> <закрытый ключ age>
set -euo pipefail

backup="${1:?укажите файл копии timetrack-….sql.gz.age}"
key="${2:?укажите файл закрытого ключа age}"
db="${RESTORE_DB:-timetrack}"
name="butler-restore-check-$$"
admin="restore_check_${RANDOM}_$$"
log="$(mktemp)"
container=""

cleanup() {
  if [[ -n "$container" ]]; then
    docker stop "$container" >/dev/null 2>&1 || true
  fi
  rm -f "$log"
}
trap cleanup EXIT

container="$(docker run -d --rm --network none --name "$name" -e POSTGRES_PASSWORD=check -e POSTGRES_USER="$admin" -e POSTGRES_DB=postgres postgres:18-alpine)"
# Образ при инициализации временно открывает Unix-сокет. Ждём финальный старт по TCP.
ready=0
deadline=$((SECONDS + 60))
while (( SECONDS < deadline )); do
  if docker exec "$name" pg_isready -h 127.0.0.1 -t 1 -U "$admin" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if (( ! ready )); then
  echo "✗ временный PostgreSQL не готов за 60 секунд" >&2
  exit 1
fi

# Временная роль отличается от обычных ролей в дампе pg_dumpall --clean.
# При любой ошибке SQL или команды psql останавливаемся до проверки счётчиков.
if ! age -d -i "$key" "$backup" | gunzip \
     | docker exec -i "$name" psql -X -q -U "$admin" -d postgres -v ON_ERROR_STOP=1 >/dev/null 2>"$log"; then
  echo "✗ копию $(basename "$backup") не удалось расшифровать, распаковать или загрузить:"
  tail -20 "$log"
  exit 1
fi

# таблицы обязаны быть, пользователи и ревизия схемы — непустыми
counts="$(docker exec "$name" psql -X -U "$admin" -d "$db" -v ON_ERROR_STOP=1 -tA -F '|' -c "
  select (select count(*) from users), (select count(*) from employees),
         (select count(*) from punches), (select version_num from alembic_version limit 1);")"
IFS='|' read -r users employees punches revision <<<"$counts"
echo "пользователей:  ${users:-?}"
echo "сотрудников:    ${employees:-?}"
echo "отметок:        ${punches:-?}"
echo "ревизия схемы:  ${revision:-?}"
if [ "${users:-0}" -eq 0 ] || [ -z "${revision:-}" ]; then
  echo "✗ в восстановленной базе нет пользователей или ревизии схемы"
  exit 1
fi
echo "✓ копия $(basename "$backup") восстанавливается"
