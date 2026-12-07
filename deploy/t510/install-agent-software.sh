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
assert 'python/t510_science_worker.py' in m and 'bin/t510-board-agent' in m and 'config/contracts/current.json' in m
allowed=lambda name: name=='bin/t510-board-agent' or name in ('config/contracts/current.json','config/contracts/rf-workpoints-v1.json','config/contracts/source-clock-v1.json','config/contracts/pps-scheduler-snapshot-v1.json') or (name.startswith('python/') and name.endswith('.py'))
assert all(allowed(name) for name in m),'unexpected software-only manifest member'
actual={str(f.relative_to(p)) for prefix in ('bin','python','config/contracts') for f in (p/prefix).rglob('*') if f.is_file()}
assert actual==set(m),'unmanifested software payload'
assert all(not (p/name).is_symlink() for name in m),'symlink software payload'
PY
python3 - "$stage" "$current" "$evidence" <<'PY'
import json,pathlib,shutil,sys
stage,current,evidence=map(pathlib.Path,sys.argv[1:]);m=json.loads((stage/'software-manifest.json').read_text())
incoming=sum((stage/name).stat().st_size for name in m)
backup=sum(f.stat().st_size for part in ('bin','python','config') for f in (current/part).rglob('*') if f.is_file())
reserve=32*1024*1024
same_device=current.stat().st_dev==evidence.stat().st_dev
required=incoming+reserve+(backup if same_device else 0)
assert shutil.disk_usage(current).free>=required,'insufficient space for software replacement, backup and reserve'
assert same_device or shutil.disk_usage(evidence).free>=backup+reserve,'insufficient evidence backup space'
(evidence/'space.json').write_text(json.dumps({'incoming_bytes':incoming,'backup_bound_bytes':backup,'reserve_bytes':reserve,'required_current_free_bytes':required,'current_free_bytes':shutil.disk_usage(current).free})+'\n')
PY
tar -C "$current" -czf "$evidence/software-before.tar.gz" bin python config
tar -tzf "$evidence/software-before.tar.gz" >/dev/null
sha256sum "$evidence/software-before.tar.gz" > "$evidence/software-before.sha256"
agent_group="$(systemctl show t510-agent.service -p ControlGroup --value)"
watchdog_group="$(systemctl show t510-ref-watchdog.service -p ControlGroup --value)"
failed(){ status=$?;trap - ERR;systemctl stop t510-agent.service t510-ref-watchdog.service || true;echo 'Current Agent/watchdog software failed; both stopped and preserved; no fallback.' >&2;exit "$status"; }
trap failed ERR
test "$(systemctl show t510-agent.service -p KillMode --value)" = control-group
test "$(systemctl show t510-ref-watchdog.service -p KillMode --value)" = control-group
systemctl stop t510-agent.service t510-ref-watchdog.service
for unit in t510-agent.service t510-ref-watchdog.service; do
 test "$(systemctl show "$unit" -p MainPID --value)" = 0
 test "$(systemctl show "$unit" -p ActiveState --value)" = inactive
done
for group in "$agent_group" "$watchdog_group"; do
 if [[ -n "$group" ]]; then
  for root in /sys/fs/cgroup /sys/fs/cgroup/systemd; do
   if [[ -d "$root$group" ]]; then
    test -z "$(find "$root$group" -name cgroup.procs -type f -exec cat {} +)"
   fi
  done
 fi
done
install -m 0755 "$stage/bin/t510-board-agent" "$current/bin/t510-board-agent"
cp -a "$stage/python/." "$current/python/"
# No retired bytecode may shadow the new source even when payload mtimes match.
find "$current/python" -type d -name __pycache__ -prune -exec rm -rf -- {} +
install -d "$current/config/contracts"
install -m 0644 "$stage/config/contracts/current.json" "$current/config/contracts/current.json"
if [[ -f "$stage/config/contracts/rf-workpoints-v1.json" ]]; then
 install -m 0644 "$stage/config/contracts/rf-workpoints-v1.json" "$current/config/contracts/rf-workpoints-v1.json"
fi
if [[ -f "$stage/config/contracts/source-clock-v1.json" ]]; then
 install -m 0644 "$stage/config/contracts/source-clock-v1.json" "$current/config/contracts/source-clock-v1.json"
fi
if [[ -f "$stage/config/contracts/pps-scheduler-snapshot-v1.json" ]]; then
 install -m 0644 "$stage/config/contracts/pps-scheduler-snapshot-v1.json" "$current/config/contracts/pps-scheduler-snapshot-v1.json"
fi
cp "$stage/software-manifest.json" "$current/config/software-release.json"
/usr/local/share/pynq-venv/bin/python3 - "$current" <<'PY'
import ast,hashlib,json,pathlib,sys
p=pathlib.Path(sys.argv[1]);m=json.loads((p/'config/software-release.json').read_text())
for name,sha in m.items():assert hashlib.sha256((p/name).read_bytes()).hexdigest()==sha,name
for name in ('t510_hw.py','t510_science_worker.py'):ast.parse((p/'python'/name).read_text())
PY
systemctl start t510-ref-watchdog.service
systemctl is-active --quiet t510-ref-watchdog.service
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
(p/'result.json').write_text(json.dumps({'status':'PASS','scope':'Agent and watchdog software only','bitstream_sha256':sys.argv[2],'retired_control_cgroups_empty':True,'watchdog_restarted':True,'firmware_downloaded':False,'RFDC_configured':False,'automatic_fallback':False},indent=2)+'\n')
PY
trap - ERR
echo 'PASS current Agent and watchdog software ready; firmware unchanged'
