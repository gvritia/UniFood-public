# Развёртывание и доставка

## Локальная демонстрация

Скопируйте `.env.example` в `.env`, задайте случайные `POSTGRES_PASSWORD` и `SECRET_KEY`, затем выполните `docker compose up --build -d`. Проверка: `docker compose ps`, `http://127.0.0.1:8001/health`, `http://127.0.0.1:8080`. Данные хранятся в томах `postgres_data` и `menu_images`; обычный `docker compose down` их сохраняет.

## Публичный сервер

Для локальной демонстрации в Ubuntu VirtualBox используйте [инструкцию VM](vm-demo.md) и `compose.vm.yaml`. Публичный домен для этого варианта не требуется.

Нужны сервер с Docker Compose, домен с A/AAAA-записью на сервер и открытые порты 80/443. В корневом `.env` сервера задайте собственные секреты и:

```dotenv
UNIFOOD_DOMAIN=food.example.org
UNIFOOD_BACKEND_IMAGE=ghcr.io/gvritia/unifood-public-backend:<commit-sha>
UNIFOOD_FRONTEND_IMAGE=ghcr.io/gvritia/unifood-public-frontend:<commit-sha>
```

Замените `<commit-sha>` на один и тот же успешный коммит из workflow. Убедитесь, что пакеты GHCR доступны серверу (для закрытых пакетов потребуется `docker login ghcr.io`). Запустите:

```bash
docker compose -f compose.yaml -f compose.production.yaml pull backend frontend proxy
docker compose -f compose.yaml -f compose.production.yaml up -d --no-build
docker compose -f compose.yaml -f compose.production.yaml ps
```

Caddy получает TLS-сертификат для домена и направляет трафик во frontend, который проксирует `/api/` в backend. Порты PostgreSQL и backend в базовом Compose привязаны к `127.0.0.1`. Демонстрационные аккаунты из README имеют опубликованный пароль: на публичном сервере **не запускайте** `app.create_sample_data`.

## Резервная копия и откат

Перед обновлением сохраните БД и том изображений. Пример дампа (выполняйте в каталоге проекта на сервере):

```bash
docker compose exec -T db pg_dump -U unifood -d unifood -Fc > unifood-backup.dump
```

Храните дамп и архив тома изображений вне сервера. Для отката укажите предыдущие два SHA-тега в `.env`, повторите `pull` и `up -d --no-build`. Восстановление БД из дампа выполняйте только после остановки приложения и проверки резервной копии; пример для пустой БД: `cat unifood-backup.dump | docker compose exec -T db pg_restore -U unifood -d unifood --clean --if-exists`. После обновления проверьте `/health`, страницу меню, вход и оформление тестового заказа.

Схема новой таблицы `feedback` создаётся при старте через SQLAlchemy `create_all`. Изменение уже существующих таблиц этим способом не выполняется; перед такими изменениями потребуется отдельная миграция. Проект развёрнут для локальной демонстрации в Ubuntu VM; обновление сервера пока запускается вручную. CI публикует версионированные образы, а запуск на сервере выполняется указанными командами.
