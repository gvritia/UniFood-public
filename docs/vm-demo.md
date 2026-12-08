# Демонстрация на Ubuntu VM

Проект развёрнут в VirtualBox VM `devops-vm` (Ubuntu). Исходный репозиторий находится в `/home/devops/UniFood-public`, активная проверенная версия — в `~/unifood-releases/<SHA>`. Используется отдельная PostgreSQL и отдельные секреты в `.env` внутри VM. Данные локального Docker на Windows в эту БД не переносятся.

## Адреса из Windows

| Адрес | Назначение |
| --- | --- |
| `http://localhost:8091` | UniFood, запущенный в Ubuntu VM |
| `http://localhost:8091/api/openapi.json` | Схема API VM |
| `http://localhost:8091/api/health` | Проверка backend и PostgreSQL VM |
| `http://localhost:8080` | Отдельная копия UniFood в Docker Windows |
| `http://localhost:8090` | Существующий Nginx VM (старые учебные работы) |
| `http://localhost:9094` | Панель мониторинга и история оповещений |
| `http://localhost:9090` | Prometheus с историей метрик |
| `http://localhost:9093` | Alertmanager с текущими оповещениями |

VirtualBox перенаправляет `127.0.0.1:8091` Windows на порт `8080` Ubuntu. Поэтому VM использует файл `compose.vm.yaml`: frontend слушает интерфейсы VM, backend доступен внутри сети Compose, а PostgreSQL — на loopback VM. Проброс VirtualBox привязан к loopback Windows, поэтому сам по себе он не предоставляет доступ из интернета.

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
unifood-compose ps
curl -fsS http://127.0.0.1:8080/api/health
unifood-compose logs --tail 20 backend
```

Эти команды показывают сервер Ubuntu, две реплики backend, frontend, PostgreSQL и сервисы мониторинга. В профиле можно отправить отзыв, а в статистике администратора увидеть отзывы и показатели работы.

## Управление

Выполняйте команды в `~/UniFood-public` внутри Ubuntu:

```bash
# Запустить остановленный проект
unifood-compose up -d --no-build --wait

# Остановить контейнеры с сохранением БД и изображений
unifood-compose stop

# Ограниченный прогон чтения меню
python3 scripts/load_smoke.py --url http://127.0.0.1:8080/api/menu/ --requests 50 --workers 5

# Резервная копия PostgreSQL
mkdir -p ~/unifood-backups
unifood-compose exec -T db pg_dump -U unifood -d unifood -Fc > ~/unifood-backups/unifood.dump
```

Сервисы имеют политику `restart: unless-stopped`. Они запускаются после старта Docker в Ubuntu, если перед выключением VM их не остановили вручную. Тома сохраняют данные, а журналы Docker ограничены по размеру. При длительной остановке проекта остановите также автообновление: `sudo systemctl stop unifood-deploy.timer`; для возобновления — `sudo systemctl start unifood-deploy.timer`.

Обновление выполняется автоматически службой Ubuntu после успешного CI. Она сохраняет резервную копию и проверяет работоспособность перед записью новой активной версии. Команды диагностики, устройство оповещений и проверка масштабирования описаны в [инструкции по эксплуатации](operations-vm.md).

VM — временный локальный сервер: сайт работает, пока запущены ноутбук и Ubuntu. Домен и аренда сервера для этой демонстрации не используются.
