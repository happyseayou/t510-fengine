"""Exercise the software-only installer against files and mocked service control.

No real systemctl, curl, PYNQ interpreter or /opt path is used by these tests.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

SCRIPT=Path(__file__).resolve().parents[1]/'deploy/t510/install-agent-software.sh'


def setup_installer(tmp_path,*,stale_child=False,capability_ok=True):
    current=tmp_path/'current';stage=tmp_path/'stage';evidence=tmp_path/'evidence';commands=tmp_path/'commands'
    for root in (current,stage):
        for directory in ('bin','python','config/contracts','overlay'):(root/directory).mkdir(parents=True)
    payload={'bin/t510-board-agent':b'new-agent','python/t510_hw.py':b'identity="new"\n','python/t510_science_worker.py':b'worker="new"\n','config/contracts/current.json':b'{"current":true}'}
    for name,data in payload.items():(stage/name).write_bytes(data);(current/name).write_bytes(b'# old\n')
    (current/'python/__pycache__').mkdir();(current/'python/__pycache__/old.pyc').write_bytes(b'retired bytecode')
    bit=b'unchanged-bitstream';(current/'overlay/t510_fengine.bit').write_bytes(bit)
    (stage/'software-manifest.json').write_text(json.dumps({name:hashlib.sha256(data).hexdigest() for name,data in payload.items()}))
    cgroup=tmp_path/'cgroup'
    for group in ('agent','watchdog'):
        path=cgroup/'test'/group;path.mkdir(parents=True);(path/'cgroup.procs').write_text('123\n' if stale_child and group=='agent' else '')
    commands.mkdir()
    systemctl=commands/'systemctl'
    systemctl.write_text('''#!'''+sys.executable+'''
import json,os,pathlib,sys
p=pathlib.Path(os.environ['MOCK_ROOT']);args=sys.argv[1:]
with (p/'service-calls.jsonl').open('a') as f:f.write(json.dumps(args)+'\\n')
if args[0]=='show':
 key=args[args.index('-p')+1];unit=args[1]
 print({'ControlGroup':'/test/agent' if unit=='t510-agent.service' else '/test/watchdog','KillMode':'control-group','MainPID':'0','ActiveState':'inactive'}[key])
''')
    systemctl.chmod(0o755)
    curl=commands/'curl'
    curl.write_text('#!'+sys.executable+'\nimport json,sys\nprint(json.dumps({"science_worker":{"enabled":'+str(capability_ok)+',"fallback":False}}) if sys.argv[-1].endswith("capabilities") else "{}")\n')
    curl.chmod(0o755)
    # Transform only installation roots/interpreter in the private test copy.
    source=SCRIPT.read_text().replace('[[ "$EUID" == 0 ]]','true').replace('current=/opt/t510-agent/current','current='+str(current))
    source=source.replace('/usr/local/share/pynq-venv/bin/python3',sys.executable)
    source=source.replace('for root in /sys/fs/cgroup /sys/fs/cgroup/systemd;',f'for root in {cgroup};')
    executable=tmp_path/'installer.sh';executable.write_text(source)
    env=dict(os.environ,PATH=str(commands)+os.pathsep+os.environ['PATH'],MOCK_ROOT=str(tmp_path))
    def run():
        result=subprocess.run(['bash',str(executable),str(stage),str(evidence),hashlib.sha256(bit).hexdigest()],env=env,capture_output=True,text=True,timeout=15)
        (tmp_path/'installer.log').write_text(result.stdout+result.stderr)
        return result
    return run,current,stage,evidence


def test_installer_backs_up_retires_both_cgroups_and_starts_watchdog_first(tmp_path):
    run,current,stage,evidence=setup_installer(tmp_path)
    result=run();assert result.returncode==0,result.stderr
    calls=[json.loads(row) for row in (tmp_path/'service-calls.jsonl').read_text().splitlines()]
    stops=[c for c in calls if c[0]=='stop'];starts=[c for c in calls if c[0]=='start']
    assert stops==[['stop','t510-agent.service','t510-ref-watchdog.service']]
    assert starts==[['start','t510-ref-watchdog.service'],['start','t510-agent.service']]
    assert calls.index(stops[0])<calls.index(starts[0])
    digest=(evidence/'software-before.sha256').read_text().split()[0]
    assert digest==hashlib.sha256((evidence/'software-before.tar.gz').read_bytes()).hexdigest()
    assert json.loads((evidence/'result.json').read_text())['retired_control_cgroups_empty']
    assert not (current/'python/__pycache__').exists()
    for name,sha in json.loads((stage/'software-manifest.json').read_text()).items():assert hashlib.sha256((current/name).read_bytes()).hexdigest()==sha


def test_installer_refuses_replacement_while_old_worker_survives(tmp_path):
    run,current,_,evidence=setup_installer(tmp_path,stale_child=True)
    result=run();assert result.returncode!=0
    assert (current/'bin/t510-board-agent').read_bytes()==b'# old\n'
    assert not (evidence/'result.json').exists()
    calls=[json.loads(row) for row in (tmp_path/'service-calls.jsonl').read_text().splitlines()]
    assert not any(c[0]=='start' for c in calls)
    assert calls[-1]==['stop','t510-agent.service','t510-ref-watchdog.service']


def test_installer_failure_preserves_new_files_and_stops_without_rollback(tmp_path):
    run,current,_,evidence=setup_installer(tmp_path,capability_ok=False)
    result=run();assert result.returncode!=0
    assert (current/'bin/t510-board-agent').read_bytes()==b'new-agent'
    assert (evidence/'software-before.tar.gz').exists() and not (evidence/'result.json').exists()
    calls=[json.loads(row) for row in (tmp_path/'service-calls.jsonl').read_text().splitlines()]
    assert calls[-1]==['stop','t510-agent.service','t510-ref-watchdog.service']


def test_installer_rejects_tampered_payload_before_service_retirement(tmp_path):
    run,current,stage,evidence=setup_installer(tmp_path)
    (stage/'python/t510_hw.py').write_bytes(b'tampered')
    assert run().returncode!=0
    assert not (tmp_path/'service-calls.jsonl').exists()
    assert (current/'bin/t510-board-agent').read_bytes()==b'# old\n'


def test_installer_publishes_pps_scheduler_contract_with_the_software_manifest(tmp_path):
    run,current,stage,evidence=setup_installer(tmp_path)
    name='config/contracts/pps-scheduler-snapshot-v1.json'
    data=(SCRIPT.parents[2]/name).read_bytes();(stage/name).write_bytes(data)
    manifest=json.loads((stage/'software-manifest.json').read_text())
    manifest[name]=hashlib.sha256(data).hexdigest()
    (stage/'software-manifest.json').write_text(json.dumps(manifest))
    result=run();assert result.returncode==0,result.stderr
    assert (current/name).read_bytes()==data
    assert json.loads((current/'config/software-release.json').read_text())[name]==manifest[name]
