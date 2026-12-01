"""Shared Hub transport. Read setup may retry; uncertain writes never replay."""
import http.cookiejar
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
HUB_HOST = 'root@192.168.99.119'

def ssh(host, command):
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, command]

def password():
    return subprocess.check_output(ssh(HUB_HOST, 'cd /opt/center-hub/current && docker compose --env-file /etc/center-hub/hub.env exec -T hub-api printenv ADMIN_PASSWORD'), text=True, stderr=subprocess.DEVNULL, timeout=20).rstrip('\n')

def configured_password(cfg):
    """An explicitly selected environment secret never falls back to SSH."""
    if 'password_env' in cfg:
        name=cfg['password_env']
        if not isinstance(name,str) or not name or not os.environ.get(name):
            raise ValueError('configured Hub password environment variable is unavailable')
        return os.environ[name]
    return connection_retry(password)

def connection_retry(read, seconds=180, clock=time.monotonic, sleep=time.sleep):
    """Authentication/read-only setup only; never wrap a hardware mutation."""
    deadline = clock() + seconds
    attempt = 0
    while True:
        try:
            return read()
        except Exception as exc:
            transient = isinstance(exc, (TimeoutError, ConnectionError, urllib.error.URLError, json.JSONDecodeError, subprocess.TimeoutExpired)) or (isinstance(exc, subprocess.CalledProcessError) and exc.returncode == 255)
            if isinstance(exc, urllib.error.HTTPError):
                transient = exc.code in (408, 429, 502, 503, 504)
            if not transient or clock() >= deadline:
                raise
            sleep(min(5, 0.5 * 2 ** min(attempt, 4), max(0, deadline - clock())))
            attempt += 1

class HubClient:

    def __init__(self, cfg, event):
        self.cfg = cfg
        self.event = event
        self.csrf = ''
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        secret = configured_password(cfg)
        connection_retry(lambda: self.call('/api/v1/auth/login', {'username': cfg['username'], 'password': secret}, private=True, timeout=8))
        self.csrf = connection_retry(lambda: self.call('/api/v1/auth/me', private=True, timeout=8))['csrf_token']

    def call(self, path, body=None, private=False, timeout=240):
        headers = {'accept': 'application/json'}
        if body is not None:
            headers.update({'content-type': 'application/json', 'x-csrf-token': self.csrf})
        request = urllib.request.Request(self.cfg['hub_url'].rstrip('/') + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
        if not private:
            self.event(dict(state='submitted', path=path, body=body))
        try:
            with self.opener.open(request, timeout=timeout) as response:
                value = json.load(response)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode(errors='replace')
            try:
                failure = json.loads(raw)
            except ValueError:
                failure = {'message': raw}
            exc.control_payload = failure
            if not private:
                self.event(dict(state='rejected', path=path, status=exc.code, result=failure))
            raise
        if not private:
            self.event(dict(state='completed', path=path, result=value))
        return value
