#!/usr/bin/env python3
"""Current-only, fail-stop receiver/board handoff and TCXO qualification.

Uses the Hub maintenance lease and the standard 40+40 MTS / five-mode queue.
This does not qualify independent science observations or update the Hub UI.
"""
from __future__ import annotations
import argparse
import ast
import hashlib
import inspect
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
X = ROOT.parent / "X-engine"
sys.path.insert(0, str(ROOT))
from python.t510_task_status import atomic_json, register, process_identity
from scripts.t510_correction_real_ip_check import fingerprint, read_status
from scripts.t510_science_hardware_queue import HubClient, Queue as ScienceQueue

SPARK = "astrolab@192.168.100.162"
BOARD = "xilinx@192.168.100.117"
STEPS = [
    ("preflight", "已通过的固件／数值证据与运行状态预检"),
    ("package_board", "构建current Board Agent并核对Python依赖"),
    ("package_receiver", "构建支持v6的标准资格接收机"),
    ("package_x", "SPARK构建受管X-engine与GPU门禁"),
    ("storage", "板端缓存去重与已校验的APT缓存转存"),
    ("maintenance", "Hub停止旧测试并取得维护控制权"),
    ("install_receiver", "先安装v6资格接收机，禁止双接收器"),
    ("tcxo", "新固件TCXO：40轮发现→40轮固定MTS→五种模式各60秒"),
    ("retire_receiver", "停止并禁用临时资格接收机"),
    ("install_x", "安装current受管X-engine及独立监控服务"),
    ("release_maintenance", "Hub核对core3a／停流／静音并结束维护"),
    ("seal", "封存硬件资格及实际控制接口回读"),
]
DEPLOYMENT_ONLY = {
    str(ROOT / "scripts/t510_hub_idle_handoff_repair.py"),
    # Release catalog contains artifact identity and hardware qualification, not numerical code.
    str(ROOT / "config/t510/config.example.json"),
    str(ROOT / "scripts/t510_publish_board.sh"),
    str(ROOT / "scripts/t510_current_hardware_handoff.py"),
    str(ROOT / "tests/test_t510_current_hardware_handoff.py"),
    str(ROOT / "scripts/t510_release_qualification.py"),
    str(ROOT / "tests/test_t510_release_qualification.py"),
    str(ROOT / "scripts/t510_runtime_identity.py"),
    str(ROOT / "tests/test_t510_runtime_identity.py"),
    str(ROOT / "tests/test_t510_control.py"),
    str(ROOT / "scripts/t510_board_host_gate.py"),
    str(X / "scripts/build_current.sh"), str(X / "scripts/install_current.sh"),
}
RUNTIME_IDENTITY_ONLY = {str(ROOT / "python" / name) for name in (
    "t510_core_contract.py", "t510_control.py", "t510_scaling.py", "t510_gain.py",
    "t510_correction.py", "t510_fengine.py")}



HUB_CONTROL = ROOT.parent / "Center-HUB/crates/center-hub/src/science.rs"


def validate_idle_stop_delta(previous_sha, source):
    """Bind the reviewed stop-only repair to the qualified numerical source.

    Remove only its new helper/test and restore the former stop body; every
    remaining byte (including models, frequencies and tracking) must match.
    """
    text = source
    begin = text.index("fn stop_requires_no_x_write(")
    end = text.index("fn maintenance_mute_channels(", begin)
    text = text[:begin] + text[end:]
    begin = text.index("    #[test]\n    fn idle_stop_preserves_newer_fence_only_with_complete_quiescent_readback()")
    end = text.index("    #[test]", begin + 12)
    text = text[:begin] + text[end:]
    begin = text.index('            // An idle X may retain a newer session')
    end = text.index('            Ok((\n                "STOPPED".into(),', begin)
    original = '''            let stopped = board(state, obs, "POST", "stop", None).await?;
            let mut request = envelope(obs, op);
            request["drain"] = json!(true);
            let drained = x(state, obs, "stop", request).await?;
'''
    text = text[:begin] + original + text[end:]
    if hashlib.sha256(text.encode()).hexdigest() != previous_sha:
        raise ValueError("Hub changes extend beyond reviewed idle-stop control repair")
    return {"status": "PASS", "qualified_sha256": previous_sha,
            "current_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "scope": "stop branch, quiescence helper and regression test only; numerical code unchanged"}


def validate_identity_review(review_path, proof, current):
    report = json.loads(Path(review_path).read_text())
    if (report.get("status") != "PASS" or report.get("algorithm_comparison") != "PASS" or
            report.get("proof_directory") != str(Path(proof).resolve()) or
            report.get("proof_sources_sha256") != digest(Path(proof) / "verification/sources.json") or
            report.get("regression_status") != "PASS"):
        raise ValueError("runtime identity delta review is incomplete")
    if digest(report["regression_log"]) != report["regression_log_sha256"]:
        raise ValueError("runtime regression evidence changed")
    if digest(report["algorithm_comparison_file"]) != report["algorithm_comparison_sha256"]:
        raise ValueError("runtime algorithm comparison changed")
    comparison = json.loads(Path(report["algorithm_comparison_file"]).read_text())
    previous = json.loads((Path(proof) / "verification/sources.json").read_text())
    expected = RUNTIME_IDENTITY_ONLY - {str(ROOT / "python/t510_core_contract.py")}
    rows = comparison.get("files", [])
    if (comparison.get("status") != "PASS" or
            {str(ROOT / "python" / row["file"]) for row in rows} != expected or
            any(row.get("equal_after_identity_only_normalization") is not True or
                previous.get(str(ROOT / "python" / row["file"])) != row["before_sha256"] or
                current.get(str(ROOT / "python" / row["file"])) != row["after_sha256"] for row in rows)):
        raise ValueError("runtime numerical operations differ from qualified baseline")
    if set(report.get("runtime_sources", {})) != RUNTIME_IDENTITY_ONLY or any(
            current.get(name) != value for name, value in report["runtime_sources"].items()):
        raise ValueError("runtime identity review does not match current source")
    return report


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def deduplicate_bitstreams(base, active):
    """Keep every cache path and byte, sharing identical immutable bitstreams."""
    base = Path(base).resolve()
    active = Path(active).resolve()
    originals = {}
    replaced = []
    for path in sorted(base.glob("*/overlay/t510_fengine.bit")):
        if path.is_symlink() or not path.resolve().is_relative_to(base) or path.resolve() == active:
            continue
        if not path.is_file():
            continue
        sha = digest(path)
        if sha not in originals:
            originals[sha] = path
            continue
        source = originals[sha]
        before, canonical = path.stat(), source.stat()
        if before.st_dev != canonical.st_dev or before.st_ino == canonical.st_ino:
            continue
        if before.st_uid != canonical.st_uid or before.st_mode != canonical.st_mode:
            continue
        if digest(source) != sha or digest(path) != sha:
            raise RuntimeError("cache changed during deduplication")
        temporary = path.with_name(path.name + ".dedup-" + str(os.getpid()))
        os.link(source, temporary, follow_symlinks=False)
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        if digest(path) != sha:
            raise RuntimeError("cache checksum changed after deduplication")
        replaced.append({"path": str(path), "shared_with": str(source), "sha256": sha, "bytes": before.st_size})
    return replaced


def validate_python_package(package):
    folder = package / "python"
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level == 1:
                    names = [node.module.split(".")[0]] if node.module else [n.name for n in node.names]
                elif node.module == "python":
                    names = [n.name for n in node.names]
                elif node.module and node.module.startswith("python."):
                    names = [node.module.split(".")[1]]
            elif isinstance(node, ast.Import):
                names = [n.name.split(".")[1] for n in node.names if n.name.startswith("python.")]
            for name in names:
                if not (folder / (name + ".py")).is_file():
                    raise ValueError(f"packaged dependency missing: {path.name} requires {name}")
    for name in ("t510_independent_control", "t510_session", "t510_time_contract"):
        if not (folder / (name + ".py")).is_file():
            raise ValueError("independent control dependency missing: " + name)


def ssh(host, command):
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, command]


def fetch(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


class Queue:
    def __init__(self, output, proof, observation, resume_from=None, identity_review=None):
        self.out, self.proof, self.obs = output, proof, observation
        self.resume_from, self.identity_review = resume_from, identity_review
        self.out.mkdir(parents=True, exist_ok=False)
        self.phase = "preflight"
        self.completed = []
        self.maintenance = False
        self.package = ROOT / "build/board/latest/package"
        self.remote_x = "/home/astrolab/.cache/xengine-current-candidate/" + output.name
        self.client = None
        self.frozen = fingerprint()
        self.state = {"status": "RUNNING", "pid": os.getpid(), "healthy": False,
                      "observation_id": self.obs, "core_version": "0x0001003a",
                      "science_qualification": "pending", "external_reference": "pending"}
        register(ROOT, output, "current固件 · 三端交接与TCXO资格", "硬件发布资格",
                 [{"id": key, "label": label, "role": "test" if key == "tcxo" else "deploy"} for key, label in STEPS],
                 "先构建候选，再经Hub维护租约接收端先行移交；标准TCXO资格与current受管X恢复。独立科学联测及新Hub页面仍待完成。",
                 pid=os.getpid(), review_file="review.json")
        atomic_json(output / "sources.json", self.frozen)

    def save(self, **fields):
        self.state.update(fields, phase=self.phase, completed=self.completed, updated_unix_s=time.time())
        atomic_json(self.out / "queue.json", self.state)
        atomic_json(self.out / "progress.json", {"state": self.state["status"], "step": self.phase,
                    "completed_steps": [{"name": name, "returncode": 0} for name in self.completed],
                    "detail": self.state.get("detail", ""), "pid": os.getpid()})

    def unchanged(self):
        # The standard qualification intentionally finalizes only MTS evidence.
        a = {k: v for k, v in self.frozen.items() if not k.endswith("config/t510/config.example.json")}
        b = {k: v for k, v in fingerprint().items() if not k.endswith("config/t510/config.example.json")}
        if a != b:
            raise RuntimeError("sources changed after handoff submission")

    def command(self, name, argv, input=None, timeout=43200, env=None):
        self.unchanged()
        with (self.out / (self.phase + ".log")).open("a") as log:
            log.write("\nCOMMAND " + name + "\n"); log.flush()
            child = subprocess.Popen([str(x) for x in argv], cwd=ROOT, text=True,
                    stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                    env=dict(os.environ, PYNQ_SUDO_PASSWORD="xilinx", **(env or {})))
            if input is not None:
                child.stdin.write(input); child.stdin.close()
            self.save(child_pid=child.pid, healthy=True, detail=name)
            deadline = time.monotonic() + timeout
            while child.poll() is None:
                if time.monotonic() > deadline:
                    raise RuntimeError("command timed out; process retained for explicit reconciliation: " + name)
                detail = name
                if self.phase == "tcxo" and (self.out / "tcxo/queue-state.json").exists():
                    detail += " · " + json.loads((self.out / "tcxo/queue-state.json").read_text()).get("phase", "")
                self.save(detail=detail)
                time.sleep(3)
            if child.returncode:
                raise RuntimeError(f"{name} returned {child.returncode}; inspect {self.phase}.log")

    def remote(self, name, host, command, **kwargs):
        value = self.command(name, ssh(host, command), **kwargs)
        if name == "apt_cache_scan":
            # Standard storage helper reads its named scan log's final JSON.
            shutil.copyfile(self.out / (self.phase + ".log"), self.out / "apt_cache_scan.log")
        return value

    def event(self, value):
        with (self.out / "events.jsonl").open("a") as stream:
            stream.write(json.dumps(dict(value, recorded_ns=str(time.time_ns()))) + "\n")

    def action(self, name, **values):
        body = dict(operation_id=str(uuid.uuid4()), **values)
        atomic_json(self.out / (name + "-intent.json"), body)
        path = "/api/v1/science/observations/" + self.obs
        try:
            value = self.client.call(path + "/actions/" + name, body)
        except Exception:
            # Read back the original operation; never resend an uncertain write.
            try:
                actual = self.client.call(path + "/operations/" + body["operation_id"])
                atomic_json(self.out / (name + "-reconciliation.json"), actual)
            except Exception as error:
                atomic_json(self.out / (name + "-reconciliation.json"), {"query_error": str(error)})
            raise
        atomic_json(self.out / (name + "-result.json"), value)
        return value

    def preflight(self):
        if json.loads((self.proof / "result.json").read_text())["status"] != "PASS" or read_status(self.proof / "verification", "qualification") != "PASS":
            raise ValueError("complete formal numerical qualification required")
        before = json.loads((self.proof / "verification/sources.json").read_text())
        changes = [n for n in set(before) | set(self.frozen) if before.get(n) != self.frozen.get(n)]
        runtime_changes = set(changes) - DEPLOYMENT_ONLY
        if str(HUB_CONTROL) in runtime_changes:
            reviewed = validate_idle_stop_delta(before[str(HUB_CONTROL)], HUB_CONTROL.read_text())
            self.command("hub_control_regression", ["cargo", "test", "--manifest-path",
                         ROOT.parent / "Center-HUB/Cargo.toml", "-p", "center-hub"])
            log = (self.out / "preflight.log").read_text()
            if "idle_stop_preserves_newer_fence_only_with_complete_quiescent_readback ... ok" not in log:
                raise ValueError("Hub idle-stop regression completion missing")
            reviewed["regression_log_sha256"] = digest(self.out / "preflight.log")
            atomic_json(self.out / "hub-control-review.json", reviewed)
            runtime_changes.remove(str(HUB_CONTROL))
        if runtime_changes:
            if not self.identity_review or runtime_changes - RUNTIME_IDENTITY_ONLY:
                raise ValueError("numerical dependency changed since qualification: " + str(runtime_changes))
            reviewed = validate_identity_review(self.identity_review, self.proof, self.frozen)
            atomic_json(self.out / "runtime-identity-review.json", reviewed)
        release = json.loads((ROOT / "config/t510/current_release.json").read_text())
        if digest(ROOT / "build/vivado/latest/overlay/t510_fengine.bit") != release["bitstream_sha256"]:
            raise ValueError("reviewed current bitstream SHA mismatch")
        cfg = json.loads((ROOT.parent / "Center-HUB/science/qualification.example.json").read_text())
        self.client = HubClient(cfg, self.event)
        obs = self.client.call("/api/v1/science/observations/" + self.obs)
        if self.resume_from is not None:
            self.reconcile_failed_handoff(obs)
            return
        if obs["state"] not in ("WARMING", "STOPPED", "FAULT"):
            raise ValueError("active scientific observation must not be interrupted")
        self.configuration_sha = hashlib.sha256(json.dumps(obs["configuration"], sort_keys=True).encode()).hexdigest()
        x = fetch("http://192.168.100.162:8080/api/status")
        if x.get("control_mode") != "managed" or x.get("recording", {}).get("state") != "idle":
            raise ValueError("X must be managed with no recording")
        atomic_json(self.out / "before.json", {"hub": obs, "x": x, "deployment_only_changes": changes})
        self.remote("spark_network_disk", SPARK, "python3 - <<'PY'\nimport json,subprocess,shutil\na=json.loads(subprocess.check_output(['ip','-j','addr','show','dev','enp1s0f0np0']))[0]\nassert a['mtu']==9000 and any(i.get('local')=='10.0.1.16' for i in a['addr_info'])\nassert shutil.disk_usage('/var/lib/xengine/measurements').free>130*1024**3\nprint('PASS existing network and disk reserve')\nPY")

    def reconcile_failed_handoff(self, obs):
        previous = json.loads((self.resume_from / "queue.json").read_text())
        result = json.loads((self.resume_from / "result.json").read_text())
        manifest = json.loads((self.resume_from / "task.json").read_text())
        if (result.get("status") != "FAIL" or previous.get("status") != "FAIL" or
                previous.get("phase") != "tcxo" or previous.get("observation_id") != self.obs or
                previous.get("completed") != [key for key, _ in STEPS[:7]] or
                result.get("cleanup_errors") != []):
            raise RuntimeError("recovery requires a terminal pre-install TCXO handoff failure")
        if process_identity(previous["pid"]) == manifest["process"]:
            raise RuntimeError("original handoff process is still alive; do not take over")
        inner = json.loads((self.resume_from / "tcxo/queue-state.json").read_text())
        if (inner.get("status") != "FAIL" or inner.get("phase") not in ("mts_discovery_40", "mts_fixed_40") or
                inner.get("hardware_owned") is not True or inner.get("core_version") != "0x0001003a" or
                "catalog_install" in inner.get("completed", [])):
            raise RuntimeError("original TCXO failure is outside the supported recovery boundary")
        if obs["state"] != "MAINTENANCE":
            raise RuntimeError("Hub maintenance lease was not retained")
        collectors = self.client.call("/api/v1/collectors")["items"]
        if not any(c["id"] == obs["collector_id"] and c.get("claimed_by") == self.obs for c in collectors):
            raise RuntimeError("Hub no longer owns the original collector")
        self.remote("recovery_receivers_inactive", SPARK, "python3 - <<'PY'\nimport subprocess,json\nfor unit in ('xengine.service','t510-time-rx.service'):\n s=dict(x.split('=',1) for x in subprocess.check_output(['systemctl','show',unit,'--property=ActiveState,MainPID'],text=True).splitlines())\n assert s=={'MainPID':'0','ActiveState':'inactive'},(unit,s)\nprint('PASS both receivers inactive')\nPY")
        old_stage = "/home/xilinx/.cache/t510/" + inner["queue_id"]
        code = ("import fcntl,json,subprocess;assert all(subprocess.check_output(['systemctl','show',u,'--property=ActiveState','--value'],text=True).strip()=='inactive' for u in ('t510-agent.service','t510-ref-watchdog.service'));"
                "lock=open('/run/t510-configure.lock','rb');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);"
                "from python.t510_control import FEngineController;c=FEngineController(" + repr(old_stage + "/overlay/t510_fengine.bit") + ",expected_core_version=0x1003a);c.connect(download=False);"
                "x=c.require_core();s=x.read_status();d=x.read_dac_channels();assert not s['streaming'] and d['enable_mask']==0;print(json.dumps({'core_version':s['core_version'],'streaming':False,'dac_enable_mask':0}))")
        self.remote("recovery_board_readback", BOARD, shlex.join(["sudo", "-S", "-p", "", "env", "XILINX_XRT=/usr", "PYTHONDONTWRITEBYTECODE=1", "PYTHONPATH=" + old_stage, "/usr/local/share/pynq-venv/bin/python3", "-c", code]), input="xilinx\n", timeout=45)
        self.maintenance = True
        self.save(resumes=str(self.resume_from), maintenance_retained=True)
        atomic_json(self.out / "before.json", {"hub": obs, "previous_failure": str(self.resume_from), "new_live_readback": True})

    def package_board(self):
        self.command("board_package", ["bash", ROOT / "scripts/t510_publish_board.sh", "--build-only"],
                     env={"T510_OVERLAY_DIR": str(ROOT / "build/vivado/latest/overlay")})
        validate_python_package(self.package)

    def package_x(self):
        if self.resume_from is not None:
            previous = json.loads((self.resume_from / "sources.json").read_text())
            old_x = {k:v for k,v in previous.items() if k.startswith(str(X) + "/")}
            new_x = {k:v for k,v in self.frozen.items() if k.startswith(str(X) + "/")}
            if old_x != new_x:
                raise RuntimeError("X source changed; cannot reuse the original package/GPU proof")
            self.remote_x = "/home/astrolab/.cache/xengine-current-candidate/" + self.resume_from.name
            code = ("import json,hashlib;from pathlib import Path;p=Path(" + repr(self.remote_x + "/build/current") + ");m=json.loads((p/'release.json').read_text());"
                    "assert m['control_mode']=='managed' and m['protocol_version']==6 and m['gpu_gate']['status']=='PASS';"
                    "assert all(hashlib.sha256((p/n).read_bytes()).hexdigest()==v for n,v in m['files'].items());print(json.dumps({'status':'PASS','reused_package':str(p),'release_sha256':hashlib.sha256((p/'release.json').read_bytes()).hexdigest()}))")
            self.remote("x_package_revalidation", SPARK, shlex.join(["python3", "-c", code]))
            return
        self.remote("x_new_cache", SPARK, "test ! -e " + shlex.quote(self.remote_x) + " && mkdir -p " + shlex.quote(self.remote_x))
        exclusions = ["--exclude=" + n for n in (".git", "target", "build", "__pycache__", ".pytest_cache")]
        self.command("x_stage", ["rsync", "-a", *exclusions, str(X) + "/", SPARK + ":" + self.remote_x + "/"])
        self.remote("x_build", SPARK, "set -eu\ncd " + shlex.quote(self.remote_x) + "\nln -s /home/astrolab/X-engine/target target\nexport CARGO_BUILD_JOBS=4 XENGINE_CONTROL_MODE=managed\nbash scripts/build_current.sh")

    def storage(self):
        code = "import os,hashlib,shutil,json\nfrom pathlib import Path\n" + inspect.getsource(digest) + "\n" + inspect.getsource(deduplicate_bitstreams)
        code += "\nstate=Path('/home/xilinx/pynq/pl_server/global_pl_state.json');active=json.loads(state.read_text()).get('bitfile_name') if state.exists() else None"
        code += "\nprint(json.dumps({'deduplicated':deduplicate_bitstreams('/home/xilinx/.cache/t510',active or '/opt/t510-agent/current/overlay/t510_fengine.bit'),'free_bytes':shutil.disk_usage('/opt').free}))"
        self.remote("identical_cache_hardlinks", BOARD, shlex.join(["sudo", "-S", "-p", "", "python3", "-c", code]), input="xilinx\n")
        # Reuse the standard, checksum-verified APT-only offload; no science data.
        ScienceQueue.board_storage(self)

    def maintenance_begin(self):
        if self.resume_from is not None:
            obs = self.client.call("/api/v1/science/observations/" + self.obs)
            if obs["state"] != "MAINTENANCE":
                raise RuntimeError("original Hub maintenance is no longer active")
            self.event({"state": "maintenance_retained", "observation": self.obs})
            return
        obs = self.client.call("/api/v1/science/observations/" + self.obs)
        actual = hashlib.sha256(json.dumps(obs["configuration"], sort_keys=True).encode()).hexdigest()
        x = fetch("http://192.168.100.162:8080/api/status")
        if actual != self.configuration_sha or obs["state"] not in ("WARMING", "STOPPED", "FAULT") or x.get("recording", {}).get("state") != "idle":
            raise RuntimeError("observation or recording changed during candidate build; preserve candidates")
        self.action("stop")
        self.maintenance = True
        value = self.action("maintenance_begin")
        if value.get("state") != "MAINTENANCE":
            raise RuntimeError("Hub maintenance not confirmed")

    def seal(self):
        board = fetch("http://192.168.100.117:8010/api/v2/status"); board = board.get("result", board)
        x = fetch("http://192.168.100.162:8080/api/status")
        if board.get("core_version") != "0x0001003a" or board.get("streaming") is not False or board.get("dac", {}).get("enable_mask") != 0:
            raise RuntimeError("new board identity/stop/mute not confirmed")
        if x.get("control_mode") != "managed" or x.get("running") or x.get("state") != "idle":
            raise RuntimeError("new managed X is not idle")
        caps = fetch("http://192.168.100.117:8010/api/v2/interferometer/capabilities")
        caps = caps.get("result", caps)
        if not caps.get("supported"):
            raise RuntimeError("installed independent control is unavailable")
        atomic_json(self.out / "review.json", {"status": "PASS", "board": board, "x": x, "independent": caps,
                    "scope": "TCXO standard hardware qualification and current v6 receiver handoff only",
                    "science_qualification": "pending", "hub_two_block_console": "pending", "external_reference": "pending"})

    def run(self):
        operations = {
            "preflight": self.preflight, "package_board": self.package_board,
            "package_receiver": lambda: self.command("receiver_package", ["bash", ROOT / "scripts/t510_publish_receiver.sh", "--build-only"]),
            "package_x": self.package_x, "storage": self.storage, "maintenance": self.maintenance_begin,
            "install_receiver": lambda: self.command("receiver_install", ["bash", ROOT / "scripts/t510_publish_receiver.sh", "--install"]),
            "tcxo": lambda: self.command("tcxo_complete", [sys.executable, ROOT / "scripts/t510_release_qualification.py", "--reference", "onboard_tcxo", "--package", self.package, "--evidence", self.out / "tcxo", "--queue-id", self.out.name + "-tcxo", *(["--reconcile-stopped-from", self.resume_from / "tcxo"] if self.resume_from is not None else [])]),
            "retire_receiver": lambda: self.remote("receiver_retire", SPARK, "sudo -n systemctl stop t510-time-rx.service\nsudo -n systemctl disable t510-time-rx.service"),
            "install_x": lambda: self.remote("x_install", SPARK, "cd " + shlex.quote(self.remote_x) + " && bash scripts/install_current.sh build/current"),
            "release_maintenance": lambda: self.action("maintenance_end", expected_core_version="0x0001003a"),
            "seal": self.seal,
        }
        try:
            for name, _ in STEPS:
                self.phase = name; self.unchanged(); self.save(detail=name)
                operations[name]()
                self.completed.append(name); self.save()
            atomic_json(self.out / "result.json", {"status": "PASS", "steps": [{"name": n, "returncode": 0} for n in self.completed],
                        "scope": "current hardware handoff; independent scientific and human acceptance pending"})
            self.save(status="PASS", healthy=False)
        except BaseException as error:
            cleanup_errors = []
            if self.maintenance:
                try:
                    self.remote("fail_stop_receivers", SPARK, "sudo -n systemctl stop t510-time-rx.service xengine.service", timeout=60)
                except Exception as cleanup:
                    cleanup_errors.append(str(cleanup))
            atomic_json(self.out / "result.json", {"status": "FAIL", "failed_step": self.phase,
                        "steps": [{"name": n, "returncode": 0} for n in self.completed],
                        "error": str(error), "traceback": traceback.format_exc(), "cleanup_errors": cleanup_errors})
            self.save(status="FAIL", healthy=False, error=str(error))
            raise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--proof", type=Path, required=True)
    p.add_argument("--observation", type=uuid.UUID, required=True)
    p.add_argument("--resume-from", type=Path, help="reconcile a terminal pre-install TCXO failure and retain its Hub maintenance lease")
    p.add_argument("--identity-review", type=Path, help="source-bound runtime identity-only repair evidence")
    args = p.parse_args()
    Queue(args.output.resolve(), args.proof.resolve(), str(args.observation),
          args.resume_from.resolve() if args.resume_from else None, args.identity_review).run()
