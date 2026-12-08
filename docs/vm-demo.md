# Демонстрация на Ubuntu VM

Проект развёрнут в VirtualBox VM `devops-vm` (Ubuntu), каталог `/home/devops/UniFood-public`. Используется отдельная PostgreSQL и отдельные секреты в `.env` внутри VM. Данные локального Docker на Windows в эту БД не переносятся.

## Адреса из Windows

| Адрес | Назначение |
| --- | --- |
| `http://localhost:8091` | UniFood, запущенный в Ubuntu VM |
| `http://localhost:8091/api/openapi.json` | Схема API VM |
| `http://localhost:8091/api/health` | Проверка backend и PostgreSQL VM |
| `http://localhost:8080` | Отдельная копия UniFood в Docker Windows |
| `http://localhost:8090` | Существующий Nginx VM (старые учебные работы) |

VirtualBox перенаправляет `127.0.0.1:8091` Windows на порт `8080` Ubuntu. Поэтому VM использует файл `compose.vm.yaml`: frontend слушает интерфейсы VM, а backend и PostgreSQL доступны на loopback VM. Проброс VirtualBox привязан к loopback Windows, поэтому сам по себе он не предоставляет доступ из интернета.

В VirtualBox уже настроены правила NAT:

| Имя | Адрес Windows | Порт Ubuntu |
| --- | --- | --- |
| `ssh` | `127.0.0.1:2222` | `22` |
| `pr11-http` | `127.0.0.1:8090` | `80` |
| `unifood-http` | `127.0.0.1:8091` | `8080` |

## Как показать преподавателю

1. Запустите `devops-vm` в VirtualBox и дождитесь загрузки Ubuntu.
2. Откройте `http://localhost:8091` из Windows. Входы и пароль демонстрационных аккаунтов находятся в README.
3. Подключитесь из PowerShell: `ssh -i "$env:USERPROFILE\.ssh\devops_vm" -p 2222 devops@127.0.0.1`.
4. В Ubuntu выполните:

```bash
cd ~/UniFood-public
hostname
docker compose -f compose.yaml -f compose.vm.yaml ps
curl -fsS http://127.0.0.1:8080/api/health
docker compose -f compose.yaml -f compose.vm.yaml logs --tail 20 backend
```

Эти команды показывают сервер Ubuntu, три контейнера и проверку соединения приложения с PostgreSQL. В профиле можно отправить отзыв, а в статистике администратора увидеть отзывы и показатели работы.

## Управление

Выполняйте команды в `~/UniFood-public` внутри Ubuntu:

```bash
# Запустить остановленный проект
docker compose -f compose.yaml -f compose.vm.yaml up -d --no-build --wait

# Остановить контейнеры с сохранением БД и изображений
docker compose -f compose.yaml -f compose.vm.yaml stop

# Ограниченный прогон чтения меню
python3 scripts/load_smoke.py --url http://127.0.0.1:8080/api/menu/ --requests 50 --workers 5

# Резервная копия PostgreSQL
mkdir -p ~/unifood-backups
docker compose -f compose.yaml -f compose.vm.yaml exec -T db pg_dump -U unifood -d unifood -Fc > ~/unifood-backups/unifood.dump
```

Все три сервиса имеют политику `restart: unless-stopped`. Они запускаются после старта Docker в Ubuntu, если перед выключением VM их не остановили вручную. Тома сохраняют данные, а журналы Docker ограничены по размеру.

Для обновления сначала сделайте резервную копию, затем выполните `git pull --ff-only`. В `.env` измените оба SHA-тега образов на один успешный коммит GitHub Actions. Выполните `docker compose -f compose.yaml -f compose.vm.yaml pull` и `docker compose -f compose.yaml -f compose.vm.yaml up -d --no-build --wait`. Предыдущие SHA-теги позволяют вернуть старую сборку. Пока обновление VM запускается вручную; workflow выполняет тесты и доставляет образы в GHCR.

VM — временный локальный сервер: сайт работает, пока запущены ноутбук и Ubuntu. Домен и аренда сервера для этой демонстрации не используются.
