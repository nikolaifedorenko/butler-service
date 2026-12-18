# Прод-развёртывание (docker-compose.prod.yml)

Референс-стек: **nginx (TLS) → приложение (uvicorn, N воркеров) → PostgreSQL 18**,
сервис PDF (Gotenberg, внутри сети, порт наружу не публикуется) и ежедневные бэкапы. Локальный запуск и база для тестов — `docker-compose.yml`
(docs/03-installation.md).

## 1. Подготовка

```bash
cp .env.example .env
# в .env обязательно:
#   POSTGRES_PASSWORD=<надёжный пароль>
#   NOTIFY_SECRET_KEY=<ключ Fernet, см. §3>
#   FACTOR_ENCRYPTION_KEY=<отдельный ключ Fernet второго фактора>
#   ADMIN_PASSWORD=<пароль admin>   # первый старт на пустой базе; демо-учёток в проде нет
#   BACKUP_AGE_RECIPIENT=age1…      # открытый ключ шифрования бэкапов, BACKUP_REMOTE — второй сервер (§4)
mkdir -p certs backups certbot-www deploy/backup-ssh &&
  docker compose -f docker-compose.prod.yml run --rm -T --no-deps --build \
    --user root --entrypoint /bin/sh backup \
    -ec 'chown backup:backup /backups && chmod u+rwx /backups'
# сертификаты Let's Encrypt:
#   certs/fullchain.pem, certs/privkey.pem
```

Команда подготовки назначает каталогу `./backups` владельца из образа. Сервис работает
от пользователя `backup`, которому нужны права чтения, записи и прохода в `/backups`.
Продолжайте развёртывание после успешной подготовки каталога.

### Единый бот Telegram

Сначала настройте HTTPS и токен бота в разделе «Чаты и Почта». Сверьте имя бота.
Убедитесь, что бот принадлежит этой установке. Регистрация перенаправит входящие
события этого бота и исключит использование `getUpdates`.

1. Подготовьте независимое случайное значение `TELEGRAM_WEBHOOK_SECRET` в хранилище
   секретов сервера. Используйте 32 случайных байта в кодировке Base64url без
   заполнения. Передайте его приложению через окружение и пересоздайте сервис
   приложения. При пустом значении обработчик возвращает 403.
2. Зарегистрируйте [setWebhook](https://core.telegram.org/bots/api#setwebhook)
   для того же бота через защищённый клиент Bot API. Укажите свой HTTPS-домен
   и точный путь `/api/notify/telegram/webhook`. В `secret_token` передайте значение
   из шага 1. В `allowed_updates` включите `message`, `channel_post` и `my_chat_member`.
   Сохраните ожидающие события. Не помещайте запрос с токеном в историю команд,
   журналы прокси или адресную строку браузера.
3. Прокси должен передавать заголовок `X-Telegram-Bot-Api-Secret-Token`.
   Отключите запись заголовков и тел запросов в диагностические журналы.
   Проверьте `getWebhookInfo`, отсутствие ошибок и появление тестовой группы.
   Старые группы сохраняются. Telegram не присылает полную историю групп при
   регистрации. Для отсутствующей группы инициируйте новое событие.
4. Повторная доставка с тем же `update_id` безопасна. После успешной записи сервер
   возвращает 204, при неверном секрете 403, при некорректном JSON или номере 400.
   Если фиксация не удалась, транзакция откатывается вместе с отметкой о приёме.

Для возврата к прежнему способу получения событий сначала отключите Webhook через
`deleteWebhook` без сброса очереди. Запускать опрос можно только после возвращения
совместимой версии приложения. В текущей версии без Webhook доступны сохранённые
группы и очная выдача, новые подтверждения через Telegram не поступают.

### Первый HTTPS-сертификат

Если сертификат уже выпущен, поместите его цепочку и закрытый ключ в каталог
`certs/` под именами `fullchain.pem` и `privkey.pem`. Для нового публичного
домена настройте DNS на этот сервер и обеспечьте входящий доступ к TCP 80.
Для первого выпуска порт 80 должен быть свободен. Установите Certbot на хост
и выполните из корня репозитория, подставив свой домен.

```bash
domain=butler.example.org
sudo certbot certonly --standalone --cert-name "$domain" -d "$domain"
sudo install -m 0644 "/etc/letsencrypt/live/$domain/fullchain.pem" certs/fullchain.pem
sudo install -m 0600 "/etc/letsencrypt/live/$domain/privkey.pem" certs/privkey.pem
```

Certbot временно сам отвечает на порту 80. После запуска Compose этот порт
занимает nginx. Настройте продление через HTTP с каталогом `certbot-www` из
корня репозитория. Для Certbot 2.3 и новее используйте
`sudo certbot reconfigure --cert-name "$domain" --webroot -w "$(pwd)/certbot-www"`.
Настройте deploy-hook, который после продления обновит обе копии в `certs/`
и перезагрузит nginx. Проверьте продление командой `sudo certbot renew --dry-run`.
Если входящий порт 80 недоступен, используйте DNS-проверку в Certbot.

## 2. Запуск и проверка

Из корня репозитория выполните:

```bash
docker compose -f docker-compose.prod.yml config -q
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps -a
curl --fail --silent --show-error https://butler.example.org/api/health
```

Замените `butler.example.org` своим доменом. Успешный результат — HTTP 200 и
`"ok":true`. Сервис `migrate` должен закончиться с кодом 0, `nginx` должен
работать, а `db`, `app`, `worker`, `gotenberg` и `backup` должны перейти в
состояние `healthy`. Проверка `backup` зависит от наличия свежей копии.
Если сайт не отвечает, проверьте `docker compose -f docker-compose.prod.yml logs migrate app nginx`.

**Обязательно после первого входа:** если база создавалась до 21.10.2026 или с `DEMO_SEED=1`,
в ней могут быть демо-учётки с общим паролем (`admin`, `smirnov` и другие). Проверьте вход под
ними и смените пароли («Сотрудники» → «Изменить») или увольте лишние учётки. На новой базе без
`DEMO_SEED` создаётся только `admin` с паролем из `ADMIN_PASSWORD`.

Приложение наружу не публикуется — только через nginx. `/metrics` (Prometheus)
заблокирован в nginx (`deny all`) и доступен лишь из внутренней сети compose —
скрейпер поднимайте там же или снимите блокировку для своих IP.

## 3. Флаги (переменные окружения app)

| Флаг | Прод-значение | Смысл |
|---|---|---|
| `FACTOR_ENCRYPTION_KEY` | отдельный ключ Fernet (обязателен) | Храните копию вне сервера и отдельно от БД. До миграции проверьте [условия подключения](../docs/03-installation.md#подключение-второго-фактора). |
| `NOTIFY_SECRET_KEY` | ключ Fernet из `.env` (обязателен) | шифрует токен Telegram-бота и пароль SMTP в БД — в базе и бэкапах только шифротекст. Сгенерировать: `python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"`. Храните копию вне сервера (рядом с закрытым ключом бэкапов): потерян — токен и пароль вводятся заново в «Настройки → Чаты и Почта». Смена: `новый,старый` — при старте всё перешифруется новым, затем старый убрать |
| `POSTGRES_HOST` / `_USER` / `_PASSWORD` / `_DB` / `_PORT` | `db` / из `.env` | адрес БД собирает приложение и экранирует пароль — в нём допустимы любые символы. Старше — явный `DATABASE_URL` |
| `COOKIE_SECURE` | `1` | cookie только по TLS |
| `ALLOW_IMPERSONATION` | `1` | демо-вход «как сотрудник» включён по умолчанию (решение владельца 15.10.2026); `0` — выключить |
| `TRUST_PROXY_HEADERS` | `1` | IP для rate-limit берётся из X-Forwarded-For (доверяем своему nginx) |
| `LOG_JSON` | `1` | структурированный access-лог (uvicorn стартует с `--no-access-log`) |
| `METRICS_ENABLED` | `1` | `/metrics` для внутреннего скрейпера |
| `MIGRATE_ON_START` | `0` | воркеры схему не мигрируют, а сверяют ревизию: миграции, справочники и первого администратора готовит сервис `migrate` (`python -m app.bootstrap.migrate`) до старта `app` |
| `UVICORN_WORKERS` | `2` | воркеры приложения; корректность при N>1 обеспечена (схему готовит сервис `migrate` до старта воркеров, ручной запуск страхует замок `app/core/startup_lock.py`; фоновые задачи выполняет отдельный сервис `worker` (очередь на PostgreSQL); отправка замечаний службам во время запроса — под `try_lock("night-dispatch")`; замок отметок — `SELECT … FOR UPDATE`, CSRF stateless). лимит входа — общий, в таблице `login_attempts` (ADR-0005) |
| `NIGHT_SYNC_SECONDS` | `60` | период задачи «ночные отчёты» (досоздание смен, автозакрытие в 08:00; минимум 5). Автозакрытие и появление отчёта в 20:00 запаздывают не больше чем на период. Выполняет сервис `worker`: без него отчёты досоздаются только при старте `app` |
| `JOBS_POLL_SECONDS` | `5` | как часто воркер очереди опрашивает очередь, когда задач нет |
| `JOBS_LEASE_SECONDS` | `900` | на сколько секунд задача закрепляется за воркером; не закончил в срок — вернётся в очередь (процесс, видимо, прерван) |
| `API_DOCS` | `0` | Swagger `/api/docs` и схема `/api/openapi.json` выключены: полная карта API без входа облегчает разведку. Для отладки — `1` |
| `CSP_REPORT_ONLY` | `0` | при раскатке можно временно `1` — браузер предупреждает, но не блокирует |

### Web Push о задачах

Push-уведомления включаются отдельно на каждом устройстве сотрудника. Оставьте обе
переменные пустыми, если уведомления не нужны. Задачи и история назначений доступны
при любом состоянии Web Push.

Один раз сгенерируйте закрытый ключ P-256 в окружении проекта и запишите полученную
строку в `.env`. Храните ключ как секрет вместе с резервной копией конфигурации.

```bash
uv run python - <<'PYTHON'
from base64 import urlsafe_b64encode
from cryptography.hazmat.primitives.asymmetric import ec

key = ec.generate_private_key(ec.SECP256R1())
raw = key.private_numbers().private_value.to_bytes(32, "big")
print("TASK_PUSH_VAPID_PRIVATE_KEY=" + urlsafe_b64encode(raw).decode().rstrip("="))
PYTHON
```

Добавьте `TASK_PUSH_VAPID_SUBJECT=mailto:ops@example.org` с рабочим адресом для связи
с администратором. Compose передаёт эти значения приложению и воркеру. Пересоздайте
оба сервиса после изменения `.env`. Приложение выводит открытый ключ из закрытого.
После ротации ключа сотрудникам нужно снова включить push на своих устройствах.

Браузер должен открывать приложение по HTTPS. Воркеру нужен прямой исходящий HTTPS
на TCP 443 к службам Web Push Google, Mozilla, Apple и Microsoft. Отправка работает
через существующую очередь PostgreSQL. В сообщение входит только номер задачи.
После отзыва или истечения сессии сервер прекращает отправку на это устройство.

## 4. Бэкапы и восстановление

Автоматическая копия охватывает PostgreSQL. Для полного восстановления нужны также
снимки томов с вложениями и бланками, сделанные в тот же момент.

Сервис `backup` раз в сутки (`BACKUP_INTERVAL`, по умолчанию 86400 с) делает
`pg_dumpall | gzip`, **шифрует** копию ключом age и кладёт в `./backups/` (последние
`BACKUP_KEEP` = 14). При заданном `BACKUP_REMOTE` сервис также копирует бэкапы на
**второй сервер** (`deploy/backup.sh`). На боевом сервере лежит только открытый ключ age.
Для восстановления нужен закрытый ключ.
Без `BACKUP_AGE_RECIPIENT` сервис не стартует — незашифрованных копий нет.

Для локальных копий оставьте `BACKUP_REMOTE` пустым. SSH-ключ и `known_hosts` в этом
режиме не нужны.

**Подготовка (один раз):**

1. Ключ шифрования — на своём компьютере, не на сервере (`brew install age` / `apt install age`):
   ```bash
   age-keygen -o butler-backup-key.txt     # закрытый ключ: в сейф / менеджер паролей, копию — офлайн
   age-keygen -y butler-backup-key.txt     # открытый ключ age1… → в .env: BACKUP_AGE_RECIPIENT=age1…
   ```
   **Без закрытого ключа копию не восстановить никак.** Потеряли ключ — потеряли все копии.
2. Для удалённой копии создайте на втором сервере пользователя с доступом только по
   SSH-ключу и каталог под копии. На втором сервере нужен `rsync`. На боевом сервере
   после подготовки из §1 выполните:
   ```bash
   (
     set -eu
     umask 077
     mkdir -p deploy/backup-ssh
     ssh-keygen -t ed25519 -N "" -f deploy/backup-ssh/id_ed25519
     ssh-keyscan backup-host > deploy/backup-ssh/known_hosts
     ssh-keygen -lf deploy/backup-ssh/known_hosts
     cat deploy/backup-ssh/id_ed25519.pub
     docker compose -f docker-compose.prod.yml run --rm -T --no-deps \
       --user root --entrypoint /bin/sh \
       --volume "$PWD/deploy/backup-ssh:/ssh-setup" backup -ec '
         chown backup:backup /ssh-setup /ssh-setup/id_ed25519 /ssh-setup/known_hosts
         chmod 0700 /ssh-setup
         chmod 0600 /ssh-setup/id_ed25519 /ssh-setup/known_hosts
       '
   )
   ```
   Сверьте отпечатки ключей хоста с ключами второго сервера и добавьте выведенный открытый ключ
   в `~/.ssh/authorized_keys` его пользователя. После успешной подготовки задайте в `.env`
   `BACKUP_REMOTE=user@backup-host:/srv/butler-backups/`.

   Compose монтирует `deploy/backup-ssh/` в `/run/backup-ssh` только для чтения. Пользователь
   `backup` должен иметь право прохода в каталог и чтения обоих обычных файлов `id_ed25519`
   и `known_hosts`. При старте сервис копирует файлы в свой `~/.ssh` с правами `0700` на каталог
   и `0600` на файлы. Каталог `deploy/backup-ssh/` в git не попадает. На втором сервере остаются
   те же 14 последних копий (`rsync --delete`).

**Проверка восстановления — раз в месяц**, там, где лежит закрытый ключ:

```bash
deploy/restore_check.sh timetrack-2026-10-21-030000.sql.gz.age butler-backup-key.txt
```

Скрипт поднимает временный PostgreSQL 18 без доступа к сети, восстанавливает копию
и показывает число пользователей, сотрудников, отметок и ревизию схемы. Для базы с
именем, отличным от `timetrack`, задайте `RESTORE_DB` с её исходным именем. Команда
`bash tools/restore_smoke.sh` проверяет тот же сценарий на синтетических данных.

**Проверка полного восстановления**

1. Для контрольной копии на время снимка остановите приложение и воркер, дождитесь
   завершения активных операций. Сохраните SQL-копию и снимки обоих томов
   `app_data` (вложения в `data/uploads`) и `app_templates` (бланки). Сгруппируйте
   эти три копии по одной дате и времени. Снимки томов средствами хоста должны
   сохранять владельцев и права файлов. Храните их зашифрованными.
2. Разверните копии в новом изолированном проекте Compose или на отдельном хосте
   с новыми томами. Сначала восстановите SQL, затем оба файловых тома. Используйте
   конфигурацию, соответствующую этой установке, в том числе сохранённый
   `NOTIFY_SECRET_KEY`, если требуется прочитать настройки уведомлений. На тестовой
   установке оставьте воркер остановленным и отключите внешнюю отправку.
3. Проверьте вход, откройте известную запись с фотографией и сформируйте заявление
   по загруженному бланку. Сопоставьте результаты с копией. Проверка SQL-дампа
   командой выше охватывает только базу.

Для импорта на отдельном хосте создайте новые тома проекта `butler-recovery` и
запустите PostgreSQL в контейнере без сети. Проверьте, что проект и тома с такими
именами ещё не существуют. В примере архивы томов содержат файлы относительно корня
тома, а все три архива уже лежат в текущем каталоге.

```bash
set -euo pipefail
for volume in pg_data app_data app_templates; do
  if docker volume inspect "butler-recovery_${volume}" >/dev/null 2>&1; then
    echo "Том butler-recovery_${volume} уже существует" >&2
    exit 1
  fi
done
restore_admin="restore_admin_${RANDOM}_$$"
docker run -d --rm --network none --name butler-recovery-db \
  -e POSTGRES_USER="$restore_admin" -e POSTGRES_DB=postgres \
  -e POSTGRES_PASSWORD="$(openssl rand -hex 24)" \
  -v butler-recovery_pg_data:/var/lib/postgresql postgres:18-alpine
trap 'docker stop butler-recovery-db >/dev/null 2>&1 || true' EXIT
for attempt in {1..60}; do
  if docker exec butler-recovery-db pg_isready -h 127.0.0.1 -t 1 -U "$restore_admin"; then
    break
  fi
  sleep 1
done
docker exec butler-recovery-db pg_isready -h 127.0.0.1 -U "$restore_admin"
age -d -i backup-key.txt database.sql.gz.age | gunzip | \
  docker exec -i butler-recovery-db psql -X -v ON_ERROR_STOP=1 -U "$restore_admin" -d postgres
docker stop butler-recovery-db
trap - EXIT
for volume in app_data app_templates; do
  age -d -i backup-key.txt "${volume}.tar.gz.age" | \
    docker run --rm -i --network none --user 0 -v "butler-recovery_${volume}:/restore" \
      --entrypoint tar postgres:18-alpine -xzpf - -C /restore
done
```

Подключите эти тома к проекту Compose с именем `butler-recovery`. Для подключения
приложения нужны учётные данные роли из исходной копии, а не временная роль
`restore_admin_…`. Изолируйте исходящую сеть тестовой установки от рабочих сервисов.
На общем хосте также задайте отдельные порты для nginx.

**Переключение рабочей установки после сбоя**

Сохраните текущие тома и конфигурацию для отката. Успешно проверенный комплект
восстанавливайте в новом кластере, затем переключайте приложение и воркер на него
вместе. До переключения остановите процессы, которые пишут в старую базу или тома.
После запуска проверьте здоровье приложения и воркера, вход, чтение вложений и
формирование документа. Возобновите доставку уведомлений после проверки очереди.

## 5. Обновление версии

```bash
git fetch && git checkout <тег-релиза>
docker compose -f docker-compose.prod.yml up -d --build
curl --fail --silent --show-error https://butler.example.org/api/health
```

Подставьте рабочий домен. Сверьте поле `version` с версией развёрнутого приложения.

Схему БД обновляет сервис `migrate`: он запускается первым (`python -m app.bootstrap.migrate`,
ревизии Alembic `app/bootstrap/alembic/versions`), и только после его успешного завершения
стартует `app`. Базу, созданную до 21.10.2026, он доводит прежними шагами и штампует
(ADR-0002). Если `migrate` упал, `app` не стартует — смотрите
`docker compose -f docker-compose.prod.yml logs migrate`. Перед обновлением сделайте бэкап.

**Откат схемы (downgrade) не поддерживается** — откатывайтесь восстановлением бэкапа
(§4, `deploy/restore_check.sh`). Откат начальной
ревизии удалил бы все таблицы.

## 6. Приложение в контейнере — не от root

Приложение работает от пользователя `app` (UID 10001). В обоих профилях Compose новые
тома `app_data` и `app_templates` получают владельца из образа. Если старый том принадлежит
root и в журнале появляется «Нет прав на запись в …», выполните команду из корня репозитория.
Она меняет владельца файлов в этих двух томах:

```bash
docker compose -f docker-compose.prod.yml run --rm --user root app \
  chown -R app:app /srv/timetrack/data /srv/timetrack/templates
```

Для локального `docker-compose.yml` используйте ту же команду без
`-f docker-compose.prod.yml`. Сервис тоже называется `app`.
Если вместо томов вы подключили каталоги хоста, сверьте пути монтирования.
Для каталогов `./data` и `./templates` команда будет
`sudo chown -R 10001:10001 ./data ./templates`.

## 7. Без Docker: Ubuntu 22.04/24.04, systemd + nginx + HTTPS

### 7.1. Подготовка
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip nginx certbot python3-certbot-nginx
sudo useradd -r -m -d /opt/timetrack -s /usr/sbin/nologin timetrack
sudo mkdir -p /opt/timetrack && sudo chown timetrack:timetrack /opt/timetrack
# скопируйте файлы проекта в /opt/timetrack (scp, rsync, git clone…)
```

### 7.2. Окружение и зависимости
```bash
# uv: https://docs.astral.sh/uv/getting-started/installation/ — ставит зависимости из uv.lock
sudo -u timetrack sh -c 'cd /opt/timetrack && uv sync --frozen --no-dev'
sudo -u timetrack cp /opt/timetrack/.env.example /opt/timetrack/.env
sudo -u timetrack nano /opt/timetrack/.env     # POSTGRES_PASSWORD, NOTIFY_SECRET_KEY, APP_TZ
```

### 7.3. PostgreSQL (рекомендуется для боевого режима)
```bash
sudo apt install -y postgresql
sudo -u postgres psql <<'SQL'
CREATE USER timetrack WITH PASSWORD 'STRONG_PASSWORD';
CREATE DATABASE timetrack OWNER timetrack;
SQL
# в .env (пароль экранирует приложение — любые символы):
#   POSTGRES_HOST=127.0.0.1
#   POSTGRES_USER=timetrack
#   POSTGRES_PASSWORD=STRONG_PASSWORD
#   POSTGRES_DB=timetrack
```
Схему создаёт и обновляет сам старт приложения (ревизии Alembic).

### 7.4. systemd-сервис
```ini
# /etc/systemd/system/timetrack.service
[Unit]
Description=Батлер Сервис — учёт рабочего времени
After=network.target postgresql.service

[Service]
User=timetrack
Group=timetrack
WorkingDirectory=/opt/timetrack
EnvironmentFile=/opt/timetrack/.env
ExecStart=/opt/timetrack/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now timetrack
systemctl status timetrack          # journalctl -u timetrack -f  — логи
```
Фоновые задачи (ночные отчёты, доотправка уведомлений, чистка медиа) выполняет отдельный процесс-воркер:
```ini
# /etc/systemd/system/timetrack-worker.service
[Unit]
Description=Батлер Сервис — воркер очереди задач
After=network.target postgresql.service timetrack.service

[Service]
User=timetrack
Group=timetrack
WorkingDirectory=/opt/timetrack
EnvironmentFile=/opt/timetrack/.env
ExecStart=/opt/timetrack/.venv/bin/python -m app.bootstrap.jobs_worker
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl enable --now timetrack-worker
```

### 7.5. nginx + HTTPS
```nginx
# /etc/nginx/sites-available/timetrack
server {
    listen 80;
    server_name time.example.ru;

    client_max_body_size 20m;

    location /static/ {
        alias /opt/timetrack/static/;
        expires 7d;
        add_header Cache-Control "public";
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
```bash
sudo ln -s /etc/nginx/sites-available/timetrack /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d time.example.ru        # выпустит сертификат и включит HTTPS
# после HTTPS: в .env раскомментируйте COOKIE_SECURE=1 и: sudo systemctl restart timetrack
```

### 7.6. Docker (альтернатива)
```bash
read -rs -p 'Ключ Fernet для второго фактора: ' FACTOR_ENCRYPTION_KEY
read -rs -p 'Пароль владельца (12–128 символов): ' ADMIN_PASSWORD
read -rs -p 'Другой пароль для демо-сотрудников: ' DEMO_PASSWORD
export FACTOR_ENCRYPTION_KEY ADMIN_PASSWORD DEMO_PASSWORD
docker compose up -d --build   # локальный профиль с демо-данными: порт 8000, вход admin с ADMIN_PASSWORD
# После готовности сервера при первом подключении владельца
docker compose exec app python -m app.bootstrap.owner init-recovery
docker compose exec app python -m app.bootstrap.owner activate
```
Приложение в контейнере работает не от root (пользователь `app`). Тома, созданные до
22.10.2026, нужно один раз передать этому пользователю — команда в `deploy/README.md` §6.

### 7.7. Эксплуатация
* **Бэкапы:** `pg_dump timetrack > dump.sql` по cron. Храните также `.env` (NOTIFY_SECRET_KEY: без него шифрованные секреты уведомлений не прочитать).
* **Обновление:** сделайте копию базы и файловых каталогов, обновите файлы и зависимости
  командой `uv sync --frozen --no-dev`, затем перезапустите `timetrack` и `timetrack-worker`.
  Приложение применяет ревизии Alembic при старте. При ошибке изучите `journalctl -u timetrack`.
  Порядок восстановления копии приведён в разделе 4.
* **Логи:** `journalctl -u timetrack`; аудит действий пользователей — в разделе «Настройки»
  и таблице `audit_log`.
* **Доступ с телефонов:** домен + HTTPS; интерфейс — PWA («Добавить на главный экран»).

## 8. Заметки по эксплуатации

* **Референс-прод-стек**: `docker-compose.prod.yml` — nginx (TLS, gzip, лимиты) +
  PostgreSQL 18 + приложение в несколько воркеров + ежедневные бэкапы. Пошагово —
  разделы 1–6 выше. Для знакомства и разработки — `docker-compose.yml`.
* БД — только PostgreSQL:
  `POSTGRES_HOST`/`POSTGRES_USER`/`POSTGRES_PASSWORD`/`POSTGRES_DB` в `.env` — адрес
  собирает приложение, пароль экранируется (либо готовый `DATABASE_URL`, он старше).
  Драйвер PostgreSQL входит в обязательные зависимости (`pyproject.toml`).
* Часовой пояс объекта: `APP_TZ` (по умолчанию `Europe/Moscow`) — должен совпадать
  с `Settings.tz` движка; DST намеренно не поддерживается (локальные сутки = 1440 мин,
  решение владельца R24).
* Сессии хранятся в базе (таблица `user_sessions`): ключа подписи нет, ключ шифрования уведомлений
  — `NOTIFY_SECRET_KEY`.
* Боевые флаги по умолчанию безопасны: CSP блокирующая, `/metrics` выключен.
  Демо-вход «как сотрудник» включён по умолчанию (решение владельца от
  15.10.2026) — `ALLOW_IMPERSONATION=0` выключает. За reverse-proxy включите
  `TRUST_PROXY_HEADERS=1`; при раскатке CSP можно временно перевести в
  `CSP_REPORT_ONLY=1`.
* Наблюдаемость: `LOG_JSON=1` — структурированный access-лог; сквозной
  `X-Request-ID`; `GET /api/health` проверяет БД (503 при недоступности) и
  возвращает версию; `METRICS_ENABLED=1` — Prometheus-метрики `/metrics`.
  Статус `499` в журнале запросов и счётчике `tt_http_requests_total` означает,
  что приложение получило сигнал отключения клиента и завершило обработку
  до отправки заголовков. Например, браузер может отменить загрузку скриптов
  при переходе на другую страницу. Ответ с кодом `499` в сеть не отправляется.
  Если заголовки уже отправлены, в журнале сохраняется исходный статус ответа.
  Исключения обработчика по-прежнему попадают в журнал ошибок сервера.
* Атомарность закрытий обеспечивает `UnitOfWork` (commit/rollback); конкурентное
  повторное закрытие исключает уникальный ключ `(employee_id, period_start)`;
  отметки при нескольких воркерах защищены строковым замком БД (`FOR UPDATE`).
* Бэкапы: в прод-профиле — автоматические (`./backups`, pg_dumpall ежесуточно,
  восстановление — см. `deploy/README.md`).
  В базе — персональные данные: храните копии зашифрованными.
* Зарплатный модуль намеренно не ведётся; информационный план строки Табеля —
  зарплатный атрибут, денежный расчёт добавляется отдельным слоем поверх данных УТ.
