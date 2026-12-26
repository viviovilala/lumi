#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ -e .env ]]; then echo ".env already exists; not overwritten"; exit 1; fi
python3 - <<'PY'
from pathlib import Path
import secrets
template=Path('.env.example').read_text()
for key in ['STUDIO_API_TOKEN','N8N_ENCRYPTION_KEY']:
    template=template.replace(key+'=\n',key+'='+secrets.token_urlsafe(36)+'\n')
Path('.env').write_text(template)
PY
chmod 600 .env
echo "Created .env. Edit HAROUTER_API_KEY locally if desired."
echo "N8N_ENCRYPTION_KEY is only needed for compose.automation.yaml."
