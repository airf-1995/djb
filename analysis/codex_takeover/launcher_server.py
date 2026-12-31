"""天涯明月刀 · 一体化本地离线总控台后端（零外部 CMD 弹窗）。

仅监听 127.0.0.1，在单一桌面窗口内原生集成：
  1. 游戏与离线服务静默启停 / 崩溃恢复 / 实时启动进度（零黑框 CMD）
  2. 内置完整 GM 引擎（/gm/*，同进程加载 GMApp 与离线队列工作线程）
  3. 离线话本导航与 BOSS 机制面板安全反代（/portal/*，校验本机归属会话）
  4. 角色存档与备份快照管理（备份 / 离线安全回档 / 删除）
  5. 实时日志与实机会话事件流查看器（/api/logs）
"""
import argparse
import ctypes
import hashlib
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from offline_game_path import inspect_game_root, resolve_client_exe, resolve_game_root, save_game_root
import release_updater

os.environ.setdefault('TD_FAST_MOVEMENT', '1')

HERE = Path(__file__).resolve().parent
GAME_ROOT = HERE.parent.parent
STATE_FILE = HERE / 'launcher_server.state.json'
UI_HTML = HERE / 'launcher_ui.html'
BG_IMAGE = HERE / 'static' / 'launcher' / 'wuxia_bg.jpg'
BACKUPS_DIR = HERE / 'gm_backups'
SESSIONS_DIR = HERE / 'offline_sessions'
LAST_LOG = HERE / 'last_session.log'
LAST_STOP_LOG = HERE / 'last_stop.log'
LAST_ERROR_LOG = HERE / 'last_error.log'
RUNTIME_ERROR_LOG = HERE / 'server_runtime_errors.log'
_LAUNCH_STATE = {'started_at': 0.0, 'dismissed_err_mtime': 0.0}
CANDIDATE_DAT = HERE / 'player_speed_candidate.dat'
EXPECTED_CANDIDATE_SHA256 = 'C41B71EDD6DFDEA24EBFB3931E9070F8C48E01C0E7B810A1D216F6EFB8A52B8B'
START_PS1 = HERE / 'start_offline_prototype.ps1'

CAREER_NAMES = {
    0: '真武', 1: '太白', 2: '神威', 3: '丐帮', 4: '唐门', 5: '五毒',
    6: '神刀', 7: '天香', 8: '移花', 9: '少林', 10: '从龙', 11: '雪衣',
    12: '长生', 13: '万象',
}

DIFF_LABELS = {
    'solo': '单人标准',
    'story': '剧情轻松',
    'original': '原版团本',
}

# Seamless obsidian-gold-jade theme override injected into embedded /gm/ iframe
GM_EMBED_CSS = """
<style id="console-embed-theme">
:root{
  --bg:#090e15;--panel:rgba(14,22,33,.90);--line:rgba(216,177,100,.22);
  --text:#edf2f7;--muted:#8fa1b5;--jade:#4fd1b5;--gold:#dfb86a;
}
html,body{background:transparent !important;color:var(--text) !important}
body{background:radial-gradient(ellipse at 85% 0%,rgba(223,184,106,.06),transparent 45%),#090e15 !important}
header{display:none !important}
.layout{min-height:100vh !important}
aside{background:rgba(10,16,24,.92) !important;border-right:1px solid rgba(216,177,100,.18) !important}
.role.selected{background:rgba(223,184,106,.14) !important;border-color:rgba(223,184,106,.55) !important}
.card,.metric{background:rgba(14,22,33,.86) !important;border-color:rgba(216,177,100,.20) !important}
.card-head{background:rgba(223,184,106,.04) !important;border-bottom-color:rgba(216,177,100,.16) !important}
button,input,select{background:#0f1722 !important;border-color:rgba(216,177,100,.22) !important}
button:hover:not(:disabled){border-color:var(--gold) !important;color:var(--gold) !important}
button.primary{background:linear-gradient(135deg,#cfa14b,#9c6e24) !important;color:#100b04 !important;border-color:#e6c57a !important}
button.primary:hover:not(:disabled){filter:brightness(1.08);color:#100b04 !important}
nav button.active{border-bottom-color:var(--gold) !important;color:var(--gold) !important}
.tag{border-color:rgba(79,209,181,.35) !important;color:var(--jade) !important;background:rgba(79,209,181,.08) !important}
::-webkit-scrollbar{width:6px;height:6px}
::-webkit-scrollbar-thumb{background:rgba(216,177,100,.26);border-radius:6px}
::-webkit-scrollbar-track{background:transparent}
</style>
"""

# Seamless obsidian-gold-jade theme override injected into proxied /portal/ iframe
PORTAL_EMBED_CSS = (
    "body{background:#090e15 !important;color:#edf2f7 !important;max-width:1180px !important;"
    "margin:18px auto !important;padding:0 24px 36px !important;font-family:'Microsoft YaHei UI','PingFang SC',sans-serif !important}"
    "h1{font-family:'STKaiti','KaiTi','SimSun',serif !important;color:#ebd092 !important;letter-spacing:3px;font-size:26px !important;margin:4px 0 8px !important}"
    "section{background:rgba(14,22,33,.90) !important;border:1px solid rgba(216,177,100,.22) !important;border-radius:12px !important;box-shadow:0 10px 28px rgba(0,0,0,.35)}"
    "input,select{background:#0e1621 !important;border:1px solid rgba(216,177,100,.25) !important;color:#edf2f7 !important}"
    "button{background:linear-gradient(135deg,#c99a45,#936621) !important;border:1px solid #e6c57a !important;color:#120c05 !important;font-weight:600}"
    "button:disabled{opacity:.38 !important}"
    ".status{color:#4fd1b5 !important}.note{color:#91a4b8 !important}"
    "#mechanic-map{background:#0a111a !important;border-color:rgba(216,177,100,.32) !important}"
)

PORTAL_STANDBY_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>离线话本导航 · 等待连接</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{min-height:100vh;display:grid;place-items:center;background:#090e15;color:#e8eef5;
font-family:"Microsoft YaHei UI","PingFang SC",sans-serif;padding:24px}
.box{max-width:520px;width:100%;text-align:center;padding:34px 28px;border-radius:14px;
background:rgba(14,22,33,.88);border:1px solid rgba(216,177,100,.28);box-shadow:0 18px 48px rgba(0,0,0,.45)}
.sigil{width:54px;height:54px;margin:0 auto 16px;border-radius:50%;display:grid;place-items:center;
border:1.5px solid rgba(223,184,106,.65);color:#dfb86a;font-family:"STKaiti","KaiTi",serif;font-size:26px;
background:radial-gradient(circle,rgba(223,184,106,.16),transparent 70%)}
h2{font-family:"STKaiti","KaiTi","SimSun",serif;font-size:24px;letter-spacing:4px;color:#f3dca4;margin-bottom:10px}
p{font-size:13px;color:#93a6ba;line-height:1.8;margin-bottom:18px}
.reason{font-size:12px;color:#dfb86a;background:rgba(223,184,106,.08);border:1px solid rgba(223,184,106,.22);
padding:10px 14px;border-radius:8px;margin-bottom:20px;word-break:break-word}
button{padding:10px 22px;border-radius:8px;border:1px solid rgba(223,184,106,.6);cursor:pointer;
background:linear-gradient(135deg,#c99a45,#8f6120);color:#120c05;font-weight:700;font-size:13px;letter-spacing:1px}
button:hover{filter:brightness(1.08)}
.pulse{font-size:11px;color:#4fd1b5;margin-top:14px;letter-spacing:1px}
</style></head><body>
<div class="box">
  <div class="sigil">阵</div>
  <h2>离线话本导航待命</h2>
  <p>话本导航会在游戏启动且角色进入场景后自动建立本机加密连接，随后即可在此页面直接传送话本、查看 BOSS 机制雷达与馥郁战利品。</p>
  <div class="reason">__REASON__</div>
  <button onclick="location.reload()">立即重新侦测</button>
  <div class="pulse">每 3 秒自动侦测游戏场景状态…</div>
</div>
<script>
setInterval(async () => {
  try {
    const r = await fetch('/portal/probe', { cache: 'no-store' });
    const d = await r.json();
    if (d && d.ready) location.reload();
  } catch (e) {}
}, 3000);
</script></body></html>"""


def _ps_json(script):
    try:
        out = subprocess.check_output(
            ['powershell', '-NoProfile', '-Command', script],
            stderr=subprocess.DEVNULL,
            timeout=5,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        ).decode('utf-8', errors='replace').strip()
        return json.loads(out) if out else []
    except Exception:
        return []


def _running_processes():
    script = (
        "$p = Get-CimInstance Win32_Process | Where-Object { "
        "$_.Name -like 'WuXia*' -or ($_.Name -like 'python*' -and ("
        "$_.CommandLine -like '*offline_prototype*' -or $_.CommandLine -like '*gm_server*')) "
        "} | Select-Object ProcessId, Name, CommandLine; "
        "if ($p) { @($p) | ConvertTo-Json -Compress } else { '[]' }"
    )
    rows = _ps_json(script)
    if isinstance(rows, dict):
        rows = [rows]
    return rows if isinstance(rows, list) else []


def _launch_stage_info():
    if not LAST_LOG.exists():
        return {'stage': 'idle', 'text': '', 'step': 0}
    try:
        lines = [ln.strip() for ln in LAST_LOG.read_text(encoding='utf-8', errors='replace').splitlines() if ln.strip()]
    except Exception:
        return {'stage': 'idle', 'text': '', 'step': 0}
    if not lines:
        return {'stage': 'idle', 'text': '', 'step': 0}
    text = lines[-1]
    low = text.lower()
    if 'connected after' in low:
        return {'stage': 'connected', 'text': text, 'step': 4}
    if 'loading client' in low:
        return {'stage': 'loading_client', 'text': text, 'step': 3}
    if 'preparing local server' in low:
        return {'stage': 'preparing_server', 'text': text, 'step': 2}
    if 'loading game data' in low:
        return {'stage': 'loading_data', 'text': text, 'step': 1}
    return {'stage': 'running', 'text': text, 'step': 1}


def _pick_active_role(roles):
    if not roles:
        return None
    def _mtime(r):
        p = HERE / f"role_inventory_{r.get('actor_id')}.mall.json"
        return p.stat().st_mtime if p.exists() else 0.0
    return max(roles, key=_mtime)


def _all_roles_summary():
    try:
        from native_role_store import load_roles
        roles = load_roles(HERE / 'offline_roles.json') or []
    except Exception:
        roles = []
    out = []
    for role in roles:
        actor_id = role.get('actor_id')
        save_path = HERE / f'role_inventory_{actor_id}.mall.json'
        diff = 'original'
        cd_ov = {'peacock': None, 'dabei': None, 'zhenpai': None}
        save_mb = 0.0
        mtime = 0.0
        in_dungeon = False
        dungeon_map = 0
        if save_path.exists():
            try:
                st = save_path.stat()
                save_mb = round(st.st_size / (1024 * 1024), 2)
                mtime = st.st_mtime
                raw = json.loads(save_path.read_text(encoding='utf-8'))
                tr = raw.get('travel') or {}
                diff = tr.get('dungeon_difficulty', 'original')
                ov = tr.get('skill_cd_overrides') or {}
                cd_ov = {
                    'peacock': ov.get('peacock'),
                    'dabei': ov.get('dabei'),
                    'zhenpai': ov.get('zhenpai'),
                }
                inst = tr.get('instance')
                if isinstance(inst, dict) and inst.get('map_id'):
                    in_dungeon = True
                    dungeon_map = int(inst.get('map_id', 0))
            except Exception:
                pass
        out.append({
            'actor_id': str(actor_id),
            'name': role.get('name', '侠士'),
            'level': role.get('level', 0),
            'career_id': role.get('career', 0),
            'career_name': CAREER_NAMES.get(role.get('career', 0), '江湖客'),
            'save_file': save_path.name,
            'save_mb': save_mb,
            'mtime': mtime,
            'mtime_text': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(mtime)) if mtime else '未生成',
            'difficulty': diff,
            'difficulty_label': DIFF_LABELS.get(diff, diff),
            'skill_cd_overrides': cd_ov,
            'in_dungeon': in_dungeon,
            'dungeon_map': dungeon_map,
        })
    out.sort(key=lambda r: r['mtime'], reverse=True)
    return out


def _git_info():
    try:
        return subprocess.check_output(
            ['git', 'log', '-1', '--format=%h %cd', '--date=format:%m-%d %H:%M'],
            cwd=str(HERE),
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        ).decode('utf-8', errors='replace').strip()
    except Exception:
        return ''


class EmbeddedGM:
    """Lazy-initialized in-process GMApp so launcher opens instantaneously."""

    def __init__(self):
        self.lock = threading.Lock()
        self.app = None
        self.error = None
        self.ready = False
        self._started = False
        self.started_at = 0.0

    def start_async(self):
        with self.lock:
            if self._started:
                return
            self._started = True
            self.started_at = time.time()
        threading.Thread(target=self._init_worker, name='console-gm-init', daemon=True).start()

    def elapsed(self):
        with self.lock:
            return int(max(0, time.time() - self.started_at)) if self.started_at else 0

    def _init_worker(self):
        try:
            from gm_server import GMApp
            app = GMApp()
            threading.Thread(target=app.offline_worker, name='console-gm-offline', daemon=True).start()
            with self.lock:
                self.app = app
                self.ready = True
                self.error = None
        except Exception as exc:
            with self.lock:
                self.error = str(exc)

    def get(self, wait_seconds=0.0):
        self.start_async()
        deadline = time.time() + wait_seconds
        while True:
            with self.lock:
                if self.app is not None:
                    return self.app
                if self.error is not None:
                    raise RuntimeError(f'内置 GM 初始化失败：{self.error}')
                elapsed = int(max(0, time.time() - self.started_at))
            if time.time() >= deadline:
                raise RuntimeError(f'内置 GM 正在加载 39,693 条原道具库与角色数据（已用 {elapsed} 秒，约需 25–35 秒）…')
            time.sleep(0.1)

    def stop(self):
        with self.lock:
            if self.app is not None:
                self.app.stopping.set()


class PortalProxy:
    """Secure loopback reverse-proxy for native_dungeon_portal.py."""

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    def __init__(self):
        self.lock = threading.Lock()
        self.url = None
        self.origin = None
        self.netloc = None
        self.csrf = None
        self.opener = None
        self.info = None

    def probe(self):
        try:
            from open_dungeon_portal import read_owned_portal
            url, info = read_owned_portal()
            return {'ready': True, 'url': url, 'actor': info.get('actor'), 'reason': ''}
        except Exception as exc:
            return {'ready': False, 'url': None, 'actor': None, 'reason': str(exc)}

    def fetch_page(self):
        from open_dungeon_portal import read_owned_portal
        url, info = read_owned_portal()
        parsed = urlsplit(url)
        netloc = parsed.netloc
        origin = 'http://' + netloc
        cookies = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(cookies),
            self._NoRedirect(),
        )
        req = urllib.request.Request(url, headers={'Host': netloc})
        with opener.open(req, timeout=3.5) as resp:
            raw = resp.read(256000)
            csp = resp.headers.get('Content-Security-Policy', '')
        html = raw.decode('utf-8')
        match = re.search(r'const csrf="([0-9a-f]{64})";', html)
        if not match:
            raise ValueError('话本导航页面校验失败')
        csrf = match.group(1)
        with self.lock:
            self.url = url
            self.origin = origin
            self.netloc = netloc
            self.csrf = csrf
            self.opener = opener
            self.info = info
        # Route portal fetch() calls through /portal/* and apply unified console styling inside nonce style block
        html = html.replace('fetch(path,', "fetch(path.startsWith('/portal/')?path:'/portal'+path,", 1)
        html = html.replace('</style>', PORTAL_EMBED_CSS + '</style>', 1)
        csp = csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
        return html, csp

    def forward_api(self, api_path, body, client_csrf):
        with self.lock:
            opener = self.opener
            origin = self.origin
            netloc = self.netloc
            csrf = self.csrf
        if not opener or not origin or not csrf:
            return 503, json.dumps({'error': '话本导航会话未建立，请刷新导航页'}, ensure_ascii=False).encode('utf-8')
        if not client_csrf or not secrets.compare_digest(client_csrf, csrf):
            return 403, json.dumps({'error': '话本导航令牌已过期，请刷新导航页'}, ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(
            origin + api_path,
            data=body,
            method='POST',
            headers={
                'Host': netloc,
                'Origin': origin,
                'Content-Type': 'application/json',
                'X-CSRF-Token': csrf,
            },
        )
        try:
            with opener.open(req, timeout=4.0) as resp:
                return resp.status, resp.read(512000)
        except urllib.error.HTTPError as err:
            return err.code, err.read(65536)
        except Exception as exc:
            return 502, json.dumps({'error': f'话本导航已断开：{exc}'}, ensure_ascii=False).encode('utf-8')


def _verify_candidate_dat():
    if not CANDIDATE_DAT.is_file():
        raise ValueError(f'缺少离线启动文件：{CANDIDATE_DAT.name}')
    h = hashlib.sha256()
    with CANDIDATE_DAT.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    if h.hexdigest().upper() != EXPECTED_CANDIDATE_SHA256:
        raise ValueError('player_speed_candidate.dat 校验和不匹配，拒绝自动启动')


def _launch_hidden_elevated_ps(ps_args):
    """Launch PowerShell completely hidden (SW_HIDE=0) with elevation — zero CMD popups."""
    ps_exe = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe')
    arg_str = ' '.join(ps_args)
    rc = ctypes.windll.shell32.ShellExecuteW(None, 'runas', ps_exe, arg_str, str(HERE), 0)
    if rc <= 32:
        if rc == 5:
            raise ValueError('已取消管理员权限授权（启动游戏需要注入权限）')
        raise ValueError(f'启动后台进程失败（ShellExecuteW 返回 {rc}）')


def _list_backups():
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in sorted(BACKUPS_DIR.glob('*.json'), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            st = p.stat()
            m = re.match(r'^role_inventory_(\d+)\.mall\.(.+?)\.json$', p.name)
            actor_id = m.group(1) if m else ''
            rows.append({
                'name': p.name,
                'actor_id': actor_id,
                'size_mb': round(st.st_size / (1024 * 1024), 2),
                'mtime': st.st_mtime,
                'mtime_text': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
            })
        except OSError:
            continue
    return rows[:120]


def _read_tail_lines(path, max_lines=160, max_bytes=262144):
    if not path.is_file():
        return []
    try:
        size = path.stat().st_size
        with path.open('rb') as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # discard partial leading line
            text = f.read().decode('utf-8', errors='replace')
        return text.splitlines()[-max_lines:]
    except Exception as exc:
        return [f'[读取失败: {exc}]']


def _read_logs(kind, query='', errors_only=False):
    q = (query or '').strip().casefold()
    if kind == 'session':
        lines = []
        if LAST_LOG.is_file():
            lines.append('=== 最近启动日志 (last_session.log) ===')
            lines.extend(_read_tail_lines(LAST_LOG, 120))
        if LAST_STOP_LOG.is_file():
            lines.append('')
            lines.append('=== 最近停止日志 (last_stop.log) ===')
            lines.extend(_read_tail_lines(LAST_STOP_LOG, 60))
        if not lines:
            lines = ['暂无启动或停止日志。']
    elif kind == 'error':
        lines = []
        if LAST_ERROR_LOG.is_file():
            lines.append('=== 最近启动异常 (last_error.log) ===')
            lines.extend(_read_tail_lines(LAST_ERROR_LOG, 80))
        if RUNTIME_ERROR_LOG.is_file():
            lines.append('')
            lines.append('=== 运行时异常记录尾部 (server_runtime_errors.log) ===')
            lines.extend(_read_tail_lines(RUNTIME_ERROR_LOG, 120))
        if not lines:
            lines = ['暂无异常记录。']
    elif kind == 'events':
        lines = []
        if SESSIONS_DIR.is_dir():
            files = sorted(SESSIONS_DIR.glob('*.server.jsonl'), key=lambda p: p.stat().st_mtime, reverse=True)
            if files:
                latest = files[0]
                raw_lines = _read_tail_lines(latest, 450, max_bytes=524288)
                skip_kinds = {'client_move', 'heartbeat', 'career_description_tick_committed', 'scheduled_response'}
                for raw in raw_lines:
                    try:
                        ev = json.loads(raw)
                    except Exception:
                        continue
                    k = str(ev.get('kind', ''))
                    if k in skip_kinds:
                        continue
                    if ev.get('mid') in (0x1f, 0x67ae, 0x10, 0x11):
                        continue
                    is_err = any(w in k.lower() for w in ('error', 'reject', 'fail', 'crash', 'warn')) or 'error' in ev or 'reason' in ev
                    if errors_only and not is_err:
                        continue
                    ts = time.strftime('%H:%M:%S', time.localtime(ev.get('time', 0))) if ev.get('time') else '--:--:--'
                    summary = {key: val for key, val in ev.items() if key not in ('time', 'connection_id', 'hex', 'truncated')}
                    line = f"[{ts}] {k} | {json.dumps(summary, ensure_ascii=False)[:260]}"
                    lines.append(line)
                lines = [f'=== 实机事件流：{latest.name}（已过滤心跳/移动） ==='] + lines[-180:]
        if not lines:
            lines = ['暂无实机会话事件日志。']
    elif kind == 'gm_history':
        lines = []
        try:
            from gm_core import CommandBus
            rows = CommandBus(HERE / 'gm_commands.sqlite3').history()[:80]
            for row in rows:
                st = row.get('state', '')
                if errors_only and st != 'error':
                    continue
                ts = time.strftime('%m-%d %H:%M:%S', time.localtime(row.get('created_at', 0)))
                cmd = row.get('command', {})
                res = row.get('result') or {}
                msg = res.get('message', '') if isinstance(res, dict) else str(res)
                lines.append(f"[{ts}] [{st.upper()}] 角色 {row.get('actor')} · {cmd.get('action')} -> {msg}")
        except Exception as exc:
            lines = [f'读取 GM 历史失败：{exc}']
        if not lines:
            lines = ['暂无 GM 执行记录。']
    else:
        lines = ['未知日志分类。']

    if q:
        lines = [ln for ln in lines if ln.startswith('===') or q in ln.casefold()]
    return {'kind': kind, 'lines': lines, 'count': len(lines)}


def _submit_gm_command(embedded_gm, command, actor_id=None):
    from gm_core import CommandBus, validate_command
    from native_role_store import load_roles
    roles = load_roles(HERE / 'offline_roles.json') or []
    bus = embedded_gm.app.bus if embedded_gm.ready and embedded_gm.app else CommandBus(HERE / 'gm_commands.sqlite3')
    if actor_id:
        active_role = next((r for r in roles if str(r.get('actor_id')) == str(actor_id)), None)
    else:
        online_actor = bus.active_actor()
        active_role = next((r for r in roles if str(r.get('actor_id')) == str(online_actor)), None) if online_actor else None
        if active_role is None:
            active_role = _pick_active_role(roles)
    if not active_role:
        raise ValueError('未找到本地角色存档')
    target_actor = active_role['actor_id']
    policies = embedded_gm.app.catalog.policies if embedded_gm.ready and embedded_gm.app else {}
    validate_command(command, policies)
    req_id = bus.submit(target_actor, command)
    # Wait up to 3.0s for either live server or embedded offline_worker to consume
    deadline = time.time() + 3.0
    while time.time() < deadline:
        row = bus.get(req_id)
        if row and row['state'] in ('applied', 'error'):
            raw_res = row.get('result')
            data = json.loads(raw_res) if isinstance(raw_res, str) else (raw_res or {})
            if row['state'] == 'error':
                raise ValueError(data.get('message', '执行失败'))
            return data.get('message', '已执行生效')
        time.sleep(0.12)
    return '指令已写入队列（内置 GM 加载完毕或游戏在线后自动执行）'


def _summarize_launch_error(raw_text, mtime):
    text = (raw_text or '').strip()
    low = text.lower()
    patterns = [
        (
            ('firewall must already be enabled', 'wfp (bfe) unavailable', 'wfp unavailable'),
            '网络隔离初始化失败（Windows BFE 服务与防火墙均不可用）',
            '离线版默认使用 Windows WFP 内核隔离（无需打开防火墙）；当前系统连 BFE 服务也被禁用了，请启用「Base Filtering Engine」服务或临时开启 Windows 防火墙后重试。',
        ),
        (
            ('administrator token required',),
            '缺少管理员权限（UAC 提权未生效）',
            '点击「踏入江湖」后，请在系统弹出的 UAC 权限确认窗口中点击「是」。',
        ),
        (
            ('game already running', 'another game started'),
            '检测到游戏进程已在运行中',
            '请先点击「安全停止」，或在任务管理器中结束残留的 WuXia_Client_dx12.exe 后重试。',
        ),
        (
            ('needs recovery', 'another offline session', 'session.lock'),
            '检测到上次异常退出的残留会话',
            '请先点击「异常恢复」按钮清理残留会话，再重新点击「踏入江湖」。',
        ),
        (
            ('unsupported client build',),
            '当前客户端版本暂未适配',
            '请在下方「游戏客户端路径」重新选择已适配的目录（2026-10-26 归档版 / WeGame 2026-12-23 版 / WeGame 2026-12-28 版 / WeGame 2026-12-29 版）。',
        ),
        (
            ('game exited before connecting', 'client did not connect'),
            '客户端在连接本地服务前已退出或超时',
            '请点击「查看报错日志」核对具体原因，并确认客户端文件完整、未被杀毒软件拦截。',
        ),
        (
            ('no module named', 'dll load failed', 'frida'),
            '内置运行库（Python / Frida）加载失败',
            '请确认压缩包内的 runtime\\python 目录已完整解压，未被杀毒软件误隔离。',
        ),
    ]
    title = '离线启动异常退出'
    hint = '请点击「查看报错日志」查看完整诊断信息。'
    for keys, matched_title, matched_hint in patterns:
        if any(k in low for k in keys):
            title, hint = matched_title, matched_hint
            break

    detail_line = ''
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if any(tok in s for tok in ('RuntimeError:', 'FileNotFoundError:', 'ValueError:', 'WfpError:', 'OSError:', 'PermissionError:', 'ImportError:', 'throw ')):
            detail_line = s
            break
    if not detail_line:
        for line in reversed(text.splitlines()):
            s = line.strip()
            if s and not s.startswith('Offline prototype failed') and not s.startswith('Time:'):
                detail_line = s
                break
    return {
        'title': title,
        'hint': hint,
        'detail': detail_line[:240],
        'time_text': time.strftime('%H:%M:%S', time.localtime(mtime)) if mtime else '',
        'mtime': mtime,
    }


def _read_recent_launch_error(game_running, server_running):
    if game_running or server_running:
        return None
    if not LAST_ERROR_LOG.is_file():
        return None
    try:
        st = LAST_ERROR_LOG.stat()
    except OSError:
        return None
    err_mtime = st.st_mtime
    if err_mtime <= _LAUNCH_STATE['dismissed_err_mtime']:
        return None
    started_at = _LAUNCH_STATE['started_at']
    if started_at > 0:
        if err_mtime < started_at - 2.0:
            return None
    else:
        if time.time() - err_mtime > 600:
            return None
        if LAST_LOG.is_file():
            try:
                log_st = LAST_LOG.stat()
                if log_st.st_mtime > err_mtime:
                    log_tail = LAST_LOG.read_text(encoding='utf-8', errors='replace')[-400:].lower()
                    if 'connected after' in log_tail:
                        return None
            except OSError:
                pass
    try:
        raw = LAST_ERROR_LOG.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    if not raw.strip():
        return None
    return _summarize_launch_error(raw, err_mtime)


def _collect_status(embedded_gm, portal_proxy):
    procs = _running_processes()
    game_pids = [p['ProcessId'] for p in procs if str(p.get('Name', '')).lower().startswith('wuxia')]
    server_pids = [p['ProcessId'] for p in procs if 'offline_prototype' in str(p.get('CommandLine', '')).lower()]
    roles = _all_roles_summary()
    portal_state = portal_proxy.probe() if (game_pids and server_pids) else {'ready': False, 'reason': '游戏未启动'}
    stage_info = _launch_stage_info()
    launch_error = _read_recent_launch_error(bool(game_pids), bool(server_pids))
    return {
        'game_running': bool(game_pids),
        'game_pids': game_pids,
        'server_running': bool(server_pids),
        'server_pids': server_pids,
        'gm_ready': embedded_gm.ready,
        'gm_error': embedded_gm.error,
        'portal_ready': portal_state['ready'],
        'portal_reason': portal_state.get('reason', ''),
        'launch_stage': stage_info['text'],
        'launch_step': stage_info['step'],
        'launch_error': launch_error,
        'role': roles[0] if roles else None,
        'roles': roles,
        'game_path': inspect_game_root(),
        'updater': release_updater.get_status(),
        'git': _git_info(),
        'has_bg': BG_IMAGE.exists(),
        'ts': time.time(),
    }


def _console_python_exe():
    exe = Path(sys.executable)
    if exe.name.lower() == 'pythonw.exe':
        sibling = exe.with_name('python.exe')
        if sibling.is_file():
            return str(sibling)
    return str(exe)


def _verify_client_exe():
    info = inspect_game_root()
    if not info['exists']:
        raise ValueError(
            f"未找到游戏客户端：{info['exe_path']}\n"
            f"请在总控台「客户端路径」中手动选择已安装的天刀目录或 XVersion\\WuXia_Client_dx12.exe"
        )
    if not info['supported']:
        raise ValueError(
            f"客户端版本不匹配，无法注入启动！当前 WuXia_Client_dx12.exe SHA256={info['sha256_short']}…，"
            f"已适配版本：2026-10-26 归档版 / WeGame 2026-12-23 版 / WeGame 2026-12-28 版"
        )
    return info


def _find_console_hwnd():
    user32 = ctypes.windll.user32
    fg = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    if fg:
        user32.GetWindowTextW(fg, buf, 256)
        if '天涯明月刀' in buf.value:
            return fg
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):
        if user32.IsWindowVisible(hwnd):
            user32.GetWindowTextW(hwnd, buf, 256)
            if '一体化江湖总控台' in buf.value:
                found.append(hwnd)
                return False
        return True
    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return found[0] if found else (fg or 0)


def _browse_client_exe_dialog():
    from ctypes import wintypes

    cur_root = resolve_game_root()
    init_dir = cur_root / 'XVersion'
    if not init_dir.is_dir():
        init_dir = cur_root if cur_root.is_dir() else Path.home()

    owner_hwnd = _find_console_hwnd()
    dlg_title = '选择天涯明月刀客户端主程序 (WuXia_Client_dx12.exe)'
    result_holder = {'path': '', 'done': False}

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ('lStructSize', wintypes.DWORD),
            ('hwndOwner', wintypes.HWND),
            ('hInstance', wintypes.HINSTANCE),
            ('lpstrFilter', wintypes.LPCWSTR),
            ('lpstrCustomFilter', wintypes.LPWSTR),
            ('nMaxCustFilter', wintypes.DWORD),
            ('nFilterIndex', wintypes.DWORD),
            ('lpstrFile', wintypes.LPWSTR),
            ('nMaxFile', wintypes.DWORD),
            ('lpstrFileTitle', wintypes.LPWSTR),
            ('nMaxFileTitle', wintypes.DWORD),
            ('lpstrInitialDir', wintypes.LPCWSTR),
            ('lpstrTitle', wintypes.LPCWSTR),
            ('Flags', wintypes.DWORD),
            ('nFileOffset', wintypes.WORD),
            ('nFileExtension', wintypes.WORD),
            ('lpstrDefExt', wintypes.LPCWSTR),
            ('lCustData', wintypes.LPARAM),
            ('lpfnHook', ctypes.c_void_p),
            ('lpTemplateName', wintypes.LPCWSTR),
            ('pvReserved', ctypes.c_void_p),
            ('dwReserved', wintypes.DWORD),
            ('FlagsEx', wintypes.DWORD),
        ]

    def _raise_dialog_topmost():
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.AllowSetForegroundWindow(0xFFFFFFFF)
        HWND_TOPMOST = ctypes.c_void_p(-1)
        SWP_FLAGS = 0x0001 | 0x0002 | 0x0040  # NOSIZE | NOMOVE | SHOWWINDOW
        deadline = time.monotonic() + 3.0
        while not result_holder['done'] and time.monotonic() < deadline:
            hwnd = user32.FindWindowW('#32770', dlg_title)
            if hwnd:
                user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                return
            time.sleep(0.04)

    def _run_sta():
        ole32 = ctypes.windll.ole32
        comdlg32 = ctypes.windll.comdlg32
        comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
        comdlg32.GetOpenFileNameW.restype = wintypes.BOOL
        hr = ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        try:
            file_buf = ctypes.create_unicode_buffer(32768)
            flt = '天刀客户端 (WuXia_Client_dx12.exe)\0WuXia_Client_dx12.exe\0可执行文件 (*.exe)\0*.exe\0\0'
            ofn = OPENFILENAMEW()
            ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
            ofn.hwndOwner = owner_hwnd or None
            ofn.lpstrFilter = flt
            ofn.nFilterIndex = 1
            ofn.lpstrFile = ctypes.cast(file_buf, wintypes.LPWSTR)
            ofn.nMaxFile = len(file_buf)
            ofn.lpstrInitialDir = str(init_dir)
            ofn.lpstrTitle = dlg_title
            # OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR
            ofn.Flags = 0x00080000 | 0x00001000 | 0x00000800 | 0x00000008
            threading.Thread(target=_raise_dialog_topmost, daemon=True).start()
            if comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
                result_holder['path'] = file_buf.value.strip()
        finally:
            result_holder['done'] = True
            if hr in (0, 1):
                ole32.CoUninitialize()

    t = threading.Thread(target=_run_sta, daemon=True)
    t.start()
    t.join(timeout=180)
    return result_holder['path']


def _perform_action(action, payload, embedded_gm):
    if action in ('start_game', 'start_roaming'):
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            return {'message': '本地离线游戏已在运行中，请勿重复启动'}
        client_info = _verify_client_exe()
        _verify_candidate_dat()
        py_exe = _console_python_exe()
        # Silent auto-recovery for any crashed leftover session
        try:
            subprocess.run(
                [py_exe, '-B', str(HERE / 'offline_prototype.py'), '--recover'],
                cwd=str(HERE),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        except Exception:
            pass
        ps_args = [
            '-NoProfile', '-ExecutionPolicy', 'RemoteSigned',
            '-File', f'"{START_PS1}"',
            '-CandidatePath', f'"{CANDIDATE_DAT}"',
            '-PythonPath', f'"{py_exe}"',
            '-GameRoot', f'"{client_info["game_root"]}"',
        ]
        if action == 'start_game':
            ps_args.append('-NativeServer')
        _LAUNCH_STATE['dismissed_err_mtime'] = LAST_ERROR_LOG.stat().st_mtime if LAST_ERROR_LOG.is_file() else 0.0
        _LAUNCH_STATE['started_at'] = time.time()
        try:
            _launch_hidden_elevated_ps(ps_args)
        except Exception as exc:
            raise ValueError(f'未能拉起提权启动器（可能取消了 UAC 管理员确认）：{exc}')
        label = '本地离线游戏（完整原生服）' if action == 'start_game' else '本地漫游旧版'
        return {'message': f'已静默拉起{label}，可在下方实时查看启动进度（无 CMD 黑框）'}

    if action == 'stop_game':
        ps_exe = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe')
        py_exe = _console_python_exe()
        if START_PS1.is_file():
            try:
                subprocess.run(
                    [ps_exe, '-NoProfile', '-ExecutionPolicy', 'RemoteSigned', '-File', str(START_PS1), '-Stop', '-PythonPath', py_exe],
                    cwd=str(HERE),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            except Exception:
                pass
        procs = _running_processes()
        killed = 0
        for p in procs:
            name = str(p.get('Name', '')).lower()
            cl = str(p.get('CommandLine', '')).lower()
            if name.startswith('wuxia') or 'offline_prototype' in cl:
                try:
                    subprocess.run(
                        ['taskkill', '/PID', str(p['ProcessId']), '/F'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                    )
                    killed += 1
                except Exception:
                    pass
        return {'message': f'已安全停止游戏与离线服务（清理 {killed} 个残留进程）'}

    if action == 'recover_session':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') for p in procs):
            raise ValueError('游戏正在运行，请先点击「安全停止」再执行异常恢复')
        proc = subprocess.run(
            [sys.executable, '-B', str(HERE / 'offline_prototype.py'), '--recover'],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        out = (proc.stdout or proc.stderr or '').strip()
        if proc.returncode != 0:
            raise ValueError(out or f'恢复失败（退出码 {proc.returncode}）')
        return {'message': out or '已完成残留会话检测与恢复'}

    if action == 'quick_difficulty':
        diff = payload.get('difficulty')
        if diff not in ('solo', 'story', 'original'):
            raise ValueError('无效的副本难度档位')
        msg = _submit_gm_command(embedded_gm, {'action': 'dungeon_control', 'operation': 'set_difficulty', 'difficulty': diff}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_cd':
        raw = payload.get('seconds')
        sec = None if raw in (None, '', 'normal') else int(raw)
        if sec is not None and not (0 <= sec <= 3600):
            raise ValueError('冷却秒数须在 0–3600 之间')
        target = payload.get('target', 'all')
        if target not in ('peacock', 'dabei', 'zhenpai', 'all'):
            raise ValueError('无效的冷却控制目标')
        msg = _submit_gm_command(embedded_gm, {'action': 'set_skill_cd', 'target': target, 'seconds': sec}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_restore_all':
        msg = _submit_gm_command(embedded_gm, {'action': 'restore_resources', 'scope': 'all'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_xinfa':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_base_xinfa'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_identity_exp':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_identity_exp'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_shenbing':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_shenbing'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_child_skills':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_child_skills'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_fashion_collect':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_fashion_collect'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_max_xinfa_yanxi':
        msg = _submit_gm_command(embedded_gm, {'action': 'max_xinfa_yanxi'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_complete_main_story':
        msg = _submit_gm_command(embedded_gm, {'action': 'complete_main_story'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_complete_child_growth':
        msg = _submit_gm_command(embedded_gm, {'action': 'complete_child_growth'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'quick_leave_dungeon':
        msg = _submit_gm_command(embedded_gm, {'action': 'dungeon_control', 'operation': 'force_leave'}, payload.get('actor_id'))
        return {'message': msg}

    if action == 'b2_showcase':
        op = payload.get('operation', 'start')
        cmd = {'action': 'b2_showcase', 'operation': op}
        if op == 'start':
            cmd['career'] = int(payload.get('career', 0))
        msg = _submit_gm_command(embedded_gm, cmd, payload.get('actor_id'))
        return {'message': msg}

    if action == 'training_dummy':
        op = payload.get('operation', 'spawn')
        cmd = {'action': 'training_dummy', 'operation': op}
        if op == 'spawn':
            cmd['mode'] = str(payload.get('mode', 'normal'))
        msg = _submit_gm_command(embedded_gm, cmd, payload.get('actor_id'))
        return {'message': msg}

    if action == 'backup_save':
        BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d_%H%M%S')
        copied = []
        for src in HERE.glob('role_inventory_*.mall.json'):
            dst = BACKUPS_DIR / f'{src.stem}.{stamp}.bak.json'
            shutil.copy2(src, dst)
            copied.append(dst.name)
        if not copied:
            raise ValueError('未找到可备份的角色存档文件')
        return {'message': f'已备份 {len(copied)} 份角色存档至备份库（{copied[0]}）'}

    if action == 'restore_backup':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            raise ValueError('游戏或离线服务正在运行，请先点击「安全停止」后再恢复存档')
        name = str(payload.get('name', ''))
        if not name or '/' in name or '\\' in name or '..' in name or not name.endswith('.json'):
            raise ValueError('无效的备份文件名')
        src = (BACKUPS_DIR / name).resolve()
        if src.parent != BACKUPS_DIR.resolve() or not src.is_file():
            raise ValueError('备份文件不存在')
        m = re.match(r'^role_inventory_(\d+)\.mall\.', name)
        if not m:
            raise ValueError('该备份文件名未包含角色编号，无法自动匹配目标存档')
        actor_id = m.group(1)
        # Validate JSON integrity before overwriting
        json.loads(src.read_text(encoding='utf-8'))
        target = HERE / f'role_inventory_{actor_id}.mall.json'
        if target.exists():
            stamp = time.strftime('%Y%m%d_%H%M%S')
            shutil.copy2(target, BACKUPS_DIR / f'{target.stem}.before_restore_{stamp}.bak.json')
        tmp_dst = target.with_suffix('.restore_tmp.json')
        shutil.copy2(src, tmp_dst)
        os.replace(tmp_dst, target)
        return {'message': f'已将角色 {actor_id[-8:]} 回档至 {name}（恢复前已自动留存保险备份）'}

    if action == 'delete_backup':
        name = str(payload.get('name', ''))
        if not name or '/' in name or '\\' in name or '..' in name or not name.endswith('.json'):
            raise ValueError('无效的备份文件名')
        src = (BACKUPS_DIR / name).resolve()
        if src.parent != BACKUPS_DIR.resolve() or not src.is_file():
            raise ValueError('备份文件不存在')
        src.unlink()
        return {'message': f'已删除备份：{name}'}

    if action == 'set_game_path':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            raise ValueError('游戏或离线服务正在运行，请先点击「安全停止」后再修改客户端路径')
        raw_path = str(payload.get('path', '')).strip()
        info = save_game_root(raw_path)
        return {
            'message': f"客户端路径已保存（{info['build_label']}）：{info['game_root']}",
            'game_path': info,
        }

    if action == 'reset_game_path':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            raise ValueError('游戏或离线服务正在运行，请先点击「安全停止」后再重置客户端路径')
        info = save_game_root(None)
        return {
            'message': f"已恢复默认客户端目录：{info['game_root']}",
            'game_path': info,
        }

    if action == 'browse_game_path':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            raise ValueError('游戏或离线服务正在运行，请先点击「安全停止」后再选择客户端路径')
        picked = _browse_client_exe_dialog()
        if not picked:
            return {'cancelled': True, 'message': '已取消选择客户端路径', 'game_path': inspect_game_root()}
        info = save_game_root(picked)
        return {
            'message': f"已选择客户端（{info['build_label']}）：{info['game_root']}",
            'game_path': info,
        }

    if action == 'dismiss_launch_error':
        _LAUNCH_STATE['dismissed_err_mtime'] = LAST_ERROR_LOG.stat().st_mtime if LAST_ERROR_LOG.is_file() else time.time()
        return {'message': '已关闭错误提示'}

    if action == 'check_update':
        st = release_updater.check_latest_release()
        return {'message': st.get('stage_text') or '检测完成', 'updater': st}

    if action == 'pull_update':
        procs = _running_processes()
        if any(str(p.get('Name', '')).lower().startswith('wuxia') or 'offline_prototype' in str(p.get('CommandLine', '')).lower() for p in procs):
            raise ValueError('游戏或离线服务正在运行，请先点击「安全停止」后再拉取更新')
        st = release_updater.start_pull_update(force=bool(payload.get('force')))
        return {'message': st.get('stage_text') or '已开始拉取更新', 'updater': st}

    if action == 'open_folder':
        which = payload.get('which', 'root')
        active_root = resolve_game_root()
        mapping = {
            'root': active_root,
            'saves': HERE,
            'backups': BACKUPS_DIR,
            'logs': SESSIONS_DIR,
        }
        target_dir = mapping.get(which, active_root)
        target_dir.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target_dir))
        return {'message': f'已在资源管理器打开：{target_dir.name}'}

    raise ValueError(f'未知操作：{action}')


def _open_desktop_window(url):
    """Prefer Edge/Chrome --app mode for a clean frameless desktop command center."""
    candidates = [
        Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(os.environ.get('ProgramFiles', '')) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
        Path(os.environ.get('ProgramFiles', '')) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        Path(os.environ.get('LocalAppData', '')) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
    ]
    for exe in candidates:
        if exe.is_file():
            try:
                subprocess.Popen(
                    [str(exe), f'--app={url}', '--window-size=1380,860'],
                    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
                )
                return True
            except Exception:
                pass
    webbrowser.open(url)
    return False


def _script_sha():
    try:
        h = hashlib.sha256()
        for rel in ('launcher_server.py', 'launcher_ui.html', 'offline_game_path.py', 'offline_prototype.py', 'wegame_1223_hooks.py', 'release_updater.py'):
            p = HERE / rel
            if p.is_file():
                h.update(rel.encode('utf-8'))
                h.update(b'\0')
                h.update(p.read_bytes())
        return h.hexdigest()[:16]
    except Exception:
        return ''


def _terminate_stale_launcher_pid(pid):
    if not isinstance(pid, int) or pid <= 0 or pid == os.getpid():
        return
    try:
        out = subprocess.run(
            ['powershell', '-NoProfile', '-Command',
             f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
             "if ($p -and $p.CommandLine -like '*launcher_server.py*') { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }"],
            capture_output=True, text=True, timeout=4.0, creationflags=0x08000000,
        )
        _ = out
    except Exception:
        pass


def _try_reuse_existing(open_window):
    if not STATE_FILE.exists():
        return False
    cur_sha = _script_sha()
    try:
        info = json.loads(STATE_FILE.read_text(encoding='utf-8'))
        url = info.get('url')
        if not url:
            return False
        req = urllib.request.Request(url.split('?')[0].rstrip('/') + '/api/ping')
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode('utf-8'))
                if data.get('integrated_v2') and (not cur_sha or info.get('script_sha') == cur_sha):
                    if open_window:
                        _open_desktop_window(url)
                    return True
                # Existing launcher is an older version on disk -> replace it cleanly!
                _terminate_stale_launcher_pid(info.get('pid'))
                time.sleep(0.35)
                return False
    except Exception:
        pass
    return False


def _pick_port():
    for port in (18765, 18766, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', port))
                return s.getsockname()[1]
        except OSError:
            continue
    return 0


def build_handler(token, embedded_gm, portal_proxy, shutdown_cb):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def _send(self, code, content_type, body, extra_headers=None):
            if isinstance(body, str):
                body = body.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _same_host(self):
            expected = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != expected:
                return False
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + expected:
                return False
            return True

        def _check_token(self):
            return self._same_host() and secrets.compare_digest(self.headers.get('X-Launcher-Token', ''), token)

        def _check_gm_token(self, app):
            return self._same_host() and secrets.compare_digest(self.headers.get('X-GM-Token', ''), app.token)

        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path
            params = parse_qs(parsed.query)

            if path == '/api/ping':
                self._send(200, 'application/json; charset=utf-8', json.dumps({'ok': True, 'integrated_v2': True}))
                return
            if path in ('/', '/index.html'):
                html = UI_HTML.read_text(encoding='utf-8').replace('__LAUNCHER_TOKEN__', token)
                self._send(200, 'text/html; charset=utf-8', html)
                return
            if path in ('/bg.png', '/bg.jpg'):
                if BG_IMAGE.exists():
                    self._send(200, 'image/jpeg', BG_IMAGE.read_bytes())
                else:
                    self._send(404, 'text/plain; charset=utf-8', 'no bg')
                return

            # ---- Embedded in-process GM Suite (/gm/*) ----
            if path in ('/gm', '/gm/'):
                if not self._same_host():
                    self._send(403, 'text/plain; charset=utf-8', 'forbidden')
                    return
                try:
                    app = embedded_gm.get(wait_seconds=0.15)
                    html = (HERE / 'gm_panel.html').read_text(encoding='utf-8')
                    html = html.replace('__GM_TOKEN__', app.token)
                    html = html.replace('src="/gm_ui.js"', 'src="/gm/gm_ui.js"')
                    html = html.replace('</head>', GM_EMBED_CSS + '</head>', 1)
                    self._send(200, 'text/html; charset=utf-8', html, {'X-Frame-Options': 'SAMEORIGIN'})
                except Exception as exc:
                    safe_exc = str(exc).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                    wait_html = (
                        '<!doctype html><meta charset="utf-8"><style>'
                        'body{background:#090e15;color:#edf2f8;font-family:"Microsoft YaHei UI",sans-serif;'
                        'display:grid;place-items:center;height:100vh;margin:0}'
                        '.box{max-width:460px;text-align:center;padding:30px 26px;border-radius:14px;'
                        'background:rgba(14,22,33,.9);border:1px solid rgba(216,177,100,.28)}'
                        'h3{font-family:"STKaiti","KaiTi",serif;color:#f3dca4;font-size:22px;letter-spacing:3px;margin:0 0 10px}'
                        'p{font-size:13px;color:#dfb86a;line-height:1.8;margin:0 0 8px}'
                        'small{font-size:11px;color:#8fa1b5}</style><body><div class="box">'
                        '<h3>GM 百宝箱初始化中</h3>'
                        f'<p>{safe_exc}</p><small>加载完成后会自动显示完整 GM 界面，无需刷新</small>'
                        '<script>setTimeout(()=>location.reload(),1500)</script></div></body>'
                    )
                    self._send(200, 'text/html; charset=utf-8', wait_html, {'X-Frame-Options': 'SAMEORIGIN'})
                return
            if path == '/gm/gm_ui.js':
                if not self._same_host():
                    self._send(403, 'text/plain; charset=utf-8', 'forbidden')
                    return
                js = (HERE / 'gm_ui.js').read_text(encoding='utf-8')
                js = js.replace('fetch(path,', "fetch(path.startsWith('/gm/')?path:'/gm'+path,", 1)
                self._send(200, 'text/javascript; charset=utf-8', js)
                return
            if path in ('/gm/api/state', '/gm/api/catalog'):
                try:
                    app = embedded_gm.get(wait_seconds=4.0)
                    if not self._check_gm_token(app):
                        self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                        return
                    if path == '/gm/api/state':
                        data = app.state(params.get('actor', [''])[0] or None)
                    else:
                        page = int(params.get('page', ['0'])[0])
                        if not 0 <= page <= 10000:
                            raise ValueError('页码无效')
                        data = app.find_items(
                            params.get('q', [''])[0][:128],
                            params.get('kind', [''])[0],
                            page,
                            params.get('support', [''])[0],
                        )
                    self._send(200, 'application/json; charset=utf-8', json.dumps(data, ensure_ascii=False))
                except (ValueError, OSError, sqlite3.Error, RuntimeError) as err:
                    self._send(400, 'application/json; charset=utf-8', json.dumps({'error': str(err)}, ensure_ascii=False))
                return

            # ---- Embedded Dungeon Portal Proxy (/portal/*) ----
            if path == '/portal/probe':
                if not self._same_host():
                    self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                    return
                self._send(200, 'application/json; charset=utf-8', json.dumps(portal_proxy.probe(), ensure_ascii=False))
                return
            if path in ('/portal', '/portal/'):
                if not self._same_host():
                    self._send(403, 'text/plain; charset=utf-8', 'forbidden')
                    return
                try:
                    html, csp = portal_proxy.fetch_page()
                    extra = {'X-Frame-Options': 'SAMEORIGIN'}
                    if csp:
                        extra['Content-Security-Policy'] = csp
                    self._send(200, 'text/html; charset=utf-8', html, extra)
                except Exception as exc:
                    safe_reason = str(exc).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
                    self._send(
                        200,
                        'text/html; charset=utf-8',
                        PORTAL_STANDBY_HTML.replace('__REASON__', safe_reason),
                        {'X-Frame-Options': 'SAMEORIGIN'},
                    )
                return

            # ---- Console APIs ----
            if path == '/api/status':
                if not self._check_token():
                    self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                    return
                self._send(200, 'application/json; charset=utf-8', json.dumps(_collect_status(embedded_gm, portal_proxy), ensure_ascii=False))
                return
            if path == '/api/saves':
                if not self._check_token():
                    self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                    return
                payload = {'roles': _all_roles_summary(), 'backups': _list_backups()}
                self._send(200, 'application/json; charset=utf-8', json.dumps(payload, ensure_ascii=False))
                return
            if path == '/api/logs':
                if not self._check_token():
                    self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                    return
                kind = params.get('kind', ['session'])[0]
                q = params.get('q', [''])[0]
                errors_only = params.get('errors_only', ['0'])[0] == '1'
                self._send(200, 'application/json; charset=utf-8', json.dumps(_read_logs(kind, q, errors_only), ensure_ascii=False))
                return

            self._send(404, 'text/plain; charset=utf-8', 'not found')

        def do_POST(self):
            parsed = urlsplit(self.path)
            path = parsed.path
            length = int(self.headers.get('Content-Length', '0') or '0')
            if length > 65536:
                self._send(400, 'application/json; charset=utf-8', '{"error":"payload too large"}')
                return
            raw = self.rfile.read(length) if length else b'{}'

            # ---- Proxied Dungeon Portal POST (/portal/api/*) ----
            if path in ('/portal/api/state', '/portal/api/command'):
                if not self._same_host():
                    self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                    return
                status, body = portal_proxy.forward_api(path[len('/portal'):], raw, self.headers.get('X-CSRF-Token', ''))
                self._send(status, 'application/json; charset=utf-8', body)
                return

            # ---- Embedded GM POST (/gm/api/*) ----
            if path in ('/gm/api/command', '/gm/api/cancel', '/gm/api/shutdown'):
                try:
                    app = embedded_gm.get(wait_seconds=4.0)
                    if not self._check_gm_token(app):
                        self._send(403, 'application/json; charset=utf-8', '{"error":"请求校验失败"}')
                        return
                    data = json.loads(raw.decode('utf-8')) if raw else {}
                    if path == '/gm/api/command':
                        from gm_core import validate_command, resolve_mentor, WALLET_LIMITS
                        from offline_owner_lock import offline_lock
                        if type(data) is not dict or set(data) != {'actor_id', 'command', 'request_id'}:
                            raise ValueError('命令字段无效')
                        role = app.role(data['actor_id'])
                        if role is None:
                            raise ValueError('角色不存在')
                        validate_command(data['command'], app.catalog.policies)
                        mentor = data['command']['action'] == 'set_mentor'
                        yunshu = data['command']['action'] == 'cloud_city_exchange'
                        zongxiang = data['command']['action'] == 'open_zongxiang'
                        if mentor:
                            resolve_mentor(app.roles(), role['actor_id'], data['command'])
                        if mentor or yunshu or zongxiang or (data['command']['action'] == 'wallet' and data['command']['currency'] in WALLET_LIMITS):
                            with offline_lock(HERE) as free:
                                if not free:
                                    active = app.bus.active_actor()
                                    bridge = app.bus.read_snapshot(active) if active else None
                                    if zongxiang and (not bridge or bridge.get('gm_version', 0) < 12):
                                        raise ValueError('请载入新版在线 GM 或退出游戏后开启粽飘香礼盒。')
                                    if yunshu and (not bridge or bridge.get('gm_version', 0) < 11):
                                        raise ValueError('请载入新版在线 GM 或退出游戏后兑换时光·云舒。')
                                    if mentor and (not bridge or bridge.get('gm_version', 0) < 10):
                                        raise ValueError('登记师父需要 LiveGM v10，请等待新版角色上线或退出游戏后登记')
                                    if bridge is None or bridge.get('gm_version', 0) < 4:
                                        raise ValueError('新货币需下次正常启动游戏后载入GM v4')
                        req_id = app.bus.submit(role['actor_id'], data['command'], data['request_id'])
                        self._send(200, 'application/json; charset=utf-8', json.dumps({'id': req_id, 'message': '已提交，请查看操作记录确认执行结果'}, ensure_ascii=False))
                    elif path == '/gm/api/cancel':
                        from offline_owner_lock import offline_lock
                        req_id = data.get('request_id', '')
                        with offline_lock(HERE) as free:
                            if not free:
                                raise ValueError('游戏运行时不能取消，请先退出游戏')
                            row = app.bus.get(req_id)
                            if row:
                                role = app.role(row['actor'])
                                if role and req_id in app.mall_for(role).store.state.gm_history:
                                    raise ValueError('该操作已经开始提交，不能取消')
                            app.bus.finish(req_id, 'cancelled', {'message': '已取消等待中的操作'})
                        self._send(200, 'application/json; charset=utf-8', json.dumps({'message': '已取消，已执行操作不会撤回'}, ensure_ascii=False))
                    else:
                        self._send(200, 'application/json; charset=utf-8', json.dumps({'message': '内置 GM 随总控台运行，无需单独关闭'}, ensure_ascii=False))
                except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, RuntimeError) as err:
                    self._send(400, 'application/json; charset=utf-8', json.dumps({'error': str(err)}, ensure_ascii=False))
                return

            # ---- Console POST APIs ----
            if not self._check_token():
                self._send(403, 'application/json; charset=utf-8', '{"error":"forbidden"}')
                return
            try:
                body = json.loads(raw.decode('utf-8')) if raw else {}
            except Exception:
                body = {}
            if path == '/api/shutdown':
                self._send(200, 'application/json; charset=utf-8', '{"ok":true,"message":"总控台已关闭"}')
                shutdown_cb()
                return
            if path == '/api/action':
                try:
                    act = body.get('action', '')
                    if act == 'restart_console':
                        def _respawn():
                            time.sleep(0.35)
                            try:
                                STATE_FILE.unlink(missing_ok=True)
                            except Exception:
                                pass
                            creation = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | CREATE_NO_WINDOW
                            subprocess.Popen(
                                [sys.executable, '-B', str(Path(__file__).resolve())],
                                cwd=str(HERE),
                                stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=creation,
                            )
                            shutdown_cb()
                        self._send(200, 'application/json; charset=utf-8', json.dumps({'ok': True, 'message': '正在重启控制台，稍后自动刷新…'}, ensure_ascii=False))
                        threading.Thread(target=_respawn, daemon=True).start()
                        return
                    res = _perform_action(act, body, embedded_gm)
                    self._send(200, 'application/json; charset=utf-8', json.dumps(dict(ok=True, **res), ensure_ascii=False))
                except Exception as err:
                    self._send(400, 'application/json; charset=utf-8', json.dumps({'ok': False, 'error': str(err)}, ensure_ascii=False))
                return
            self._send(404, 'application/json; charset=utf-8', '{"error":"not found"}')

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()

    if _try_reuse_existing(args.open):
        return

    token = secrets.token_hex(16)
    port = _pick_port()
    embedded_gm = EmbeddedGM()
    embedded_gm.start_async()
    portal_proxy = PortalProxy()

    httpd_holder = []

    def shutdown_cb():
        embedded_gm.stop()
        if httpd_holder:
            threading.Thread(target=httpd_holder[0].shutdown, daemon=True).start()

    handler = build_handler(token, embedded_gm, portal_proxy, shutdown_cb)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), handler)
    httpd.daemon_threads = True
    httpd_holder.append(httpd)
    actual_port = httpd.server_address[1]
    url = f'http://127.0.0.1:{actual_port}/'
    STATE_FILE.write_text(
        json.dumps({'pid': os.getpid(), 'port': actual_port, 'url': url, 'integrated_v2': True, 'script_sha': _script_sha()}),
        encoding='utf-8',
    )
    if args.open:
        _open_desktop_window(url)
    release_updater.start_background_check()
    try:
        httpd.serve_forever(poll_interval=0.4)
    finally:
        embedded_gm.stop()
        httpd.server_close()
        try:
            STATE_FILE.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == '__main__':
    main()
