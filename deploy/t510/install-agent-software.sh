#!/usr/bin/env bash
# Called only inside Hub maintenance. No FPGA download, RF setup or fallback.
set -euo pipefail
[[ "$EUID" == 0 ]]
stage="${1:?usage: install-agent-software.sh STAGE EVIDENCE EXPECTED_BIT_SHA}"
evidence="${2:?evidence required}"
expected_bit="${3:?expected bit SHA required}"
current=/opt/t510-agent/current
mkdir -p "$evidence"
test ! -e "$evidence/result.json"
test "$(sha256sum "$current/overlay/t510_fengine.bit" | cut -d ' ' -f 1)" = "$expected_bit"
python3 - "$stage" <<'PY'
import hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1]);m=json.loads((p/'software-manifest.json').read_text())
for name,sha in m.items():
 assert not name.startswith('/') and '..' not in pathlib.Path(name).parts
 assert hashlib.sha256((p/name).read_bytes()).hexdigest()==sha,name
assert 'python/t510_science_worker.py' in m and 'bin/t510-board-agent' in m
PY
tar -C "$current" -czf "$evidence/software-before.tar.gz" bin python
systemctl stop t510-agent.service
published=1
failed(){ status=$?;trap - ERR;systemctl stop t510-agent.service || true;echo 'Current Agent software failed; stopped and preserved; no fallback.' >&2;exit "$status"; }
trap failed ERR
install -m 0755 "$stage/bin/t510-board-agent" "$current/bin/t510-board-agent"
cp -a "$stage/python/." "$current/python/"
cp "$stage/software-manifest.json" "$current/config/software-release.json"
/usr/local/share/pynq-venv/bin/python3 - "$current" <<'PY'
import ast,hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1]);m=json.loads((p/'config/software-release.json').read_text())
for name,sha in m.items():assert hashlib.sha256((p/name).read_bytes()).hexdigest()==sha,name
for name in ('t510_hw.py','t510_science_worker.py'):ast.parse((p/'python'/name).read_text())
PY
systemctl start t510-agent.service
ready_deadline=$((SECONDS+180))
until curl --fail --silent --max-time 5 http://127.0.0.1:8010/health/ready > "$evidence/ready.json"; do
 if (( SECONDS >= ready_deadline )); then echo 'Agent HTTP readiness deadline (180 s) exceeded' >&2; false; fi
 sleep 1
done
curl --fail --silent --show-error --retry 12 --retry-delay 1 --retry-max-time 120 --retry-connrefused --max-time 8 http://127.0.0.1:8010/api/v2/capabilities > "$evidence/capabilities.json"
test "$(sha256sum "$current/overlay/t510_fengine.bit" | cut -d ' ' -f 1)" = "$expected_bit"
python3 - "$evidence" "$expected_bit" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]);v=json.loads((p/'capabilities.json').read_text());v=v.get('result',v);assert v['science_worker']['enabled'] and v['science_worker']['fallback'] is False
(p/'result.json').write_text(json.dumps({'status':'PASS','scope':'Agent software only','bitstream_sha256':sys.argv[2],'firmware_downloaded':False,'RFDC_configured':False,'automatic_fallback':False},indent=2)+'\n')
PY
trap - ERR
echo 'PASS current Agent software ready; firmware unchanged'
