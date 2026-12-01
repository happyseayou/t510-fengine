#!/usr/bin/env python3
"""Chromium CLI DOM/screenshot checks; fault cases use an isolated HTTP server."""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import threading
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_task_status import TaskStore, register, atomic_json
from scripts.t510_task_monitor import Handler

# This script is served only by the isolated fixture HTTP server. It clicks
# the real UI handlers; the production page and production artifacts are intact.
PROBE = b"""
let probePhase=0;
const probe=setInterval(()=>{
 try {
  const get=id=>document.getElementById(id);
  if(probePhase===0 && get('progress-label').textContent==='1 / 3 \\u4e2a\\u6b65\\u9aa4\\u5df2\\u901a\\u8fc7'){
   if(!get('status').textContent.includes('\\u8fd0\\u884c\\u4e2d'))throw Error('running badge');
   get('only-open').click();if(document.querySelectorAll('.step').length!==2)throw Error('filter');
   get('only-open').click();document.querySelector('[data-step=compile]').click();probePhase=1;
  }else if(probePhase===1 && get('log').textContent.includes('PROBE COMPILE LOG')){
   get('queue-log').click();probePhase=2;
  }else if(probePhase===2 && get('log').textContent.includes('PROBE QUEUE LOG')){
   document.body.dataset.uiCheck='PASS';clearInterval(probe);
  }
 }catch(error){document.body.dataset.uiCheck='FAIL '+error;clearInterval(probe);}
},100);
"""


def browser(binary, url, out, name, width=1440, budget=7000):
    command = [binary, '--no-sandbox', '--no-proxy-server', '--disable-gpu',
               '--disable-dev-shm-usage', '--disable-background-networking',
               '--dump-dom', f'--virtual-time-budget={budget}',
               f'--window-size={width},1050', f'--screenshot={out / (name + ".png")}', url]
    with (out / (name + '.html')).open('w') as html, (out / (name + '.log')).open('w') as log:
        child = subprocess.Popen(command, stdout=html, stderr=log, start_new_session=True)
        try:
            code = child.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGTERM)
            child.wait()
            raise RuntimeError(name + ' browser timeout')
    if code:
        raise RuntimeError(name + f' browser exit {code}')
    return (out / (name + '.html')).read_text()


def fixture(out, mode):
    root = out / 'fixtures' / mode
    task = root / 'build/test-run'
    plan = [{'id': 'compile', 'label': '编译', 'role': 'compile'},
            {'id': 'test', 'label': '模型验证', 'role': 'test'},
            {'id': 'archive', 'label': '封存', 'role': 'archive'}]
    register(root, task, '隔离界面核验', 'UI测试', plan, '不是实机数据', pid=os.getpid())
    atomic_json(task / 'progress.json', {'state': 'RUNNING', 'step': 'test',
        'completed_steps': [{'name': 'compile', 'returncode': 0}]})
    (task / 'compile.log').write_text('PROBE COMPILE LOG\n')
    (task / 'queue.log').write_text('PROBE QUEUE LOG\n')
    if mode == 'failed':
        atomic_json(task / 'result.json', {'status': 'FAIL', 'error': '独立参考不一致（界面核验）',
            'steps': [{'name': 'compile', 'returncode': 0}, {'name': 'test', 'returncode': 1}]})
    elif mode == 'interrupted':
        manifest = json.loads((task / 'task.json').read_text())
        manifest['process']['start_ticks'] = 'not-the-original-process'
        atomic_json(task / 'task.json', manifest)
    history = []

    class FixtureHandler(Handler):
        def do_GET(self):
            if self.path == '/' and mode == 'interactions':
                page = (self.assets / 'index.html').read_bytes()
                return self.reply(200, page.replace(b'</body>', b'<script src="/probe.js" defer></script></body>'), 'text/html; charset=utf-8')
            if self.path == '/probe.js' and mode == 'interactions':
                return self.reply(200, PROBE, 'text/javascript; charset=utf-8')
            if self.path == '/api/tasks':
                count = len(history) + 1
                bad = (mode == 'offline' and count >= 2) or (mode == 'recovery' and count == 2)
                history.append(503 if bad else 200)
                if bad:
                    return self.reply(503, {'error': 'isolated connection fault'})
            super().do_GET()

    httpd = ThreadingHTTPServer(('127.0.0.1', 0), partial(FixtureHandler,
        store=TaskStore(root), assets=ROOT / 'web/task-monitor'))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread, history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8090/')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--browser', default=os.environ.get('CHROMIUM_PATH', '/home/astrolab/.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell'))
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    checks = []
    try:
        html = browser(args.browser, args.url, out, 'desktop')
        assert '22 / 22 项' in html and '46 / 46 个步骤已通过' in html
        assert '当前没有运行中的任务' in html
        assert '最终日志已复核' in html
        checks.append('真实任务22/22项、46/46步骤，明确当前没有运行任务')
        mobile = browser(args.browser, args.url, out, 'mobile', width=390)
        assert '22 / 22 项' in mobile and '已连接' in mobile
        checks.append('桌面和390像素手机页面真实渲染并保留截图')
        for mode in ('interactions', 'failed', 'interrupted', 'offline', 'recovery'):
            httpd, thread, history = fixture(out, mode)
            try:
                html = browser(args.browser, f'http://127.0.0.1:{httpd.server_port}/', out, mode, budget=10000)
                if mode == 'interactions':
                    assert 'data-ui-check="PASS"' in html
                    assert len(history) >= 2
                    checks.append('3秒自动刷新、未完成筛选、逐步骤日志及队列日志切换')
                elif mode == 'failed':
                    assert '独立参考不一致（界面核验）' in html and '失败 · 已停止' in html and '未执行' in html
                    checks.append('失败原因与未执行步骤显示')
                elif mode == 'interrupted':
                    assert '异常退出' in html and '任务进程已退出' in html
                    checks.append('进程身份不符时撤销运行状态')
                elif mode == 'offline':
                    assert re.search(r'id="disconnected" class="offline"', html)
                    assert '状态待确认' in html and history[-1] == 503
                    checks.append('断连横幅及实时状态撤销')
                else:
                    assert 503 in history and history[-1] == 200
                    assert re.search(r'id="disconnected" class="offline hidden"', html)
                    assert '正在执行：模型验证' in html
                    checks.append('断连后自动恢复实际任务状态')
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join()
        result = {'status': 'PASS', 'scope': 'real browser snapshots and isolated UI fault/interaction probes; no hardware changes', 'checks': checks}
    except Exception as exc:
        result = {'status': 'FAIL', 'error': str(exc), 'checks': checks}
        raise
    finally:
        atomic_json(out / 'result.json', result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
