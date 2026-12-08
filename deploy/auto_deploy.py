"""Pull the latest successful main CI release into a private Ubuntu VM.

Runs via systemd as devops. No inbound GitHub runner or repository token is needed.
"""

import fcntl
import json
import os
import re
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

HOME = Path.home()
REPO = HOME / 'UniFood-public'
STATE = HOME / '.local/state/unifood'
ENV = REPO / '.env'
CURRENT = STATE / 'current.json'
RELEASES = HOME / 'unifood-releases'
API = 'https://api.github.com/repos/gvritia/UniFood-public/actions/workflows/ci.yml/runs?branch=main&event=push&status=success&per_page=1'


def run(command, **kwargs):
    return subprocess.run(command, check=True, timeout=600, **kwargs)


def compose(release):
    command = ['docker', 'compose', '-p', 'unifood-public', '--env-file', str(ENV)]
    for filename in release['files']:
        command += ['-f', str(Path(release['directory']) / filename)]
    return command


def environment(release):
    return {**os.environ, 'UNIFOOD_BACKEND_IMAGE': release['backend_image'],
            'UNIFOOD_FRONTEND_IMAGE': release['frontend_image']}


def atomic_write(path, content):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(content)
    temporary.chmod(0o600)
    temporary.replace(path)


def persist(release):
    lines = [line for line in ENV.read_text().splitlines()
             if not line.startswith(('UNIFOOD_BACKEND_IMAGE=', 'UNIFOOD_FRONTEND_IMAGE='))]
    lines += ['UNIFOOD_BACKEND_IMAGE=' + release['backend_image'],
              'UNIFOOD_FRONTEND_IMAGE=' + release['frontend_image']]
    atomic_write(ENV, '\n'.join(lines) + '\n')
    atomic_write(CURRENT, json.dumps(release, indent=2) + '\n')


def backup(previous):
    folder = STATE / 'backups' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True, exist_ok=False)
    for filename, arguments in (
        ('database.dump', ['exec', '-T', 'db', 'pg_dump', '-U', 'unifood', '-d', 'unifood', '-Fc']),
        ('menu-images.tar', ['exec', '-T', '--index', '1', 'backend', 'tar', '-C', '/app/static/images/menu', '-cf', '-', '.']),
    ):
        with (folder / filename).open('wb') as output:
            run(compose(previous) + arguments, env=environment(previous), stdout=output)
    print('Backup created:', folder, flush=True)


def verify_site():
    with urlopen('http://127.0.0.1:8080/api/health', timeout=15) as response:
        if json.load(response).get('status') != 'healthy':
            raise RuntimeError('Backend health check failed')
    with urlopen('http://127.0.0.1:8080/', timeout=15) as response:
        if response.status != 200:
            raise RuntimeError('Frontend check failed')


def activate(release, previous):
    cmd, env = compose(release), environment(release)
    try:
        # Initialize new tables once before starting two replicas.
        run(cmd + ['run', '--rm', '--no-deps', 'backend', 'python', '-c',
                   'from app.db import Base, engine; import app.models; Base.metadata.create_all(engine)'], env=env)
        run(cmd + ['up', '-d', '--no-build', '--wait', '--wait-timeout', '180'], env=env)
        verify_site()
    except Exception:
        print('Deployment failed; restoring previous images', flush=True)
        run(compose(previous) + ['up', '-d', '--no-build', '--wait', '--wait-timeout', '180'], env=environment(previous))
        verify_site()
        raise


def main():
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    RELEASES.mkdir(exist_ok=True)
    with (STATE / 'deploy.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads(CURRENT.read_text())
        request = Request(API, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'UniFood-VM-deployer'})
        with urlopen(request, timeout=30) as response:
            runs = json.load(response)['workflow_runs']
        if not runs:
            print('No successful CI release yet')
            return
        sha = runs[0]['head_sha']
        if not re.fullmatch('[0-9a-f]{40}', sha):
            raise RuntimeError('Unexpected commit SHA')
        if sha == previous['sha']:
            print('Already deployed:', sha)
            return
        run(['git', '-C', str(REPO), 'fetch', 'origin', 'main'])
        run(['git', '-C', str(REPO), 'merge-base', '--is-ancestor', sha, 'origin/main'])
        target = RELEASES / sha
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=RELEASES) as temp:
                archive_path = Path(temp) / 'release.tar'
                with archive_path.open('wb') as archive:
                    run(['git', '-C', str(REPO), 'archive', sha], stdout=archive)
                source = Path(temp) / 'source'
                source.mkdir()
                with tarfile.open(archive_path) as archive:
                    archive.extractall(source, filter='data')
                source.rename(target)
        release = {
            'sha': sha, 'directory': str(target),
            'files': ['compose.yaml', 'compose.vm.yaml', 'compose.monitoring.yaml'],
            'backend_image': f'ghcr.io/gvritia/unifood-public-backend:{sha}',
            'frontend_image': f'ghcr.io/gvritia/unifood-public-frontend:{sha}',
        }
        cmd, env = compose(release), environment(release)
        run(cmd + ['config', '-q'], env=env)
        run(cmd + ['pull', '--quiet'], env=env)
        backup(previous)
        activate(release, previous)
        release['deployed_at'] = datetime.now(timezone.utc).isoformat()
        persist(release)
        print('Successfully deployed:', sha, flush=True)


if __name__ == '__main__':
    main()
