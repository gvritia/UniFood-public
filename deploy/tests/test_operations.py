import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OperationsTests(unittest.TestCase):
    @unittest.skipIf(os.name == 'nt', 'Linux service uses flock')
    def test_failed_health_check_restores_previous_release(self):
        deploy = load('deploy_rollback_test', 'auto_deploy.py')
        previous = {'directory': '/releases/old', 'files': ['compose.yaml'],
                    'backend_image': 'backend:old', 'frontend_image': 'frontend:old'}
        latest = {**previous, 'directory': '/releases/new', 'backend_image': 'backend:new'}
        with patch.object(deploy, 'run') as run, patch.object(deploy, 'verify_site', side_effect=[RuntimeError('unhealthy'), None]):
            with self.assertRaisesRegex(RuntimeError, 'unhealthy'):
                deploy.activate(latest, previous)
        self.assertEqual(len(run.call_args_list), 3)
        rollback = run.call_args_list[-1]
        self.assertIn('/releases/old/compose.yaml', rollback.args[0])
        self.assertEqual(rollback.kwargs['env']['UNIFOOD_BACKEND_IMAGE'], 'backend:old')

    def test_alert_history_survives_new_connection(self):
        receiver = load('receiver_test', 'monitoring/receiver.py')
        with tempfile.TemporaryDirectory() as folder, patch.object(receiver, 'DATABASE', Path(folder) / 'alerts.sqlite'):
            with receiver.connect() as db:
                db.execute('INSERT INTO notifications(received,payload) VALUES (?,?)',
                           ('2026-12-08', json.dumps({'status': 'firing', 'alerts': []})))
            with receiver.connect() as db:
                status = json.loads(db.execute('SELECT payload FROM notifications').fetchone()[0])['status']
                self.assertEqual(status, 'firing')

    @unittest.skipIf(os.name == 'nt', 'Linux service uses flock')
    def test_deployment_persist_preserves_secrets_and_pins_both_images(self):
        deploy = load('deploy_test', 'auto_deploy.py')
        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / '.env'
            current = Path(folder) / 'current.json'
            env.write_text('POSTGRES_PASSWORD=unchanged\nSECRET_KEY=unchanged\nUNIFOOD_BACKEND_IMAGE=old\n')
            release = {'sha': 'a' * 40, 'backend_image': 'backend:pinned', 'frontend_image': 'frontend:pinned'}
            with patch.object(deploy, 'ENV', env), patch.object(deploy, 'CURRENT', current):
                deploy.persist(release)
            text = env.read_text()
            self.assertIn('SECRET_KEY=unchanged', text)
            self.assertIn('UNIFOOD_BACKEND_IMAGE=backend:pinned', text)
            self.assertIn('UNIFOOD_FRONTEND_IMAGE=frontend:pinned', text)
            self.assertEqual(json.loads(current.read_text())['sha'], release['sha'])
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
