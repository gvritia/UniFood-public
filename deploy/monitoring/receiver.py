"""Local alert inbox with persistent SQLite history and a small status dashboard."""

import html
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

DATABASE = Path('/data/notifications.sqlite')


@contextmanager
def connect():
    db = sqlite3.connect(DATABASE, timeout=10)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS notifications (id INTEGER PRIMARY KEY, received TEXT, payload TEXT)')
            yield db
    finally:
        db.close()


def query(expression):
    try:
        with urlopen('http://prometheus:9090/api/v1/query?query=' + quote(expression), timeout=3) as response:
            result = json.load(response)['data']['result']
            return result[0]['value'][1] if result else '—'
    except Exception:
        return 'нет связи'


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, content_type='text/html; charset=utf-8'):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body.encode())

    def do_POST(self):
        if self.path != '/webhook':
            return self.send(404, 'Not found')
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 1024 * 1024:
                return self.send(413, 'Invalid size')
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict) or not isinstance(payload.get('alerts'), list):
                return self.send(400, 'Invalid alert')
            with connect() as db:
                db.execute('INSERT INTO notifications(received,payload) VALUES (?,?)',
                           (datetime.now(timezone.utc).isoformat(), json.dumps(payload, ensure_ascii=False)))
                db.execute('DELETE FROM notifications WHERE id NOT IN (SELECT id FROM notifications ORDER BY id DESC LIMIT 1000)')
            print(json.dumps({'event': 'alert_notification', 'status': payload.get('status')}, ensure_ascii=False), flush=True)
            return self.send(200, 'ok', 'text/plain')
        except (ValueError, json.JSONDecodeError):
            return self.send(400, 'Invalid JSON')

    def do_GET(self):
        if self.path not in ('/', '/history.json'):
            return self.send(404, 'Not found')
        with connect() as db:
            rows = db.execute('SELECT received,payload FROM notifications ORDER BY id DESC LIMIT 100').fetchall()
        history = [{'received': received, **json.loads(payload)} for received, payload in rows]
        if self.path == '/history.json':
            return self.send(200, json.dumps(history, ensure_ascii=False), 'application/json')
        statuses = {
            'Доступность сайта (1 = работает)': query('probe_success{job="frontend-health"}'),
            'Работающих реплик backend': query('sum(up{job="backend"})'),
            'Запросов/с за 5 минут': query('sum(rate(unifood_http_requests_total[5m]))'),
            'p95 ответа за 5 минут, с': query('histogram_quantile(0.95, sum by(le) (rate(unifood_http_duration_seconds_bucket[5m])))'),
            'Активных оповещений': query('sum(ALERTS{alertstate="firing"}) or vector(0)'),
        }
        cards = ''.join(f'<p>{html.escape(label)}: <strong>{html.escape(value)}</strong></p>' for label, value in statuses.items())
        messages = ''
        for entry in history:
            for alert in entry.get('alerts', []):
                state = alert.get('status', entry.get('status', ''))
                text = alert.get('annotations', {}).get('summary', alert.get('labels', {}).get('alertname', ''))
                messages += f'<tr><td>{html.escape(entry["received"])}</td><td>{html.escape(state)}</td><td>{html.escape(text)}</td></tr>'
        return self.send(200, '<!doctype html><html lang="ru"><meta charset="utf-8"><meta http-equiv="refresh" content="15">'
                         '<title>UniFood — состояние сервера</title><style>body{font:16px system-ui;max-width:1100px;margin:40px auto;padding:16px}'
                         'td,th{padding:12px;text-align:left;border-bottom:1px solid #ddd}strong{color:#176b42}</style>'
                         '<h1>UniFood — состояние сервера</h1><p>Обновление каждые 15 секунд. Метрики сохраняются 7 дней.</p>'
                         + cards + '<h2>История уведомлений</h2><table><tr><th>Получено (UTC)</th><th>Статус</th><th>Сообщение</th></tr>'
                         + (messages or '<tr><td colspan="3">Уведомлений пока нет</td></tr>') + '</table></html>')


if __name__ == '__main__':
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with connect():
        pass
    ThreadingHTTPServer(('0.0.0.0', 8085), Handler).serve_forever()
