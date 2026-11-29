#!/usr/bin/env bash
# Проверяет восстановление зашифрованной копии в одноразовых PostgreSQL. Требуются Docker и age.
set -euo pipefail
umask 077
fixture=$(mktemp -d)
source="butler-restore-source-$PPID-$$"
trap 'docker stop "$source" >/dev/null 2>&1 || true; rm -rf "$fixture"' EXIT

docker run -d --rm --network none --name "$source" \
  -e POSTGRES_PASSWORD=restore-test -e POSTGRES_DB=timetrack postgres:18-alpine >/dev/null
for ((n=0; n<60; n++)); do
  if docker exec "$source" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$source" pg_isready -h 127.0.0.1 -U postgres >/dev/null
docker exec -i "$source" psql -X -U postgres -d timetrack -v ON_ERROR_STOP=1 <<'SQL'
CREATE TABLE users (id integer PRIMARY KEY);
CREATE TABLE employees (id integer PRIMARY KEY);
CREATE TABLE punches (id integer PRIMARY KEY);
CREATE TABLE alembic_version (version_num text NOT NULL);
INSERT INTO users VALUES (1);
INSERT INTO employees VALUES (2);
INSERT INTO punches VALUES (3);
INSERT INTO alembic_version VALUES ('restore-test');
SQL

age-keygen -o "$fixture/key" 2>/dev/null
recipient=$(age-keygen -y "$fixture/key")
docker exec "$source" pg_dumpall -U postgres --clean --if-exists \
  | gzip | age -r "$recipient" -o "$fixture/database.sql.gz.age"

deploy/restore_check.sh "$fixture/database.sql.gz.age" "$fixture/key" | tee "$fixture/result"
grep -Fx 'пользователей:  1' "$fixture/result"
grep -Fx 'сотрудников:    1' "$fixture/result"
grep -Fx 'отметок:        1' "$fixture/result"
grep -Fx 'ревизия схемы:  restore-test' "$fixture/result"

# База и счётчики корректны, но ошибка в конце потока должна всё равно остановить импорт.
{
  docker exec "$source" pg_dumpall -U postgres --clean --if-exists
  printf '%s\n' '\unexpected_restore_command'
} | gzip | age -r "$recipient" -o "$fixture/broken.sql.gz.age"
if deploy/restore_check.sh "$fixture/broken.sql.gz.age" "$fixture/key" >"$fixture/failed" 2>&1; then
  echo "Скрипт принял дамп с ошибочной командой psql" >&2
  exit 1
fi
grep -F 'invalid command' "$fixture/failed"
