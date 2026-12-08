"""Run Compose against the release currently active on the Ubuntu VM."""

import json
import subprocess
import sys

from auto_deploy import CURRENT, compose, environment

release = json.loads(CURRENT.read_text())
raise SystemExit(subprocess.call(compose(release) + sys.argv[1:], env=environment(release)))
