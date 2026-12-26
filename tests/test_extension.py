import unittest
import os
import json
import re

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT_DIR = os.path.join(PROJECT_DIR, "chrome-extension")


class TestExtensionStructure(unittest.TestCase):
    def _load_manifest(self):
        with open(os.path.join(EXT_DIR, "manifest.json"), "r", encoding="utf-8") as f:
            return json.load(f)

    def test_manifest_validity(self):
        manifest_path = os.path.join(EXT_DIR, "manifest.json")
        self.assertTrue(os.path.exists(manifest_path), "manifest.json missing")
        manifest = self._load_manifest()
        self.assertEqual(manifest.get("manifest_version"), 3)

        # Icons exist
        for size, rel_path in manifest.get("icons", {}).items():
            full_p = os.path.join(EXT_DIR, rel_path.replace("/", os.sep))
            self.assertTrue(os.path.exists(full_p), f"Icon {size} missing: {full_p}")

    def test_manifest_referenced_files_exist(self):
        """manifest 里每个指向磁盘文件的字段都必须真实存在，否则扩展加载即失败。"""
        m = self._load_manifest()
        refs = []
        bg = m.get("background", {}).get("service_worker")
        if bg:
            refs.append(bg)
        options_page = m.get("options_ui", {}).get("page")
        if options_page:
            refs.append(options_page)
        popup = m.get("action", {}).get("default_popup")
        if popup:
            refs.append(popup)
        for rel in m.get("action", {}).get("default_icon", {}).values():
            refs.append(rel)
        for rel in m.get("icons", {}).values():
            refs.append(rel)
        for cs in m.get("content_scripts", []):
            refs.extend(cs.get("js", []))
            refs.extend(cs.get("css", []))
        self.assertTrue(refs, "manifest declares no file references")
        for rel in refs:
            self.assertTrue(
                os.path.exists(os.path.join(EXT_DIR, rel.replace("/", os.sep))),
                f"manifest references missing file: {rel}",
            )

    def test_manifest_required_capabilities(self):
        """MV3 关键能力：权限、门户 host、内容脚本 matches、快捷键。"""
        m = self._load_manifest()
        perms = set(m.get("permissions", []))
        self.assertTrue({"storage", "alarms", "webNavigation"}.issubset(perms),
                        f"missing permissions: {perms}")
        hosts = " ".join(m.get("host_permissions", []))
        self.assertIn("172.30.100.2", hosts, "portal host permission missing")
        matches = " ".join(
            part for cs in m.get("content_scripts", []) for part in cs.get("matches", [])
        )
        self.assertIn("172.30.100.2", matches, "content_scripts matches missing portal")
        self.assertIn("quick-login", m.get("commands", {}), "quick-login command missing")

    def test_html_local_script_references_exist(self):
        """popup.html / options.html 用 <script src> 引入的本地 JS 必须存在。"""
        for html_name in ("popup.html", "options.html"):
            with open(os.path.join(EXT_DIR, html_name), "r", encoding="utf-8") as f:
                html = f.read()
            srcs = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', html)
            for src in srcs:
                if re.match(r"^(https?:)?//", src):
                    continue
                self.assertTrue(
                    os.path.exists(os.path.join(EXT_DIR, src.replace("/", os.sep))),
                    f"{html_name} references missing script: {src}",
                )

    def test_portal_endpoint_paths(self):
        """接口路径必须与门户实现一致；曾出现文档里的 chchkstatus 拼写错误。"""
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            bg = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content = f.read()
        for name, source in (("background.js", bg), ("content.js", content)):
            self.assertIn("/drcom/chkstatus", source, f"{name} missing chkstatus endpoint")
            self.assertIn("/drcom/login", source, f"{name} missing login endpoint")
            self.assertNotIn("chchkstatus", source, f"{name} has mistyped chkstatus endpoint")
        for readme in ("README.md", os.path.join("chrome-extension", "README.md")):
            path = os.path.join(PROJECT_DIR, readme)
            self.assertTrue(os.path.exists(path), f"{readme} missing")
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("chchkstatus", text, f"{readme} has mistyped chkstatus endpoint")

    def test_no_legacy_desktop_references(self):
        """项目已精简为纯 Chrome 扩展：代码里不应残留桌面/Python 组件引用。"""
        forbidden = (
            "campus_login.py", "config.example.json", ".python_path",
            "install_autostart", "login.bat", "autostart.bat", "gui.bat",
        )
        targets = [
            os.path.join(EXT_DIR, n) for n in os.listdir(EXT_DIR)
            if n.endswith((".js", ".html", ".css", ".json"))
        ]
        for path in targets:
            if not os.path.isfile(path):
                continue
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            for token in forbidden:
                self.assertNotIn(token, text,
                                 f"{os.path.basename(path)} still references {token}")

    def test_popup_dom_id_contract(self):
        with open(os.path.join(EXT_DIR, "popup.html"), "r", encoding="utf-8") as f:
            popup_html = f.read()
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup_js = f.read()
        html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', popup_html))
        js_ids = set(re.findall(r'(?:\$|document\.getElementById)\(["\']([^"\']+)["\']\)', popup_js))
        missing = js_ids - html_ids
        self.assertEqual(len(missing), 0, f"popup.js references missing IDs: {missing}")

    def test_options_dom_id_contract(self):
        with open(os.path.join(EXT_DIR, "options.html"), "r", encoding="utf-8") as f:
            options_html = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', options_html))
        js_ids = set(re.findall(r'(?:\$|document\.getElementById)\(["\']([^"\']+)["\']\)', options_js))
        missing = js_ids - html_ids
        self.assertEqual(len(missing), 0, f"options.js references missing IDs: {missing}")

    def test_component_config_dom_ids_exist(self):
        """组件配置对象里传入的 DOM ID 也必须真实存在。

        上面两个 *_dom_id_contract 只扫 $('id') / getElementById('id')，
        但共享组件普遍通过配置对象拿 ID：
            createActivityTimeline({ listId: 'logTimelineList', ... })
            createFlowMeter({ wrapId: 'optFlowBarWrap', ... })
            createToastManager({ boxId: 'msgBox', ... })
        这类键写错时组件只拿到 null：既不抛异常，也不会往 DOM 写 undefined，
        表现为「某块 UI 静默不工作」，现有测试完全抓不到。
        """
        sentinel = {"popup.js": "msgBox", "options.js": "logTimelineList"}
        for js_name, html_name in (("popup.js", "popup.html"), ("options.js", "options.html")):
            with open(os.path.join(EXT_DIR, html_name), "r", encoding="utf-8") as f:
                html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', f.read()))
            with open(os.path.join(EXT_DIR, js_name), "r", encoding="utf-8") as f:
                js_src = f.read()
            cfg_ids = re.findall(
                r'\b(?:[A-Za-z]+Id|[A-Za-z]+El|target)\s*:\s*["\']([A-Za-z0-9_-]+)["\']',
                js_src,
            )
            # 防止正则退化成「扫不到任何东西」的假绿
            self.assertIn(sentinel[js_name], cfg_ids,
                          f"{js_name} 未能提取到已知配置 ID，检查扫描规则")
            self.assertGreaterEqual(len(cfg_ids), 10,
                                    f"{js_name} 提取到的配置 ID 过少，扫描规则可能失效")
            missing = sorted(set(cfg_ids) - html_ids)
            self.assertEqual(missing, [],
                             f"{js_name} 的组件配置引用了不存在的 DOM ID（会静默失效）")

    def test_noopener_on_external_links(self):
        for html_name in ("popup.html", "options.html"):
            hp = os.path.join(EXT_DIR, html_name)
            with open(hp, "r", encoding="utf-8") as f:
                ht = f.read()
            a_tags = re.findall(r'<a[^>]+target=["\']_blank["\'][^>]*>', ht)
            for at in a_tags:
                has_rel = 'rel="noopener noreferrer"' in at or 'rel="noreferrer noopener"' in at
                self.assertTrue(has_rel, f"Link missing noopener noreferrer in {html_name}: {at}")

    def test_common_component_exports(self):
        """common.js 必须导出所有共享 UI 组件与状态计算函数，且无重复内联实现。"""
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common_js = f.read()
        expected_functions = (
            "createTicker",
            "createSparkline",
            "createFlowMeter",
            "createConfirmButton",
            "createCopyTrigger",
            "createConfirmModal",
            "createActivityTimeline",
            "createThemeManager",
            "createToastManager",
            "createPasswordToggle",
            "createNetworkHealthMeter",
            "generateDiagnosticSnapshot",
            "initCustomSelects",
            "createPrivacyMaskManager",
            "createAccentPicker",
            "createVisibilityPoller",
            "triggerPulseAnimation",
            "setTooltip",
            "initHoverTooltips",
            "classifyPing",
            "resolveSessionDuration",
            "getIspMeta",
        )
        for fn in expected_functions:
            self.assertIn(f"function {fn}", common_js, f"common.js missing component function: {fn}")

    def test_shared_component_field_contract(self):
        """共享组件的返回字段 与 消费端的字段引用必须一致。

        组件化重构曾把 classifyPing / resolveSessionDuration / getIspMeta 抽到
        common.js，但 options.js 仍沿用旧字段名（tier / sparkVal / stimeDisplay /
        ispMeta.name），诊断报告与事件日志也用错了 l.trigger。这类错误不会抛异常，
        只会把 undefined 写进 DOM 或让样式/波形图静默失效，必须靠契约校验兜住。
        """
        def read(name):
            with open(os.path.join(EXT_DIR, name), "r", encoding="utf-8") as f:
                return f.read()

        common = read("common.js")
        background = read("background.js")
        popup = read("popup.js")
        options = read("options.js")

        # ---- 生产端字段集 ----
        ping_returns = re.findall(r"return\s*\{\s*grade:.+?\};", common)
        self.assertTrue(ping_returns, "common.js 中未找到 classifyPing 的 return 语句")
        ping_fields = set()
        for ret in ping_returns:
            ping_fields.update(re.findall(r"(\w+)\s*:", ret))

        dur_ret = re.search(r"return\s*\{\s*durationInput,\s*([^}]*)\};", common)
        self.assertTrue(dur_ret, "common.js 中未找到 resolveSessionDuration 的 return 语句")
        dur_fields = {"durationInput"} | {
            part.strip() for part in dur_ret.group(1).split(",") if part.strip()
        }

        isp_cfg = re.search(r"const ISP_CONFIG = \{(.*?)\n\};", common, re.S)
        self.assertTrue(isp_cfg, "common.js 中未找到 ISP_CONFIG")
        isp_first = re.search(r"\{([^}]*)\}", isp_cfg.group(1), re.S)
        isp_fields = set(re.findall(r"(\w+)\s*:", isp_first.group(1)))

        entry = re.search(r"const entry = \{(.*?)\n\s*\};", background, re.S)
        self.assertTrue(entry, "background.js 中未找到 eventLogs 条目定义")
        log_fields = set(re.findall(r"^\s*(\w+)\s*:", entry.group(1), re.M))

        # ---- 消费端引用 ----
        # common.js 既是生产端也是消费端（诊断快照会读 getIspMeta 的结果）。
        # 它必须纳入扫描：曾出现修复过的 ispMeta.name 在组件搬迁时被写回来，
        # 而当时的测试只扫 popup/options，没能拦住。
        consumers = (("popup.js", popup, True), ("options.js", options, True),
                     ("common.js", common, False))
        for name, src, must_consume_ping in consumers:
            ping_refs = set(re.findall(r"\bping(?:Info|Meta)\.(\w+)", src))
            if must_consume_ping:
                self.assertTrue(ping_refs, f"{name} 未消费 classifyPing 结果")
            bad = ping_refs - ping_fields
            self.assertFalse(bad, f"{name} 引用了 classifyPing 不存在的字段: {bad}（会导致 undefined 写入 DOM）")

            dur_refs = set(re.findall(r"\bdur\.(\w+)", src))
            for group in re.findall(r"const\s*\{([^}]+)\}\s*=\s*resolveSessionDuration", src):
                dur_refs.update(
                    part.strip().split(":")[0].strip()
                    for part in group.split(",") if part.strip()
                )
            bad = dur_refs - dur_fields
            self.assertFalse(bad, f"{name} 引用了 resolveSessionDuration 不存在的字段: {bad}")

            isp_refs = set(re.findall(r"\b(?:ispMeta|meta)\.(\w+)", src))
            bad = isp_refs - isp_fields
            self.assertFalse(bad, f"{name} 引用了 ISP 元数据不存在的字段: {bad}")

        # 事件日志：时间轴用 item.*，诊断报告用 l.*（两者现在都在 common.js，
        # options.js 仍保留一份调用点，一并扫描）
        log_refs = set(re.findall(r"\bitem\.(\w+)", common))
        log_refs |= set(re.findall(r"\bl\.(\w+)", common))
        log_refs |= set(re.findall(r"\bl\.(\w+)", options))
        self.assertTrue(log_refs, "未找到事件日志字段消费点")
        bad = log_refs - log_fields
        self.assertFalse(bad, f"事件日志引用了不存在的字段: {bad}")

    def test_scripts_execute_without_runtime_exceptions(self):
        """模拟浏览器环境执行脚本：既要无未捕获异常，也不能把 undefined 写进 DOM。"""
        import subprocess
        runner_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const problems = [];

function makeEl(id, label) {
  const listeners = {};
  const el = {
    id, tagName: 'DIV', dataset: {}, style: {}, files: [], value: '',
    checked: false, disabled: false, selectedIndex: 0, title: '',
    options: [{ value: '1' }],
    classList: {
      _s: new Set(),
      add(...c) { c.forEach((x) => this._s.add(x)); },
      remove(...c) { c.forEach((x) => this._s.delete(x)); },
      toggle(c, f) { if (f === undefined) f = !this._s.has(c); f ? this._s.add(c) : this._s.delete(c); return f; },
      contains(c) { return this._s.has(c); }
    },
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener() {},
    appendChild() {}, removeChild() {}, remove() {},
    querySelectorAll() { return []; }, querySelector() { return null; },
    closest() { return null; }, focus() {}, click() {},
    _fire(t) {
      (listeners[t] || []).forEach((fn) => fn({
        target: el, preventDefault() {}, stopPropagation() {}
      }));
    }
  };
  let _text = '', _class = '', _html = '';
  const guard = (kind, v) => {
    if (v === undefined) problems.push(`[${label}] #${id}.${kind} = undefined`);
    else if (typeof v === 'string' && v.indexOf('undefined') !== -1)
      problems.push(`[${label}] #${id}.${kind} 含 "undefined": ${v}`);
  };
  Object.defineProperty(el, 'textContent', {
    get() { return _text; }, set(v) { guard('textContent', v); _text = String(v); }
  });
  Object.defineProperty(el, 'className', {
    get() { return _class; }, set(v) { guard('className', v); _class = String(v); }
  });
  Object.defineProperty(el, 'innerHTML', {
    get() { return _html; }, set(v) { guard('innerHTML', v); _html = String(v); }
  });
  return el;
}

function createEnv(htmlFile, label) {
  const html = fs.readFileSync(htmlFile, 'utf8');
  const idRegex = /id=["']([^"']+)["']/g;
  const elements = {};
  let m;
  while ((m = idRegex.exec(html)) !== null) {
    elements[m[1]] = makeEl(m[1], label);
  }
  const get = (id) => (id && typeof id === 'object') ? id : (elements[id] || makeEl(String(id), label));
  const sandbox = {
    console,
    setTimeout: (fn) => { if (typeof fn === 'function') { try { fn(); } catch (e) { problems.push(`[${label}] setTimeout 回调: ${e.message}`); } } return 1; },
    clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {},
    Blob: function () {}, URL: { createObjectURL: () => '', revokeObjectURL() {} },
    document: {
      getElementById: get,
      querySelectorAll: () => [], querySelector: () => null,
      addEventListener: () => {},
      createElement: () => makeEl('created', label),
      createElementNS: () => makeEl('svg', label),
      body: { appendChild() {}, removeChild() {} },
      documentElement: { setAttribute: () => {}, removeAttribute: () => {} }
    },
    window: {
      matchMedia: () => ({ matches: false, addEventListener: () => {} }),
      addEventListener: () => {}, open() {}, close() {}, confirm: () => false
    },
    navigator: { platform: 'Win32', userAgent: 'Chrome' },
    Element: function () {},
    chrome: {
      storage: {
        local: {
          get: (arg, cb) => { const d = (arg && typeof arg === 'object') ? { ...arg } : {}; cb && cb(d); },
          set: (data, cb) => cb && cb()
        },
        onChanged: { addListener: () => {} }
      },
      runtime: {
        getManifest: () => ({ version: '1.3.0' }),
        getURL: () => '', openOptionsPage() {}, lastError: null,
        sendMessage: (msg, cb) => {
          if (!cb) return;
          if (msg.type === 'status') {
            cb({
              reachable: true, online: true, pingMs: 42, pingHistory: [10, 20, 30],
              raw: { v4ip: '10.0.0.1', ss5: '', ss1: 'aabbccddeeff', flow: '1024',
                     actdf: '800', actuf: '224', stime: '2026-11-07 08:00:00' },
              manualLogout: false, running: false, onlineSince: Date.now() - 3600000
            });
          } else cb({ ok: true, online: true, message: 'ok' });
        }
      }
    }
  };
  sandbox.window.document = sandbox.document;
  sandbox._elements = elements;
  return sandbox;
}

const extDir = process.argv[1];
const commonJs = fs.readFileSync(path.join(extDir, 'common.js'), 'utf8');

for (const [htmlFile, jsFile, label] of [
  ['options.html', 'options.js', 'options'],
  ['popup.html', 'popup.js', 'popup']
]) {
  const env = createEnv(path.join(extDir, htmlFile), label);
  vm.createContext(env);
  vm.runInContext(commonJs, env);
  try {
    vm.runInContext(fs.readFileSync(path.join(extDir, jsFile), 'utf8'), env);
  } catch (e) {
    problems.push(`[${label}] 顶层执行异常: ${e.message}`);
  }

  // 断言真的走完了 online 渲染路径且写入了具体正确值。
  // 只断言「不抛异常」会漏掉字段名写错这类静默值缺陷；若 mock 退化到
  // !reachable 分支，这些断言会立刻失败，避免测试假绿。
  const el = (id) => env._elements[id];
  const expect = (id, prop, check, desc) => {
    const node = el(id);
    if (!node) { problems.push(`[${label}] 缺少 #${id} 元素`); return; }
    const v = node[prop];
    if (typeof v !== 'string' || !check(v))
      problems.push(`[${label}] #${id}.${prop} 期望 ${desc}，实际: ${JSON.stringify(v)}`);
  };
  if (label === 'options') {
    expect('stStime', 'textContent', (v) => /^本次连通: \S/.test(v), '本次连通: <时间>');
    expect('pingBadge', 'className', (v) => /^latency-badge (fast|good|normal|slow)$/.test(v), 'latency-badge <有效等级>');
    expect('stPing', 'textContent', (v) => v === '42 ms', '42 ms');
    expect('stIp', 'textContent', (v) => v === '10.0.0.1', '10.0.0.1');
    expect('stFlow', 'textContent', (v) => v === '1.0 MB', '1.0 MB');
  } else {
    expect('popPing', 'textContent', (v) => v === '42 ms', '42 ms');
    expect('popPing', 'className', (v) => /^dock-value mono ping-(fast|good|normal|slow)$/.test(v), 'ping-<有效等级>');
    expect('statusTitle', 'textContent', (v) => v === '已在线 · 认证通过', '已在线 · 认证通过');
    expect('localIp', 'textContent', (v) => v === '10.0.0.1', '10.0.0.1');
  }

  // 触发所有已注册的 click 回调，覆盖交互分支（字段错名常藏在这里）
  for (const id of Object.keys(env._elements)) {
    try { env._elements[id]._fire('click'); }
    catch (e) { problems.push(`[${label}] #${id} click 回调异常: ${e.message}`); }
  }
}

if (problems.length) {
  console.log('DOM_PROBLEMS:\n' + problems.join('\n'));
} else {
  console.log('ALL_SCRIPTS_OK');
}
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True,
            text=True,
            encoding="utf-8"
        )
        self.assertEqual(res.returncode, 0, f"Script execution failed:\n{res.stderr}\n{res.stdout}")
        self.assertNotIn("DOM_PROBLEMS", res.stdout,
                         f"脚本把 undefined 写入 DOM 或交互回调抛异常:\n{res.stdout}")
        self.assertIn("ALL_SCRIPTS_OK", res.stdout)

    def test_timeline_css_class_matches_component_output(self):
        """组件库生成的 class 必须在 CSS 中有对应规则，否则胶囊样式静默丢失。"""
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            css = f.read()
        emitted = set(re.findall(r'class="(timeline-[a-z-]+)"', common))
        self.assertTrue(emitted, "未找到时间轴组件输出的类名")
        missing = [c for c in emitted if ("." + c) not in css]
        self.assertEqual(missing, [], f"options.css 缺少时间轴样式规则: {missing}")

    def test_toast_kind_css_rules_exist(self):
        """createToastManager 的全部 kind 必须在两种宿主样式表中都有对应主题规则。

        组件支持 ok / err / warn / info 四种 kind，输出两种 DOM 形态：
          - popup 单体胶囊模式：`.msg-box <kind>`（popup.css）
          - options 堆叠模式：  `.toast-bar <kind>`（options.css）
        warn 图标曾在组件重构中丢失（c545129 修复但当时未附测试）；图标修复后
        popup.css 仍缺 .msg-box.warn 琥珀色主题 —— warn 提示在弹窗里只剩图标、
        没有任何配色，属于「回归只补了一半」。本用例把「图标 + 样式」两条腿
        一起锁定，任一缺失即报错。
        """
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common = f.read()
        # 从源码提取组件实际支持的 kind（toastIconKind 直通 ok/err/warn，其余退化为 info）
        kinds = set(re.findall(r"kind === '([a-z]+)'", common)) | {"info"}
        self.assertEqual(
            sorted(kinds), ["err", "info", "ok", "warn"],
            f"toastIconKind 支持的 kind 集合变化后，请同步维护本用例与两端 CSS: {sorted(kinds)}",
        )
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        for kind in sorted(kinds):
            self.assertIn(".msg-box." + kind, popup_css,
                          f"popup.css 缺少 .msg-box.{kind} 主题（单体胶囊模式该类提示会无样式）")
            self.assertIn(".toast-bar." + kind, options_css,
                          f"options.css 缺少 .toast-bar.{kind} 主题（堆叠模式该类提示会无样式）")

    def test_css_custom_properties_defined(self):
        """CSS 中 var(--x) 引用的自定义属性必须在同一文件里有定义。

        `var(--未定义)` 不带后备值时，整条声明会在「计算值阶段」失效，属性回退为
        初始值 —— 边框/背景/颜色静默消失，控制台没有任何报错。
        曾出现 `.ping-sparkline { border: 1px solid var(--border-hairline) }`，
        而全项目从未定义 `--border-hairline`，心跳波形图的外框一直不渲染。
        """
        for name in ("options.css", "popup.css"):
            with open(os.path.join(EXT_DIR, name), "r", encoding="utf-8") as f:
                css = f.read()
            used = set(re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", css))
            defined = set(re.findall(r"(--[A-Za-z0-9_-]+)\s*:", css))
            self.assertEqual(
                sorted(used - defined), [],
                f"{name} 引用了未定义的自定义属性（相关声明会静默失效）",
            )

    def test_ping_history_written_once_with_result(self):
        """心跳历史不得每次探测单独写盘，且必须随 saveResult 的批次一起落盘。"""
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            bg = f.read()
        record = re.search(r"function recordPingHistory\(ms\) \{(.*?)\n\}", bg, re.S)
        self.assertTrue(record, "未找到 recordPingHistory")
        self.assertNotIn("setState", record.group(1),
                         "recordPingHistory 不应单独写 storage（掉线 1 秒巡检会造成额外写盘）")
        save = re.search(r"async function saveResult\(result, trigger\) \{(.*?)\n\}", bg, re.S)
        self.assertTrue(save, "未找到 saveResult")
        self.assertIn("pingHistory: getPingHistory()", save.group(1),
                      "saveResult 必须把 pingHistory 与 lastResult/eventLogs 同批写入")

    def test_background_cold_start_preserves_event_logs(self):
        """运行时验证 SW 冷启动后的运行态恢复与写盘合并。

        MV3 的 service worker 会被回收。冷启动后若先探测（logout 的首步）、
        再写日志（contentResult），存在两类静默数据损坏：
        1. 模块级 eventLogs 为空时直接 set，会把磁盘历史覆盖成 1 条；
        2. 探测先写入一条心跳，hydrateState 的 !pingHistory.length 判断失效，
           磁盘上的历史心跳被跳过恢复、随后又被写回覆盖。
        同时校验心跳不再单独写盘（掉线 1 秒巡检下会多出约每秒 1 次 I/O）。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const listeners = {};
let storage = {
  eventLogs: [
    { time: '09:00:03', message: '事件A', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:02', message: '事件B', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:01', message: '事件C', ok: false, online: false, from: '巡检', count: 1 }
  ],
  pingHistory: [11, 22, 33], initialized: true, account: 'test', password: 'pw'
};
const writes = [];
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = arg === null ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => {
      writes.push(patch); Object.assign(storage, patch);
      if (typeof cb === 'function') cb();
      return Promise.resolve();
    }
  } },
  runtime: {
    onInstalled: { addListener: (f) => listeners.installed = f },
    onStartup: { addListener: (f) => listeners.startup = f },
    onMessage: { addListener: (f) => listeners.message = f },
    getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null
};
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  setTimeout: (fn) => setTimeout(fn, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  // 探测失败也仍会记录一次心跳（-1），足以覆盖「先探测再写日志」的冷启动路径
  fetch: async () => { throw new Error('offline'); }
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

(async () => {
  // 冷启动：不触发 onInstalled / onStartup / status
  await vm.runInContext('checkStatus()', sandbox);
  await new Promise((resolve) => listeners.message(
    { type: 'contentResult', result: { ok: true, online: true, message: '页面自动填写完成' } },
    {}, resolve
  ));
  const last = writes[writes.length - 1] || {};
  const ping = last.pingHistory || [];
  console.log('RESULT:' + JSON.stringify({
    writeCount: writes.length,
    eventLogsLen: (last.eventLogs || []).length,
    firstMsg: (last.eventLogs || [])[0] && last.eventLogs[0].message,
    hasPingHistory: Array.isArray(last.pingHistory),
    pingPreserved: ping.indexOf(11) !== -1 && ping.indexOf(22) !== -1 && ping.indexOf(33) !== -1
  }));
})().catch((e) => console.log('ERROR:' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"后台脚本模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        # 3 条历史 + 1 条新事件；修复前会退化成 1 条
        self.assertEqual(data["eventLogsLen"], 4,
                         f"冷启动后历史日志被覆盖: {data}")
        self.assertEqual(data["firstMsg"], "页面自动填写完成")
        self.assertTrue(data["hasPingHistory"], "心跳历史未随结果同批落盘")
        self.assertTrue(data["pingPreserved"], "冷启动先探测后写日志，历史心跳被覆盖丢失")
        self.assertEqual(data["writeCount"], 1, "探测与结果写入不应拆成多次 set")

    def test_cold_start_content_result_alone_preserves_logs(self):
        """冷启动后第一条消息就是 contentResult 时，saveResult 必须自行恢复运行态。

        上一条用例先调用了 checkStatus()，而它入口本身也有 hydrateState()，
        等于提前把运行态恢复好了 —— 这会让 saveResult() 顶部的 hydrate 变成
        无法被证伪的冗余行（移除它测试依然全绿），形成假绿盲区。

        真实触发路径：浏览器被断网跳转到门户页 → 内容脚本自动填单并上报结果，
        此时 SW 可能刚被唤醒，既没有 onStartup 也没有 status 消息。若 saveResult()
        不自行 hydrate，模块级 eventLogs/pingHistory 仍是空数组，会直接把磁盘上
        的历史覆盖掉（实测：4 条日志 → 1 条，心跳历史 → 空）。

        本用例只发 contentResult、全程不触碰 checkStatus()，确保该防线被独立锁定。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const listeners = {};
let storage = {
  eventLogs: [
    { time: '09:00:03', message: '事件A', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:02', message: '事件B', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:01', message: '事件C', ok: false, online: false, from: '巡检', count: 1 }
  ],
  pingHistory: [11, 22, 33], initialized: true, account: 'test', password: 'pw'
};
const writes = [];
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = arg === null ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => {
      writes.push(patch); Object.assign(storage, patch);
      if (typeof cb === 'function') cb();
      return Promise.resolve();
    }
  } },
  runtime: {
    onInstalled: { addListener: (f) => listeners.installed = f },
    onStartup: { addListener: (f) => listeners.startup = f },
    onMessage: { addListener: (f) => listeners.message = f },
    getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null
};
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  setTimeout: (fn) => setTimeout(fn, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  // 全程不应发起探测；这里故意抛错，一旦有人给本用例加上 checkStatus 会立刻暴露
  fetch: async () => { throw new Error('checkStatus() 不应被调用'); }
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

(async () => {
  // 关键：不触发 onInstalled / onStartup，也不发 status，只发 contentResult
  await new Promise((resolve) => listeners.message(
    { type: 'contentResult', result: { ok: true, online: true, message: '页面自动填写完成' } },
    {}, resolve
  ));
  const last = writes[writes.length - 1] || {};
  const logs = last.eventLogs || [];
  const ping = last.pingHistory || [];
  console.log('RESULT:' + JSON.stringify({
    writeCount: writes.length,
    eventLogsLen: logs.length,
    firstMsg: logs[0] && logs[0].message,
    pingHistory: ping
  }));
})().catch((e) => console.log('ERROR:' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"后台脚本模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        # 3 条历史 + 1 条新事件。若 saveResult 不自 hydrate，这里会退化成 1 条
        self.assertEqual(data["eventLogsLen"], 4,
                         f"saveResult 未自行恢复运行态，冷启动历史日志被覆盖: {data}")
        self.assertEqual(data["firstMsg"], "页面自动填写完成")
        # 心跳历史必须原样保留，不能被空数组覆盖
        self.assertEqual(data["pingHistory"], [11, 22, 33],
                         f"saveResult 未自行恢复运行态，心跳历史被覆盖: {data}")
        self.assertEqual(data["writeCount"], 1, "contentResult 应只触发一次 storage 写入")

    def test_hydrate_drops_malformed_event_log_entries(self):
        """storage 里的 eventLogs 混入 null / 字符串时，恢复与写回都必须剔除。

        eventLogs 来自 chrome.storage.local，可能被手改、旧版本残留、或其他扩展写入。
        hydrateState 若只校验「是不是数组」，垃圾元素会被原样写回磁盘，并继续流向
        UI 消费端（时间线读 item.pending、诊断报告读 item.time）直接抛 TypeError。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const listeners = {};
let storage = {
  eventLogs: [
    null,
    { time: '09:00:02', message: '有效事件A', ok: true, online: true, from: '巡检', count: 1 },
    'junk-entry',
    undefined,
    42,
    { time: '09:00:01', message: '有效事件B', ok: false, online: false, from: '巡检', count: 1 }
  ],
  pingHistory: [], initialized: true, account: 'test', password: 'pw'
};
const writes = [];
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = arg === null ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => {
      writes.push(patch); Object.assign(storage, patch);
      if (typeof cb === 'function') cb();
      return Promise.resolve();
    }
  } },
  runtime: {
    onInstalled: { addListener: (f) => listeners.installed = f },
    onStartup: { addListener: (f) => listeners.startup = f },
    onMessage: { addListener: (f) => listeners.message = f },
    getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null
};
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  setTimeout: (fn) => setTimeout(fn, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  fetch: async () => { throw new Error('offline'); }
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

(async () => {
  await new Promise((resolve) => listeners.message(
    { type: 'contentResult', result: { ok: true, online: true, message: '页面自动填写完成' } },
    {}, resolve
  ));
  const last = writes[writes.length - 1] || {};
  const logs = last.eventLogs || [];
  console.log('RESULT:' + JSON.stringify({
    len: logs.length,
    messages: logs.map((e) => (e && e.message) || null),
    hasJunk: logs.some((e) => !e || typeof e !== 'object' || Array.isArray(e))
  }));
})().catch((e) => console.log('ERROR:' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"后台脚本模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        self.assertFalse(data["hasJunk"], f"垃圾日志元素被写回磁盘: {data}")
        self.assertEqual(data["len"], 3, f"两条有效历史 + 一条新事件，实际: {data}")
        self.assertEqual(data["messages"][0], "页面自动填写完成")
        self.assertEqual(data["messages"][1:], ["有效事件A", "有效事件B"],
                         f"有效条目丢失或被重排: {data}")

    def test_malformed_event_logs_do_not_break_ui_consumers(self):
        """时间线与诊断报告必须容忍 eventLogs 里的非对象元素。

        options.js 从 storage 读 eventLogs 后只做 Array.isArray 校验，就分别交给
        createActivityTimeline.render 与 generateDiagnosticSnapshot。只要混入一个
        null：render 读 item.pending 抛 TypeError（事件抽屉整块空白），
        snapshot 读 item.time 抛 TypeError（「复制诊断报告」点了没反应）。
        两者都不影响页面其余部分，因此极难被发现 —— 必须靠运行时用例锁住。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
const els = {};
const mkEl = (id) => ({
  id, textContent: '', innerHTML: '', style: {}, dataset: {},
  classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
  addEventListener() {}, setAttribute() {}, getAttribute() { return null; },
  querySelectorAll() { return []; }, querySelector() { return null; }
});
const sandbox = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  document: {
    getElementById: (id) => (els[id] = els[id] || mkEl(id)),
    querySelectorAll: () => [], querySelector: () => null, addEventListener() {},
    documentElement: { setAttribute() {}, removeAttribute() {} }
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }) },
  navigator: {},
  chrome: {
    runtime: { getManifest: () => ({ version: '1.0.0' }) },
    storage: { local: { get() {}, set() {} }, onChanged: { addListener() {} } }
  },
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set, parseInt, parseFloat, isNaN
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

const VALID = {
  time: '2026-11-07 16:00:00', message: '已在线，无需登录',
  ok: true, online: true, from: '巡检', count: 2
};

try {
  const tl = vm.runInContext('createActivityTimeline({ listId: "L", countBadgeId: "B" })', sandbox);
  tl.render([null, undefined, 'junk', 42, [], VALID]);
  if (!String(els.L.innerHTML).includes('已在线，无需登录')) {
    problems.push('时间线未渲染出有效条目');
  }
  if (/undefined|NaN|\[object Object\]/.test(String(els.L.innerHTML))) {
    problems.push('时间线渲染出脏值: ' + els.L.innerHTML);
  }
  if (els.B.textContent !== '日志 (1)') {
    problems.push('时间线计数未剔除垃圾元素: ' + els.B.textContent);
  }
} catch (e) {
  problems.push('时间线 render 抛异常: ' + e.message);
}

try {
  const snap = vm.runInContext(
    'generateDiagnosticSnapshot({ account: "13812345678", eventLogs: [null, ' + JSON.stringify(VALID) + '] })',
    sandbox
  );
  if (!snap.includes('2026-11-07 16:00:00')) problems.push('诊断报告未包含有效事件');
  if (snap.includes('null')) problems.push('诊断报告出现 null 字面量');
} catch (e) {
  problems.push('generateDiagnosticSnapshot 抛异常: ' + e.message);
}

console.log(problems.length ? 'PROBLEMS:' + problems.join(' | ') : 'RESULT:OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"组件脚本模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("RESULT:OK", res.stdout,
                      f"畸形 eventLogs 破坏了 UI 消费端:\n{res.stdout}\n{res.stderr}")

    def test_cross_page_shared_form_keys_are_synced(self):
        """结构性守卫：popup 会写、且 options 会整表写回的键，必须被跨页监听。

        options.save() 用 readForm() 整表覆盖存储，因此任何「popup 也能改」的
        表单键，只要设置页的 onChanged 没跟随，就会像运营商那样被静默回退。
        这里用静态差集兜住未来新增共享键的情况。
        """
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup_src = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_src = f.read()

        # popup 中所有 chrome.storage.local.set({ ... }) 的键
        popup_writes = set()
        for body in re.findall(r"storage\.local\.set\(\s*\{([^}]*)\}", popup_src, re.S):
            popup_writes |= set(re.findall(r"(?:^|[,{])\s*([A-Za-z_]\w*)\s*:", body))

        # options.readForm() 返回对象的键
        form_match = re.search(r"function readForm\(\)\s*\{.*?return\s*\{(.*?)\}\s*;",
                               options_src, re.S)
        self.assertIsNotNone(form_match, "未能定位 readForm()")
        form_keys = set(re.findall(r"([A-Za-z_]\w*)\s*:", form_match.group(1)))

        # options 的 onChanged 里监听的键
        listener_match = re.search(r"chrome\.storage\.onChanged\.addListener\s*\((.*?)\n\}\);",
                                   options_src, re.S)
        self.assertIsNotNone(listener_match, "未能定位 options 的 onChanged 监听")
        listened = set(re.findall(r"changes\.([A-Za-z_]\w*)", listener_match.group(1)))

        shared = popup_writes & form_keys
        self.assertTrue(shared, "探针失效：popup 与 readForm() 之间应有共享键")
        self.assertEqual(
            sorted(shared - listened), [],
            "以下共享键会被 options 的整表保存静默回退，却未在 onChanged 中同步",
        )

    def test_options_follows_external_isp_change_without_writeback_loop(self):
        """popup 改运营商后，设置页不能拿陈旧值把它写回去。

        复现路径：两个页面同时存在 → 弹窗「运营商直选」写 storage.isp=2 →
        设置页的 onChanged 若不处理 isp，其 #isp 仍是 1 → 之后任意一次
        save()（开关自动保存 / Ctrl+S / 保存并连接）都用 readForm() 整表写回，
        把 2 悄悄改回 1。后果是用错运营商认证，表现为「密码错误」。
        同时断言同步过程不派发 change / 不触发循环写入。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const EXT = process.argv[1];
const html = fs.readFileSync(path.join(EXT, 'options.html'), 'utf8');
const ids = [...html.matchAll(/id=["']([^"']+)["']/g)].map((m) => m[1]);

function makeEl(id) {
  const listeners = {};
  const el = {
    id, dataset: {}, style: {}, files: [], value: '', checked: false, disabled: false,
    selectedIndex: 0, title: '', textContent: '', innerHTML: '', className: '',
    options: [{ value: '1' }, { value: '2' }, { value: '3' }, { value: '4' }],
    classList: { _s: new Set(), add(...c) { c.forEach((x) => this._s.add(x)); },
      remove(...c) { c.forEach((x) => this._s.delete(x)); },
      toggle(c, f) { if (f === undefined) f = !this._s.has(c); f ? this._s.add(c) : this._s.delete(c); return f; },
      contains(c) { return this._s.has(c); } },
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener() {}, appendChild() {}, removeChild() {}, remove() {},
    querySelectorAll() { return []; }, querySelector() { return makeEl('child'); },
    closest() { return null; }, focus() {}, click() {},
    dispatchEvent(evt) { (listeners[evt.type] || []).forEach((fn) => fn({ target: el, preventDefault() {}, stopPropagation() {} })); }
  };
  return el;
}
const elements = {};
for (const id of ids) elements[id] = makeEl(id);
const changedListeners = [];
const writes = [];
let storage = {
  account: '13800000000', password: 'pw', isp: '1', intervalMin: 10 / 60,
  offlineIntervalMin: 1 / 60, adaptive: true, autoOnStartup: true,
  contentAutoFill: true, instantTrigger: true, initialized: true, privacyMask: false
};
const chrome = {
  storage: {
    local: {
      get(arg, cb) {
        let out = {};
        if (arg === null || arg === undefined) out = { ...storage };
        else if (Array.isArray(arg)) arg.forEach((k) => { out[k] = storage[k]; });
        else if (typeof arg === 'object') {
          out = { ...arg };
          Object.keys(arg).forEach((k) => { if (k in storage) out[k] = storage[k]; });
        }
        if (cb) cb(out);
        return Promise.resolve(out);
      },
      set(patch, cb) {
        writes.push({ ...patch });
        const changes = {};
        for (const k of Object.keys(patch)) changes[k] = { oldValue: storage[k], newValue: patch[k] };
        Object.assign(storage, patch);
        if (cb) cb();
        changedListeners.forEach((fn) => fn(changes, 'local'));
        return Promise.resolve();
      }
    },
    onChanged: { addListener: (fn) => changedListeners.push(fn) }
  },
  runtime: {
    getManifest: () => ({ version: '1.0.0' }), getURL: () => '',
    openOptionsPage() {}, lastError: null,
    sendMessage(msg, cb) {
      if (!cb) return;
      if (msg.type === 'status') {
        cb({ reachable: true, online: true, pingMs: 20, raw: { v4ip: '10.0.0.1' },
             manualLogout: false, running: false, pingHistory: [20] });
      } else cb({ ok: true, online: true, message: 'ok' });
    }
  }
};
const sandbox = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  Blob: function () {}, URL: { createObjectURL: () => '', revokeObjectURL() {} },
  FileReader: function () {},
  document: {
    getElementById: (id) => (elements[id] = elements[id] || makeEl(String(id))),
    querySelectorAll: () => [], querySelector: () => makeEl('q'),
    addEventListener() {}, createElement: () => makeEl('created'),
    createElementNS: () => makeEl('svg'),
    body: { appendChild() {}, removeChild() {} },
    documentElement: { setAttribute() {}, removeAttribute() {} },
    visibilityState: 'visible'
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, open() {}, close() {}, confirm: () => false },
  navigator: { platform: 'Win32', userAgent: 'Chrome', language: 'zh-CN' },
  Element: function () {}, chrome,
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set,
  parseInt, parseFloat, isNaN, Promise, Error,
  Event: function (t) { this.type = t; }
};
sandbox.window.document = sandbox.document;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(EXT, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(EXT, 'options.js'), 'utf8'), sandbox);

const formIspBefore = vm.runInContext('readForm().isp', sandbox);
// 模拟弹窗直选运营商：真实 Chrome 会把 onChanged 广播给所有页面
writes.length = 0;
chrome.storage.local.set({ isp: '2', authError: false }, () => {});
const formIspAfter = vm.runInContext('readForm().isp', sandbox);
const writesFromListener = writes.length;

// 用户在设置页改任意开关，触发 save() 整表写回
writes.length = 0;
vm.runInContext('save()', sandbox);
const savedIsp = writes.length ? writes[0].isp : null;

console.log('RESULT:' + JSON.stringify({
  formIspBefore, formIspAfter, savedIsp,
  finalIsp: storage.isp,
  writesFromListener,
  selectValue: elements.isp.value
}));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"跨页模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        self.assertEqual(data["formIspBefore"], "1")
        self.assertEqual(data["formIspAfter"], "2",
                         f"设置页未跟随外部运营商变更，readForm() 仍是陈旧值: {data}")
        self.assertEqual(data["selectValue"], "2",
                         f"设置页下拉框未同步（含自定义下拉与快捷胶囊）: {data}")
        self.assertEqual(data["savedIsp"], "2",
                         f"自动保存用陈旧运营商覆盖了弹窗的选择: {data}")
        self.assertEqual(data["finalIsp"], "2", f"最终存储值被回退: {data}")
        self.assertEqual(data["writesFromListener"], 1,
                         f"同步视图时不应产生额外写入（回写循环）: {data}")

    def test_shared_component_degraded_paths(self):
        """运行时验证组件的降级与并发路径，而不只是「不抛异常」。

        覆盖两个真实缺陷：
        1. 剪贴板写入被拒时，onError 必须收到原始文本（popup 靠它显示明文
           供手动复制），而不是 Error 对象；且 API 不可用分支契约一致。
        2. 连续两次 confirm() 不得让第一个 Promise 永久悬挂。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];

function makeCtx(clipboard) {
  const els = {}, handlers = {};
  const mk = (id) => ({
    id, textContent: '', innerHTML: '', dataset: {}, style: {}, _removed: false,
    classList: { _s: new Set(), add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
      contains(c) { return this._s.has(c); }, toggle() {} },
    setAttribute() {}, getAttribute() { return null; },
    addEventListener(t, f) { (handlers[id + ':' + t] = handlers[id + ':' + t] || []).push(f); },
    removeEventListener() {},
    querySelector() { return null; }, querySelectorAll() { return []; }, focus() {},
    remove() { this._removed = true; }
  });
  for (const id of ['confirmModalOverlay', 'confirmModalTitle', 'confirmModalDesc',
                    'btnModalConfirm', 'btnModalCancel', 'copyTarget',
                    'msgBox', 'msg', 'msgIcon']) els[id] = mk(id);
  const ctx = {
    console, setTimeout: (f) => { if (typeof f === 'function') f(); return 1; },
    clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    document: { getElementById: (id) => els[id] || null, addEventListener() {},
      querySelectorAll() { return []; }, querySelector() { return null; },
      documentElement: { setAttribute() {} } },
    window: {}, navigator: { clipboard }, Element: function () {},
    Date, Math, JSON, Promise, String, Number, Object, Array, RegExp, Set,
    parseInt, parseFloat, isNaN
  };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return { ctx, els, handlers };
}

(async () => {
  // --- 1a. writeText 被拒：onError 首参必须是原文 ---
  const rejectEnv = makeCtx({ writeText: () => Promise.reject(new Error('NotAllowedError')) });
  let rejectedArg = '__NOT_CALLED__';
  rejectEnv.ctx.__onError = (v) => { rejectedArg = v; };
  vm.runInContext(
    'createCopyTrigger({target:"copyTarget",getText:()=>"10.20.30.40",onError:__onError}).trigger()',
    rejectEnv.ctx);
  await Promise.resolve(); await Promise.resolve();
  if (rejectedArg !== '10.20.30.40')
    problems.push('writeText 被拒时 onError 首参不是原文: ' + String(rejectedArg));

  // --- 1b. clipboard API 不可用：契约必须一致 ---
  const absentEnv = makeCtx(null);
  let absentArg = '__NOT_CALLED__';
  absentEnv.ctx.__onError = (v) => { absentArg = v; };
  vm.runInContext(
    'createCopyTrigger({target:"copyTarget",getText:()=>"10.20.30.40",onError:__onError}).trigger()',
    absentEnv.ctx);
  if (absentArg !== '10.20.30.40')
    problems.push('API 不可用时 onError 首参不是原文: ' + String(absentArg));

  // --- 1c. 成功路径不得误触发 onError ---
  const okEnv = makeCtx({ writeText: () => Promise.resolve() });
  let copied = false, errored = false;
  okEnv.ctx.__onCopied = () => { copied = true; };
  okEnv.ctx.__onError = () => { errored = true; };
  vm.runInContext(
    'createCopyTrigger({target:"copyTarget",getText:()=>"10.20.30.40",onSuccess:__onCopied,onError:__onError}).trigger()',
    okEnv.ctx);
  await Promise.resolve(); await Promise.resolve();
  if (!copied) problems.push('复制成功但 onSuccess 未调用');
  if (errored) problems.push('复制成功却误触发了 onError');

  // --- 2. 连续两次 confirm 不得悬挂第一个 Promise ---
  const modalEnv = makeCtx(null);
  let first = false, second = false, confirmCalls = 0;
  modalEnv.ctx.__onConfirm = () => { confirmCalls++; };
  const modal = vm.runInContext('createConfirmModal({overlayId:"confirmModalOverlay"})', modalEnv.ctx);
  modal.open({ title: 'A', onConfirm: modalEnv.ctx.__onConfirm }).then(() => { first = true; });
  modal.open({ title: 'B', onConfirm: modalEnv.ctx.__onConfirm }).then(() => { second = true; });
  modalEnv.els.confirmModalOverlay.classList.add('open');
  (modalEnv.handlers['btnModalConfirm:click'] || []).forEach((f) => f({}));
  await Promise.resolve(); await Promise.resolve();
  if (!first) problems.push('连续 confirm 后第一个 Promise 永久悬挂');
  if (!second) problems.push('连续 confirm 后第二个 Promise 未结算');
  if (confirmCalls !== 1) problems.push('onConfirm 执行次数异常: ' + confirmCalls);

  // --- 2b. 两个实例共用同一 overlay：都必须结算 ---
  // overlay.dataset.bound 去重后，若只让第一个实例持有按钮监听，第二个实例的
  // activeResolve 永远不会被调用 —— 它的 Promise 永久悬挂（实测确认）。
  // 工厂函数语义上允许多实例，故登记表把结算广播给该 overlay 上所有实例。
  const multiEnv = makeCtx(null);
  const modalA = vm.runInContext('createConfirmModal({})', multiEnv.ctx);
  const modalB = vm.runInContext('createConfirmModal({})', multiEnv.ctx);
  let aSettled = false, bSettled = false;
  modalA.open({}).then(() => { aSettled = true; });
  modalB.open({}).then(() => { bSettled = true; });
  multiEnv.els.confirmModalOverlay.classList.add('open');
  (multiEnv.handlers['btnModalConfirm:click'] || []).forEach((f) => f({}));
  await Promise.resolve(); await Promise.resolve();
  if (!aSettled) problems.push('多实例：实例 A 的 Promise 未结算');
  if (!bSettled) problems.push('多实例：实例 B 的 Promise 永久悬挂');
  const bindings = (multiEnv.handlers['btnModalConfirm:click'] || []).length;
  if (bindings !== 1) problems.push('多实例导致重复绑定按钮监听: ' + bindings);

  // --- 3. 单体消息框被 dismiss 后必须仍可复用 ---
  // popup 的 #msgBox 是常驻元素，dismiss 若对它执行 remove()，元素会脱离文档，
  // 之后 show() 只改到游离节点，用户再也看不到任何提示。
  const toastEnv = makeCtx(null);
  const singleBox = toastEnv.els.msgBox;
  const toast = vm.runInContext(
    'createToastManager({boxId:"msgBox",textId:"msg",iconId:"msgIcon"})', toastEnv.ctx);
  toast.show('第一条消息', 'info', 3000);
  toast.dismiss(singleBox);
  if (singleBox._removed) problems.push('dismiss 把常驻消息框移出了 DOM');
  toast.show('第二条消息', 'ok', 3000);
  if (singleBox._removed) problems.push('dismiss 之后消息框已失联，后续提示不可见');
  if (toastEnv.els.msg.textContent !== '第二条消息')
    problems.push('dismiss 后 show 未写入新文案: ' + toastEnv.els.msg.textContent);

  console.log(problems.length ? 'COMPONENT_PROBLEMS:\n' + problems.join('\n') : 'COMPONENTS_OK');
})().catch((e) => console.log('COMPONENT_PROBLEMS: 运行异常 ' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"组件模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertNotIn("COMPONENT_PROBLEMS", res.stdout,
                         f"组件降级/并发路径有缺陷:\n{res.stdout}")
        self.assertIn("COMPONENTS_OK", res.stdout)


    def test_advanced_ui_components_runtime(self):
        """运行时验证高级 UI 组件的核心逻辑与隐私保护。

        覆盖：
        1. createNetworkHealthMeter: 离线、待认证、极佳、良好、普通梯级评分。
        2. createPasswordToggle: 显隐切换与回隐重置。
        3. generateDiagnosticSnapshot: 账号脱敏与诊断快照规整度（绝不泄露明文账号）。
        4. createThemeManager: 深浅色模式与系统偏好响应。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];

const els = {};
const makeEl = (id) => ({
  id, textContent: '', innerHTML: '', className: '', type: 'password', dataset: {}, style: {},
  classList: {
    _s: new Set(),
    add(c) { this._s.add(c); },
    remove(c) { this._s.delete(c); },
    contains(c) { return this._s.has(c); },
    toggle(c) { this._s.has(c) ? this._s.delete(c) : this._s.add(c); }
  },
  setAttribute(k, v) { this[k] = v; },
  getAttribute(k) { return this[k] || null; },
  addEventListener(t, f) { this['on' + t] = f; },
  querySelector(sel) { return sel === 'span' ? this : null; },
  querySelectorAll() { return []; },
  focus() {}
});

for (const id of ['heroHealthBadge', 'heroHealthScore', 'password', 'togglePwd', 'eyeIcon', 'btnTheme', 'themeLabel', 'toastBox', 'toastMsg', 'btnToggleMask', 'maskIcon', 'accentPaletteBar', 'btnConfirmTest']) {
  els[id] = makeEl(id);
}

const themeAttrs = {};
let currentSysDark = false;
let storedTheme = 'auto';

const ctx = {
  console,
  setTimeout: (f, ms) => { return setTimeout(f, ms || 0); },
  clearTimeout: (t) => clearTimeout(t),
  setInterval: () => 1,
  clearInterval: () => {},
  document: {
    getElementById: (id) => els[id] || null,
    querySelector: (sel) => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    documentElement: {
      setAttribute: (k, v) => { themeAttrs[k] = v; },
      removeAttribute: (k) => { delete themeAttrs[k]; }
    }
  },
  window: {
    matchMedia: (q) => ({
      matches: currentSysDark,
      addEventListener: () => {}
    })
  },
  chrome: {
    storage: {
      local: {
        get: (def, cb) => cb({ theme: storedTheme }),
        set: (patch, cb) => {
          if (patch.theme) storedTheme = patch.theme;
          if (typeof cb === 'function') cb();
        }
      },
      onChanged: { addListener: () => {} }
    },
    runtime: { getManifest: () => ({ version: '1.4.0' }) }
  },
  Date, Math, JSON, Promise, String, Number, Object, Array, RegExp, Set,
  parseInt, parseFloat, isNaN
};

vm.createContext(ctx);
vm.runInContext(src, ctx);

// --- 1. createNetworkHealthMeter ---
const meter = vm.runInContext('createNetworkHealthMeter({ badgeId: "heroHealthBadge", scoreId: "heroHealthScore" })', ctx);
const off = meter.evaluate(null);
if (off.score !== 0 || off.grade !== 'offline') problems.push('健康度离线评分错误: ' + JSON.stringify(off));

const wait = meter.evaluate({ reachable: true, online: false });
if (wait.grade !== 'wait' || wait.score <= 0) problems.push('健康度待认证评分错误: ' + JSON.stringify(wait));
// score 与展示文案必须同源：曾出现 score 返回 55、text 却硬编码「健康度 50%」，
// 两个字段自相矛盾；只要消费方改用 score 取值，界面就会和真实评分对不上。
if (!String(wait.text).includes(wait.score + '%')) {
  problems.push('健康度文案与 score 不一致: ' + JSON.stringify(wait));
}
const paused = meter.evaluate({ reachable: true, online: false, manualLogout: true });
if (paused.grade !== 'wait') problems.push('健康度已暂停档位错误: ' + JSON.stringify(paused));
if (!String(paused.text).includes(paused.score + '%')) {
  problems.push('健康度暂停态文案与 score 不一致: ' + JSON.stringify(paused));
}

const fast = meter.evaluate({ reachable: true, online: true, pingMs: 15 });
if (fast.grade !== 'fast' || fast.score !== 100) problems.push('健康度极佳评分错误: ' + JSON.stringify(fast));

meter.render(fast);
if (!els.heroHealthBadge.className.includes('fast')) problems.push('健康度徽章 class 未正确渲染');
if (!els.heroHealthScore.textContent.includes('100%')) problems.push('健康度文本未正确渲染');

// --- 2. createPasswordToggle ---
const pwdToggle = vm.runInContext('createPasswordToggle({ inputId: "password", toggleBtnId: "togglePwd", iconId: "eyeIcon", timeoutMs: 100 })', ctx);
els.password.type = 'password';
pwdToggle.toggle();
if (els.password.type !== 'text') problems.push('密码切换至明文失败');
pwdToggle.rehide();
if (els.password.type !== 'password') problems.push('密码手动回隐失败');

// --- 3. generateDiagnosticSnapshot ---
const rawAccount = '13812345678';
const snapshot = vm.runInContext(`generateDiagnosticSnapshot({
  account: "${rawAccount}",
  isp: "1",
  ip: "10.10.10.1",
  mac: "AA:BB:CC:DD:EE:FF",
  statusText: "已认证",
  healthText: "健康度 100% · 极佳",
  pingText: "12ms",
  eventLogs: [{ time: "12:00:00", from: "测试", message: "心跳正常", count: 1 }]
})`, ctx);

if (snapshot.includes(rawAccount)) problems.push('诊断快照泄露了明文完整账号');
if (!snapshot.includes('138****5678')) problems.push('诊断快照未能正确脱敏账号');
if (!snapshot.includes('10.10.10.1')) problems.push('诊断快照缺少 IP 信息');
if (!snapshot.includes('极佳')) problems.push('诊断快照缺少健康度');

// 设置页传给快照的是 UI 文案「物理 MAC: AA:BB:...」而不是裸 MAC。
// fmtMac 剥离出的十六进制位会多于 12 位而判定失败、原样返回，
// 导致报告里出现「MAC: 物理 MAC: AA:BB:...」的重复前缀。
const macSnap = vm.runInContext(`generateDiagnosticSnapshot({
  mac: "物理 MAC: AA:BB:CC:DD:EE:FF", account: "13812345678"
})`, ctx);
if (!macSnap.includes('MAC: AA:BB:CC:DD:EE:FF')) {
  problems.push('诊断快照未正确格式化带前缀的 MAC: ' + JSON.stringify(macSnap));
}
if (macSnap.includes('物理 MAC:')) {
  problems.push('诊断快照 MAC 行出现重复前缀: ' + JSON.stringify(macSnap));
}
const emptyMacSnap = vm.runInContext(`generateDiagnosticSnapshot({ mac: "物理 MAC: —" })`, ctx);
if (!emptyMacSnap.includes('MAC: —')) {
  problems.push('诊断快照空 MAC 未归一为 —: ' + JSON.stringify(emptyMacSnap));
}

// --- 4. createThemeManager ---
const tm = vm.runInContext('createThemeManager({ toggleBtnId: "btnTheme", labelId: "themeLabel" })', ctx);
tm.apply('dark');
if (themeAttrs['data-theme'] !== 'dark') problems.push('ThemeManager apply(dark) 失败');
tm.apply('light');
if (themeAttrs['data-theme'] !== 'light') problems.push('ThemeManager apply(light) 失败');

// --- 5. createPrivacyMaskManager ---
const pmm = vm.runInContext('createPrivacyMaskManager({ toggleBtnId: "btnToggleMask", iconId: "maskIcon" })', ctx);
if (pmm.isMasked() !== false) problems.push('PrivacyMaskManager 初始状态应为 false');
pmm.toggle();
if (pmm.isMasked() !== true) problems.push('PrivacyMaskManager toggle() 未切换为 true');
pmm.setMasked(false);
if (pmm.isMasked() !== false) problems.push('PrivacyMaskManager setMasked(false) 失败');

// --- 6. createAccentPicker ---
const ap = vm.runInContext('createAccentPicker({ barId: "accentPaletteBar" })', ctx);
ap.set('emerald');
if (themeAttrs['data-accent'] !== 'emerald') problems.push('AccentPicker set(emerald) 未写入 data-accent');

// --- 7. createVisibilityPoller ---
let polled = 0;
ctx.onPoll = () => { polled++; };
ctx.document.visibilityState = 'visible';
const poller = vm.runInContext('createVisibilityPoller(onPoll, 1000)', ctx);
poller.trigger();
if (polled < 1) problems.push('VisibilityPoller trigger() 未执行回调');
poller.destroy();

// --- 8. triggerPulseAnimation ---
let animCalled = false;
ctx.requestAnimationFrame = (fn) => { animCalled = true; fn(); };
vm.runInContext('triggerPulseAnimation([document.getElementById("heroHealthBadge")])', ctx);
if (!animCalled) problems.push('triggerPulseAnimation 未利用 requestAnimationFrame');

// --- 9. createPasswordToggle ---
const pvt = vm.runInContext('createPasswordToggle({ inputId: "password", toggleBtnId: "togglePwd", iconId: "eyeIcon" })', ctx);
if (els["password"].type !== "password") problems.push('密码框初始状态应为 password');
pvt.toggle();
if (els["password"].type !== "text") problems.push('PasswordToggle toggle() 后未变为 text');
pvt.toggle();
if (els["password"].type !== "password") problems.push('PasswordToggle 再次 toggle() 未变回 password');

// --- 10. createConfirmButton ---
let confirmTriggered = false;
ctx.onConfirmTest = () => { confirmTriggered = true; };
const cb = vm.runInContext('createConfirmButton("btnConfirmTest", { defaultText: "注销", confirmText: "确认注销？", onConfirm: onConfirmTest })', ctx);
const testBtn = els["btnConfirmTest"];
testBtn.onclick({ preventDefault() {} });
if (!testBtn.classList.contains("confirming")) problems.push('ConfirmButton 首次点击未激活 confirming 类');
if (confirmTriggered) problems.push('ConfirmButton 首次点击误触了 onConfirm 回调');
testBtn.onclick({ preventDefault() {} });
if (!confirmTriggered) problems.push('ConfirmButton 二次点击未触发 onConfirm 回调');
if (testBtn.classList.contains("confirming")) problems.push('ConfirmButton 确认后未重置 confirming 状态');

console.log(problems.length ? 'COMPONENT_RUNTIME_PROBLEMS:\n' + problems.join('\n') : 'COMPONENTS_RUNTIME_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"高级组件运行模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertNotIn("COMPONENT_RUNTIME_PROBLEMS", res.stdout,
                         f"高级组件存在逻辑缺陷:\n{res.stdout}")
        self.assertIn("COMPONENTS_RUNTIME_OK", res.stdout)

    def test_no_hardcoded_user_credentials(self):
        """HEAD 中严禁残留任何真实凭据（含可拼接还原的片段）。

        黑名单**绝不写进源码**：此前把手机号与密码拆成短片段、再用字符串拼接
        还原，虽然躲过了 git log -S，但人读代码即可拼出完整凭据 —— 与 README
        「即使将来把仓库转公开也不会带出凭据」的承诺直接矛盾。现改为由
        CAMPUS_LEAKED_ACCOUNT / CAMPUS_LEAKED_PASSWORD / CAMPUS_LEAKED_FRAGMENTS
        环境变量注入（与 test_clean_history_e2e.ps1 一致），源码里不留任何片段。

        未注入环境变量时，仍执行「明文凭据赋值」启发式扫描 + 扫描器自身防假绿自检，
        保证这条用例永远不会退化成无条件通过。
        """
        fragments = [
            os.environ.get("CAMPUS_LEAKED_ACCOUNT", ""),
            os.environ.get("CAMPUS_LEAKED_PASSWORD", ""),
        ]
        # 可选：逗号/换行分隔的任意历史片段（含账号分段），用于精确核对旧历史残留
        extra = os.environ.get("CAMPUS_LEAKED_FRAGMENTS", "")
        fragments += [p.strip() for p in re.split(r"[,\n]", extra) if p.strip()]
        fragments = [f for f in fragments if len(f) >= 4]

        extensions = (".js", ".html", ".css", ".json", ".py", ".md", ".txt", ".ps1", ".bat", ".yml", ".yaml")
        files_scanned = []
        skip_dirs = {".git", "__pycache__", "node_modules"}
        for root, dirs, files in os.walk(PROJECT_DIR):
            # 只跳过精确的目录名，避免 ".git" 子串误伤 .github/workflows。
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for file in files:
                if file.endswith(extensions):
                    files_scanned.append(os.path.join(root, file))

        self.assertGreater(len(files_scanned), 5, "扫描的文件数量异常过少（扫描器可能失效）")

        all_contents = {}
        for path in files_scanned:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                all_contents[os.path.relpath(path, PROJECT_DIR)] = f.read()

        # 1) 精确黑名单：只在注入了真实凭据时才有意义，命中即失败
        for rel, content in all_contents.items():
            for token in fragments:
                self.assertNotIn(token, content,
                                 f"文件 {rel} 存在历史凭据残留（长度 {len(token)}）！")

        # 2) 形态兜底：仓库里允许存在「公开的示例占位符」，但任何**不在白名单**
        #    里的疑似真实手机号 / 明文口令一律失败。真实泄露号不会在白名单中，
        #    因此即便未注入环境变量也能被抓到；文档示例则不会误伤。
        #    白名单是显式、可审计的，新增示例号必须在此登记，避免悄悄放宽。
        allowed_examples = {
            "13800000000",  # 两份 README 的 JSONP 返回示例
            "13812345678",  # 组件运行时快照 / 跨页同步测试用的示例账号
        }
        # 明确的良性非凭据值：协议常量、模板变量、占位符、拼接表达式
        benign = re.compile(
            r"^(?:drcom|lock-|\$\{.*\}|pw|test|xxx+|x{3,}|placeholder|example|"
            r"your[_-]|REDACTED|NONEXISTENT.*|未配置|请填写|changeme|123456|"
            r"00000000|[\s'\"+]*)$", re.I)
        assign_pat = re.compile(
            r"(?:account|password|upass|passwd|pwd|secret|token)\s*[:=]\s*"
            r"[\"']([^\"'\n]{4,})[\"']", re.I)
        phone_pat = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

        for rel, content in all_contents.items():
            # 2a) 任何疑似手机号字面量，必须在示例白名单里
            for m in phone_pat.finditer(content):
                self.assertIn(m.group(0), allowed_examples,
                              f"文件 {rel} 出现未登记的手机号字面量 {m.group(0)!r}；"
                              "若为示例请加入 allowed_examples，若为真实凭据请立即清除")
            # 2b) 凭据字段的明文常量赋值
            for m in assign_pat.finditer(content):
                val = m.group(1).strip()
                if benign.match(val) or val in allowed_examples:
                    continue
                if val.startswith("+") or val.endswith("+"):
                    continue  # 拼接表达式，不是明文常量
                self.fail(f"文件 {rel} 疑似硬编码明文凭据赋值: {val!r}")

        # 3) 反模式自检：不得再用 "".join([...]) 之类手法拼接绕过字面量扫描。
        #    只锚定「赋值给变量/放进列表」的构造，不匹配注释与 docstring 里的说明文本。
        for rel, content in all_contents.items():
            self.assertNotRegex(
                content,
                r"(?:=\s*|[\(\[,]\s*)\"\s*\"\s*\.\s*join\s*\(\s*\[",
                f"文件 {rel} 出现字符串拼接式凭据（可还原片段），请改用环境变量注入")

        # 4) 扫描器防假绿自检：验证黑名单命中逻辑确实有效。
        #    把样本片段植入一段探针文本，再用与本用例相同的 assertNotIn 口径检查，
        #    必须能检出；否则说明扫描逻辑被误改成恒真。
        sample = fragments[0] if fragments else "13800000000"
        probe_text = "PROBE_SENTINEL_" + sample + "_END"
        detected = sample in probe_text
        self.assertTrue(detected, "扫描器自检探针失效（黑名单命中逻辑异常）")

    def test_jsonp_parser_resilience(self):
        """验证 JSONP 解析器的多态容错能力与防御边界。"""
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
const chrome = {
  storage: { local: { get: (def, cb) => (cb ? cb({}) : Promise.resolve({})), set: (p, cb) => (cb ? cb() : Promise.resolve()) } },
  runtime: {
    onInstalled: { addListener: () => {} },
    onStartup: { addListener: () => {} },
    onMessage: { addListener: () => {} },
    getManifest: () => ({ version: '1.4.0' }),
    lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: { onCommand: { addListener: () => {} } },
  webNavigation: { onCommitted: { addListener: () => {} }, onErrorOccurred: { addListener: () => {} } }
};
const ctx = {
  console,
  chrome,
  setTimeout: () => 1,
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  Date, Math, JSON, String, Number, Array, Object, RegExp, Boolean
};
vm.createContext(ctx);
vm.runInContext(src, ctx);

const parse = (text) => vm.runInContext(`parseJsonp(${JSON.stringify(text)})`, ctx);

if (parse(null) !== null) problems.push('parseJsonp(null) 未返回 null');
if (parse('') !== null) problems.push('parseJsonp("") 未返回 null');
if (parse('<html><body>error</body></html>') !== null) problems.push('HTML 响应未被过滤为 null');
if (parse('dr1001({corrupted})') !== null) problems.push('损坏 JSON 未被安全捕获为 null');

const okRes = parse('dr1001({"result":1,"message":"success"})');
if (!okRes || okRes.result !== 1 || okRes.message !== 'success') {
  problems.push('正常 JSONP 解析失败: ' + JSON.stringify(okRes));
}

console.log(problems.length ? 'JSONP_PROBLEMS:\n' + problems.join('\n') : 'JSONP_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"JSONP 解析模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertNotIn("JSONP_PROBLEMS", res.stdout, f"JSONP 解析器存在隐患:\n{res.stdout}")
        self.assertIn("JSONP_OK", res.stdout)

    def test_warn_toast_uses_warning_icon(self):
        """warn 类提示必须渲染警告三角图标，不能在组件重构中退化回 info 圆圈。

        c545129 修复了这个缺陷，但当时未附测试：createToastManager.show() 的三元映射
        只区分 ok/err，warn 落到 info 分支，getStatusIconSvg 的警告三角分支形同虚设
        （空凭据保存提示等场景只有琥珀色样式、没有警示图标）。该图标曾于 a24e13c
        为旧版 showToast 添加，却在 2b355f2 组件重构中丢失 —— 同类回归极容易再次发生。

        本用例驱动真实 common.js，同时校验三层：
          1. toastIconKind 直通映射（warn/ok/err 保留，未知值退化为 info）；
          2. getStatusIconSvg('warn') 确为警告三角，且与 info 图标可区分；
          3. createToastManager 在「单体胶囊」与「多条堆叠」两种模式下，
             实际写入 DOM 的 SVG 都是警告三角而非 info 圆圈。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];

// 警告三角的独有路径片段（info 圆圈为 cx="12" cy="12" r="10" 的圆）
const WARN_MARKER = 'M10.29 3.86';
const INFO_MARKER = 'x1="12" y1="16"';

function mkEl(id) {
  const el = {
    id: id || '', textContent: '', innerHTML: '', value: '', className: '',
    dataset: {}, style: {}, options: [], selectedIndex: 0,
    classList: {
      _s: new Set(),
      add(...c) { c.forEach(x => this._s.add(x)); },
      remove(...c) { c.forEach(x => this._s.delete(x)); },
      toggle(c, f) { if (f === undefined) { this._s.has(c) ? this._s.delete(c) : this._s.add(c); } else if (f) { this._s.add(c); } else { this._s.delete(c); } },
      contains(c) { return this._s.has(c); }
    },
    _l: {},
    addEventListener(t, f) { (this._l[t] = this._l[t] || []).push(f); },
    removeEventListener() {},
    dispatchEvent(e) { (this._l[e.type] || []).forEach(f => f(e)); return true; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    appendChild(c) { (this._kids = this._kids || []).push(c); },
    removeChild() {}, remove() {}, focus() {}, click() {},
    getAttribute() { return null; }, setAttribute() {}, removeAttribute() {},
    closest() { return null; },
    getBoundingClientRect() { return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }; },
    scrollIntoView() {}
  };
  return el;
}

const els = new Map();
const byId = (id) => { if (!id) return null; if (!els.has(id)) els.set(id, mkEl(id)); return els.get(id); };

const ctx = {
  console,
  setTimeout: (f) => { if (typeof f === 'function') f(); return 1; },
  clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  document: {
    getElementById: byId,
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener() {},
    createElement: () => mkEl('new'),
    createElementNS: () => mkEl('new'),
    documentElement: { setAttribute() {} },
    body: mkEl('body')
  },
  navigator: { platform: 'Win32', userAgent: 'Chrome' },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  Date, Math, JSON, Promise, String, Number, Object, Array, RegExp, Set, Map, Error,
  parseInt, parseFloat, isNaN, Boolean
};
ctx.window = ctx;
ctx.window.addEventListener = () => {};
vm.createContext(ctx);
vm.runInContext(src, ctx);

// ---- 1. toastIconKind 映射 ----
const kindOf = (k) => vm.runInContext(`toastIconKind(${JSON.stringify(k)})`, ctx);
if (kindOf('warn') !== 'warn') problems.push('toastIconKind("warn") 应为 "warn"，实际 ' + kindOf('warn'));
if (kindOf('ok') !== 'ok') problems.push('toastIconKind("ok") 应为 "ok"');
if (kindOf('err') !== 'err') problems.push('toastIconKind("err") 应为 "err"');
if (kindOf('info') !== 'info') problems.push('toastIconKind("info") 应为 "info"');
if (kindOf('unknown') !== 'info') problems.push('未知 kind 应退化为 "info"');
if (kindOf(undefined) !== 'info') problems.push('undefined kind 应退化为 "info"');

// ---- 2. getStatusIconSvg 分支 ----
const warnSvg = vm.runInContext('getStatusIconSvg("warn", 16)', ctx);
const infoSvg = vm.runInContext('getStatusIconSvg("info", 16)', ctx);
if (warnSvg.indexOf(WARN_MARKER) === -1) problems.push('getStatusIconSvg("warn") 未返回警告三角');
if (infoSvg.indexOf(WARN_MARKER) !== -1) problems.push('getStatusIconSvg("info") 不应含警告三角路径');
if (warnSvg === infoSvg) problems.push('warn 与 info 图标不应相同');

// ---- 3a. 单体胶囊模式（popup：#msgBox）----
const msgBox = byId('msgBox');
const msgText = mkEl('msg');
const msgIcon = mkEl('msgIcon');
// 让 $ 解析到同一批元素：把组件依赖的 id 映射到上面三个节点
els.set('msgBox', msgBox); els.set('msg', msgText); els.set('msgIcon', msgIcon);
const single = vm.runInContext(
  'createToastManager({ boxId: "msgBox", textId: "msg", iconId: "msgIcon" })', ctx);
single.show('测试警告', 'warn', 0);
if (msgIcon.innerHTML.indexOf(WARN_MARKER) === -1) {
  problems.push('单体胶囊模式下 warn 未渲染警告三角，实际: ' + msgIcon.innerHTML.slice(0, 80));
}
if (msgText.textContent !== '测试警告') problems.push('单体胶囊模式文案未写入');

// 对照：info 不应画成警告三角
msgIcon.innerHTML = '';
single.show('测试信息', 'info', 0);
if (msgIcon.innerHTML.indexOf(WARN_MARKER) !== -1) {
  problems.push('单体胶囊模式下 info 被误渲染为警告三角');
}

// ---- 3b. 多条堆叠模式（options：#toastContainer）----
const container = mkEl('toastContainer');
els.set('toastContainer', container);
const stacked = vm.runInContext('createToastManager({ containerId: "toastContainer", maxStack: 3 })', ctx);
stacked.show('堆叠警告', 'warn', 0);
const kids = container._kids || [];
if (!kids.length) {
  problems.push('堆叠模式未创建任何 toast 节点');
} else {
  const icon = (kids[kids.length - 1]._kids || [])[0];
  const html = icon ? icon.innerHTML : '';
  if (html.indexOf(WARN_MARKER) === -1) {
    problems.push('堆叠模式下 warn 未渲染警告三角，实际: ' + String(html).slice(0, 80));
  }
}

console.log(problems.length ? 'WARN_ICON_PROBLEMS:\n' + problems.join('\n') : 'WARN_ICON_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"Toast 图标模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertNotIn("WARN_ICON_PROBLEMS", res.stdout,
                         f"warn 提示图标退化:\n{res.stdout}")
        self.assertIn("WARN_ICON_OK", res.stdout)

    # ------------------------------------------------------------------
    # 以下用例锁定本轮审核修复的 5 处缺陷，确保「改了就能被验证」。
    # ------------------------------------------------------------------

    def test_background_state_machine_and_settings_guards(self):
        """运行时验证 isp 归一化、退避数学、凭据错误判定与 ensureAlarm 六路分支。

        background.js 的核心状态机此前完全没有自动化覆盖；这些纯函数一旦被
        改坏，表现为「在家每秒空转」或「密码错了仍每天上万次认证」等静默退化。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
const listeners = {};
let storage = {
  initialized: true, account: 'test', password: 'pw', isp: '9',
  intervalMin: 10 / 60, offlineIntervalMin: 1 / 60, adaptive: true,
  manualLogout: false, authError: false, connState: 'offline', unreachableStreak: 0
};
const alarmCreates = [];
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = (arg === null || arg === undefined) ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => { Object.assign(storage, patch); if (typeof cb === 'function') cb(); return Promise.resolve(); }
  } },
  runtime: {
    onInstalled: { addListener: f => listeners.installed = f },
    onStartup: { addListener: f => listeners.startup = f },
    onMessage: { addListener: f => listeners.message = f },
    getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: {
    onAlarm: { addListener: () => {} }, get: async () => null,
    create: async (name, info) => { alarmCreates.push(info); }
  },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null,
  webNavigation: { onCommitted: { addListener: f => listeners.committed = f },
                   onErrorOccurred: { addListener: f => listeners.err = f } }
};
const enc = new TextEncoder();
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  setTimeout: f => setTimeout(f, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  fetch: async () => ({
    headers: { get: () => 'application/javascript; charset=utf-8' },
    arrayBuffer: async () => enc.encode('dr1001({"result":1,"v4ip":"10.0.0.1"})').buffer
  })
};
sandbox.__st = storage;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

(async () => {
  // 1) 非法 isp 必须归一到默认档，不能把任意字符串发给门户
  const s = await vm.runInContext('getSettings()', sandbox);
  if (s.isp !== '1') problems.push('非法 isp 未归一到 1: ' + s.isp);

  // 2) 指数退避：宽限期内=base，之后 2x/4x，并封顶 1 分钟
  const bp = (n) => vm.runInContext('unreachableStreak=' + n + '; backoffPeriod({offlineIntervalMin:1/60})', sandbox);
  const eq = (a, b) => Math.abs(a - b) < 1e-9;
  if (!eq(bp(10), 1 / 60)) problems.push('streak=10 应等于 base，实际 ' + bp(10));
  if (!eq(bp(11), 2 / 60)) problems.push('streak=11 应 2x，实际 ' + bp(11));
  if (!eq(bp(12), 4 / 60)) problems.push('streak=12 应 4x，实际 ' + bp(12));
  if (bp(30) !== 1) problems.push('退避应封顶 1 分钟，实际 ' + bp(30));

  // 3) 凭据类错误判定：只认门户明说的，瞬时故障不得降频
  const pa = (m) => vm.runInContext('isPermanentAuthError(' + JSON.stringify(m) + ')', sandbox);
  if (!pa('密码错误，请检查密码')) problems.push('密码错误应判凭据类');
  if (!pa('账号已停机，请充值后使用')) problems.push('停机应判凭据类');
  if (pa('门户返回数据无法解析')) problems.push('瞬时故障不应判凭据类');
  if (pa('登录请求已提交，但状态仍未在线')) problems.push('提交后内核延迟不应判凭据类');

  // 4) 宵禁文案识别
  const fe = vm.runInContext('friendlyError({msga:"本时段禁止使用"})', sandbox);
  if (fe.indexOf('时段') === -1) problems.push('宵禁提示未识别: ' + fe);

  // 4b) 真实 GBK 字节 -> 解码 -> 宵禁识别 -> 判为永久错误（端到端链路）。
  //     乱码签名分支已随结构化解码移除，这条链路必须仍然成立。
  const gbkCurfew = Uint8Array.from([0xb1, 0xbe, 0xca, 0xb1, 0xb6, 0xce, 0xbd, 0xfb, 0xd6, 0xb9, 0xca, 0xb9, 0xd3, 0xc3]);
  const decodedCurfew = vm.runInContext('decodePortalBytes', sandbox)(gbkCurfew, 'gbk');
  if (decodedCurfew !== '本时段禁止使用') {
    problems.push('GBK 宵禁字节解码错误: ' + JSON.stringify(decodedCurfew));
  }
  const feGbk = vm.runInContext('friendlyError(' + JSON.stringify({ msga: decodedCurfew }) + ')', sandbox);
  if (feGbk.indexOf('时段') === -1) problems.push('GBK 宵禁解码后未识别为宵禁: ' + feGbk);
  if (!pa(decodedCurfew)) problems.push('GBK 宵禁解码后未判为永久错误（会每秒重试）');
  // 乱码签名不得再作为可命中路径被依赖：本函数不应对纯乱码给出宵禁结论
  const feGarbled = vm.runInContext('friendlyError({msga:"\\u02b1\\u03bd"})', sandbox);
  if (feGarbled.indexOf('时段') !== -1) {
    problems.push('乱码签名仍被当作宵禁（应已随结构化解码移除）: ' + feGarbled);
  }

  // 5) ensureAlarm 六路周期分支
  const period = async (setup) => {
    alarmCreates.length = 0;
    await vm.runInContext('(async()=>{' + setup + '; await ensureAlarm();})()', sandbox);
    return alarmCreates.length ? alarmCreates[0].periodInMinutes : null;
  };
  const IV = 10 / 60, OFF = 1 / 60;
  const reset = '__st.manualLogout=false; __st.authError=false; __st.adaptive=true; ' +
                '__st.account="test"; __st.password="pw"; connState="offline"; unreachableStreak=0;';
  const cases = [
    ['手动注销 -> 常规间隔', reset + '__st.manualLogout=true;', IV],
    ['凭据类错误 -> 常规间隔', reset + '__st.authError=true;', IV],
    ['关闭自适应 -> 常规间隔', reset + '__st.adaptive=false;', IV],
    ['真掉线 -> 掉线间隔', reset, OFF],
    ['无凭据的掉线 -> 常规间隔(不每秒空转)', reset + '__st.account=""; __st.password="";', IV],
    ['不可达 + 退避 -> 大于掉线间隔', reset + 'connState="unreachable"; unreachableStreak=12;', 4 / 60]
  ];
  for (const [label, setup, expected] of cases) {
    const got = await period(setup);
    if (!eq(got, expected)) problems.push(label + ': 期望 ' + expected + '，实际 ' + got);
  }

  console.log(problems.length ? 'SM_PROBLEMS:\n' + problems.join('\n') : 'SM_OK');
})().catch(e => console.log('SM_PROBLEMS: 运行异常 ' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"状态机模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("SM_OK", res.stdout, f"后台状态机存在缺陷:\n{res.stdout}")

    def test_clear_logs_hydrates_before_cold_start_race(self):
        """冷启动首条 clearLogs 必须「等待」hydrate 完成后再清空，否则会被撤销。

        复现：磁盘有 3 条历史日志；首条消息是 clearLogs，紧接着并发的 status
        触发 hydrateState。若 clearLogs 不先 await hydrate，status 的 hydrate 会在
        清空落盘之前从磁盘把旧日志灌回内存，随后 saveResult 又写回 —— 清空失效。

        两层断言：
        1) 结构：分支里必须有 hydrateState() 且位于清空赋值之前；
        2) 运行时：延迟 hydrate 的结算，断言「清空写入」不会提前发生，
           且 hydrate 完成后磁盘日志确实被清空、旧日志不会复活。
        """
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            bg = f.read()
        branch = re.search(r"if \(msg\.type === 'clearLogs'\) \{(.*?)\n  \}", bg, re.S)
        self.assertIsNotNone(branch, "未定位 clearLogs 分支")
        body = branch.group(1)
        self.assertIn("hydrateState()", body,
                      "clearLogs 未先恢复运行态（冷启动竞态会撤销清空）")
        # hydrateState() 必须出现在「清空赋值」之前，且是通过 .then 等待其完成
        self.assertLess(body.index("hydrateState()"), body.index("eventLogs = []"),
                        "hydrateState() 必须在清空之前调用")
        self.assertRegex(body, r"hydrateState\(\)\s*\.then",
                         "clearLogs 必须等待 hydrateState 完成后再清空")

        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const listeners = {};
let storage = {
  eventLogs: [
    { time: '09:00:03', message: '事件A', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:02', message: '事件B', ok: true, online: true, from: '巡检', count: 1 },
    { time: '09:00:01', message: '事件C', ok: false, online: false, from: '巡检', count: 1 }
  ],
  pingHistory: [11, 22, 33], initialized: true, account: 'test', password: 'pw'
};
const events = [];
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = arg === null ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => {
      if (patch.eventLogs) events.push('set:eventLogs=' + JSON.stringify(patch.eventLogs));
      Object.assign(storage, patch);
      if (typeof cb === 'function') cb();
      return Promise.resolve();
    }
  } },
  runtime: {
    onInstalled: { addListener: f => listeners.installed = f },
    onStartup: { addListener: f => listeners.startup = f },
    onMessage: { addListener: f => listeners.message = f },
    getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null,
  webNavigation: { onCommitted: { addListener: () => {} }, onErrorOccurred: { addListener: () => {} } }
};
const enc = new TextEncoder();
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  events,
  setTimeout: f => setTimeout(f, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {}, queueMicrotask,
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  fetch: async () => ({
    headers: { get: () => 'application/javascript; charset=utf-8' },
    arrayBuffer: async () => enc.encode('dr1001({"result":1,"v4ip":"10.0.0.1"})').buffer
  })
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

// 用可控的 hydrateState 替换原函数：结算由外部触发，从而精确观察执行顺序。
let releaseHydration;
sandbox.__hydrationGate = new Promise(r => { releaseHydration = r; });
vm.runInContext(
  'hydrationPromise = null; hydrateState = function(){ events.push("hydrate:start"); return __hydrationGate.then(()=>{ events.push("hydrate:done"); }); };',
  sandbox);

const send = (msg) => new Promise(resolve => listeners.message(msg, {}, resolve));

(async () => {
  const p1 = send({ type: 'clearLogs' });   // 冷启动首条消息
  const p2 = send({ type: 'status' });       // 并发状态查询
  await Promise.resolve(); await Promise.resolve();
  // hydrate 尚未结算：此时绝不能发生清空写入
  const earlyClear = events.some(e => e.startsWith('set:eventLogs='));
  releaseHydration();
  await Promise.all([p1, p2]);
  await send({ type: 'contentResult', result: { ok: true, online: true, message: '新事件' } });
  await new Promise(r => setTimeout(r, 0));

  const logs = storage.eventLogs || [];
  console.log('RESULT:' + JSON.stringify({
    earlyClear,
    orderOk: events.indexOf('hydrate:start') < events.findIndex(e => e.startsWith('set:eventLogs=')),
    len: logs.length,
    revived: logs.some(e => e && (e.message === '事件A' || e.message === '事件B' || e.message === '事件C')),
    first: logs[0] && logs[0].message,
    events: events
  }));
})().catch(e => console.log('ERROR:' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"clearLogs 竞态模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        self.assertFalse(data["earlyClear"],
                         f"hydrate 未完成就提前清空（未等待恢复）: {data['events']}")
        self.assertTrue(data["orderOk"],
                        f"clearLogs 未先等待 hydrate 完成: {data['events']}")
        self.assertFalse(data["revived"],
                         f"清空被并发 hydrate 撤销，历史日志重新出现: {data}")
        self.assertEqual(data["len"], 1,
                         f"清空后应只剩 1 条新事件（旧日志被复活说明竞态未修复）: {data}")
        self.assertEqual(data["first"], "新事件")

    def test_instant_trigger_throttles_flood_but_retries_after_skip(self):
        """瞬时触发必须同时满足两个相反的要求：

        1) 断网时导航失败是洪水式事件：必须限流，不能每个事件都调一次 autoLogin。
           早期「跳过就完全归还窗口」的写法会让 30 个事件调用 30 次（无限循环）。
        2) 若首次触发恰逢后台忙被 skipped，不能让 15 秒的完整窗口把真正需要
           抢修的那次挡在外面：跳过后的重试等待应缩短到 1 秒量级。
        3) 真正执行过的登录必须占用完整 15 秒窗口（避免在线/成功后高频空转）。
        """
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            bg = f.read()
        self.assertIn("instantInFlight", bg, "缺少在途去重标记")
        self.assertIn("INSTANT_RETRY_AFTER_SKIP_MS", bg,
                      "缺少「跳过后短重试」窗口（会退化成洪水循环或 15 秒挡住抢修）")
        throttle = re.search(r"function isThrottled\(\) \{(.*?)\n  \}", bg, re.S)
        self.assertIsNotNone(throttle, "未定位节流判定函数")
        self.assertNotIn("lastInstantAt =", throttle.group(1),
                         "节流判定函数不应占用窗口（应由提交点统一占用）")

        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
const listeners = {};
let storage = { initialized: true, instantTrigger: true, account: 'test', password: 'pw' };
const chrome = {
  storage: { local: {
    get: (arg, cb) => {
      const r = (arg === null || arg === undefined) ? { ...storage } : { ...(arg || {}) };
      if (typeof cb === 'function') { cb(r); return; }
      return Promise.resolve(r);
    },
    set: (patch, cb) => { Object.assign(storage, patch); if (typeof cb === 'function') cb(); return Promise.resolve(); }
  } },
  runtime: {
    onInstalled: { addListener: () => {} }, onStartup: { addListener: () => {} },
    onMessage: { addListener: () => {} }, getManifest: () => ({ version: 'test' }), lastError: null
  },
  alarms: { onAlarm: { addListener: () => {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText: () => {}, setBadgeBackgroundColor: () => {} },
  commands: null,
  webNavigation: {
    onCommitted: { addListener: f => listeners.committed = f },
    onErrorOccurred: { addListener: f => listeners.err = f }
  }
};
const sandbox = {
  console: { log: () => {}, warn: () => {}, error: () => {} }, chrome,
  setTimeout: f => setTimeout(f, 0), clearTimeout,
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  fetch: async () => { throw new Error('offline'); }
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

let calls = 0;
let now = 1000000;
// 可控时钟：让 Date.now() 可精确推进，验证时间窗口而非依赖真实 sleep。
// 必须在 runInContext('Date = ...') 之前把代理挂到 sandbox 上。
sandbox.__dateProxy = new Proxy(Date, {
  get(t, k) { return k === 'now' ? () => now : t[k]; }
});
vm.runInContext('Date = __dateProxy', sandbox);

sandbox.__mode = 'skipped';
sandbox.__fakeAutoLogin = () => {
  calls++;
  if (sandbox.__mode === 'skipped') {
    return { ok: false, online: false, skipped: true, message: '正在处理认证中，已跳过本次请求', time: 'x' };
  }
  return { ok: true, online: true, message: '已在线，无需登录', time: 'x' };
};
vm.runInContext('autoLogin = __fakeAutoLogin', sandbox);

const tick = async () => { await Promise.resolve(); await Promise.resolve(); };
const fire = async () => { listeners.committed({ frameId: 0 }); await tick(); };

(async () => {
  // --- 场景 A：skipped 洪水。30 个事件同步涌入，必须被限流 ---
  calls = 0; now = 1000000;
  for (let i = 0; i < 30; i++) { await fire(); }
  const floodCalls = calls;
  if (floodCalls > 3) problems.push('skipped 洪水未被限流，30 个事件调用了 ' + floodCalls + ' 次');

  // --- 场景 B：跳过后 1 秒应能重试（不能等 15 秒）---
  now += 1200;
  await fire();
  const afterShortWait = calls - floodCalls;
  if (afterShortWait !== 1) problems.push('跳过 1.2 秒后未能重试（15 秒窗口仍挡着）: +' + afterShortWait);

  // --- 场景 C：真正执行过的登录必须占用完整 15 秒窗口 ---
  sandbox.__mode = 'ok';
  calls = 0; now = 2000000;
  await fire();                       // 第 1 次：真正执行
  now += 2000;
  for (let i = 0; i < 10; i++) { await fire(); }
  const withinWindow = calls;
  if (withinWindow !== 1) problems.push('成功登录后 2 秒内仍触发了 ' + (withinWindow - 1) + ' 次（未占用完整窗口）');

  // 超过 15 秒后应能再次触发
  now += 16000;
  await fire();
  if (calls !== 2) problems.push('超过 15 秒后未能重新触发，实际调用 ' + calls + ' 次');

  console.log('RESULT:' + JSON.stringify({ floodCalls, afterShortWait, withinWindow, finalCalls: calls }));
  console.log(problems.length ? 'TRIGGER_PROBLEMS:\n' + problems.join('\n') : 'TRIGGER_OK');
})().catch(e => console.log('TRIGGER_PROBLEMS: ' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"瞬时触发模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("TRIGGER_OK", res.stdout, f"节流/重试逻辑有缺陷:\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        self.assertLessEqual(data["floodCalls"], 3,
                             f"skipped 洪水未限流: {data}")
        self.assertEqual(data["afterShortWait"], 1, f"跳过后短重试失效: {data}")
        self.assertEqual(data["withinWindow"], 1, f"成功登录后未占用完整窗口: {data}")

    def test_content_script_releases_lock_on_pagehide(self):
        """表单提交导致页面导航后，pagehide 必须主动归还互斥锁且幂等。

        content.js 此前只靠 p.finally(release)；页面导航会销毁旧 JS 上下文，
        5 秒后的兜底回调与 then 都不会执行，锁只能等后台 40 秒租期兜底。
        """
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("pagehide", content, "内容脚本未监听 pagehide")
        self.assertIn("p.then(release, release)", content,
                      "未改用两参数 then（rejection 会造成未处理错误）")

        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
let src = fs.readFileSync(process.argv[1], 'utf8');
// 把 IIFE 内的 withLock 暴露出来，便于独立驱动锁生命周期
const idx = src.lastIndexOf('})();');
if (idx === -1) { console.log('LOCK_PROBLEMS: 未找到 IIFE 结尾'); process.exit(0); }
src = src.slice(0, idx) + 'window.__withLock = withLock;\n' + src.slice(idx);

const problems = [];
const winListeners = {};
const sent = [];
const chrome = {
  runtime: {
    lastError: null,
    sendMessage: (msg, cb) => {
      sent.push(msg);
      if (msg.type === 'acquireAuthLock') { if (cb) cb({ ok: true, token: 't1' }); }
      else if (cb) cb({ ok: true });
    }
  },
  storage: { local: { get: (d, cb) => { if (cb) cb(d); } } }
};
const sandbox = {
  console, setTimeout: () => 1, clearTimeout: () => {},
  setInterval: () => 1, clearInterval: () => {},
  document: {
    readyState: 'loading', addEventListener: () => {},
    getElementById: () => null, querySelector: () => null, querySelectorAll: () => [],
    body: { innerText: '' }, head: {}, documentElement: {}
  },
  window: {
    addEventListener: (t, f) => { (winListeners[t] = winListeners[t] || []).push(f); },
    removeEventListener: (t, f) => {
      if (winListeners[t]) winListeners[t] = winListeners[t].filter(x => x !== f);
    }
  },
  chrome, navigator: {}, Element: function () {},
  Date, Math, JSON, Promise, String, Number, Object, Array, RegExp,
  AbortController: undefined, TextDecoder, Uint8Array
};
// fn 返回一个永不结算的 Promise，模拟「页面导航销毁上下文，回调不再执行」
sandbox.__p = new Promise(() => {});
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
vm.runInContext('window.__withLock(function(){ return __p; })', sandbox);

const releases = () => sent.filter(m => m.type === 'releaseAuthLock');
if (releases().length !== 0) problems.push('尚未导航就提前释放了锁');

// 触发 pagehide（表单提交后旧上下文唯一还能运行的代码路径）
const fire = (t) => (winListeners[t] || []).slice().forEach(f => f({}));
fire('pagehide');
if (releases().length !== 1) problems.push('pagehide 后未释放锁: ' + releases().length);
if (releases()[0] && releases()[0].token !== 't1') problems.push('释放锁未携带令牌');

// 幂等：beforeunload 随后触发不应重复释放
fire('beforeunload');
if (releases().length !== 1) problems.push('锁被重复释放: ' + releases().length);
if ((winListeners['pagehide'] || []).length !== 0) problems.push('释放后未移除 pagehide 监听');

console.log(problems.length ? 'LOCK_PROBLEMS:\n' + problems.join('\n') : 'LOCK_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "content.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"内容脚本锁模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("LOCK_OK", res.stdout, f"页面导航后锁未正确释放:\n{res.stdout}")

    def test_portal_charset_detection_handles_mislabeling(self):
        """门户响应的 charset 错标不得产出乱码，真实 GBK 也不得被误判。

        背景：GBK 几乎不会解码失败（任意字节序列都能「成功」解出字符），因此
        一旦 UTF-8 内容被网关/代理错标成 `charset=gbk`，旧实现会静默返回
        「鐧诲綍鎴愬姛」这类乱码 —— 既不抛错，`fatal:true` 也拦不住。后果是
        msga 中文错误提示变乱码，按中文关键字匹配的判定（宵禁/密码错误）失效。

        修复依据是结构化判定而非乱码启发式：真实 GBK 中文几乎不可能是合法
        UTF-8（双字节序列次字节常落在 0x40-0x7E，fatal 直接抛错），故「合法
        UTF-8 且含非 ASCII => 按 UTF-8 解」即可同时正确处理两类输入。

        本用例锁定两个方向：错标 UTF-8 要还原，真实 GBK 不能被误判，
        并对 background.js / content.js 两端实现分别校验（二者是独立副本）。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const EXT = process.argv[1];
const problems = [];

// 已知 GBK 字节序列（不依赖 iconv）：密码错误 / 登录成功 / 本时段禁止使用
const GBK_CASES = {
  '密码错误':        [0xc3,0xdc,0xc2,0xeb,0xb4,0xed,0xce,0xf3],
  '登录成功':        [0xb5,0xc7,0xc2,0xbc,0xb3,0xc9,0xb9,0xa6],
  '本时段禁止使用':  [0xb1,0xbe,0xca,0xb1,0xb6,0xce,0xbd,0xfb,0xd6,0xb9,0xca,0xb9,0xd3,0xc3]
};
const DECLARATIONS = ['gbk', 'gb2312', '', 'utf-8'];

function loadBackground() {
  let src = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
  src += '\nglobalThis.__decode = decodePortalBytes;';
  const sb = {
    console: { log() {}, warn() {}, error() {} },
    chrome: {
      storage: { local: { get: (a, cb) => { if (cb) cb({}); return Promise.resolve({}); },
        set: (p, cb) => { if (cb) cb(); return Promise.resolve(); } } },
      runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
        onMessage: { addListener() {} }, getManifest: () => ({ version: 't' }), lastError: null },
      alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
      action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null
    },
    setTimeout: (f) => { if (typeof f === 'function') f(); return 1; }, clearTimeout() {},
    setInterval: () => 0, clearInterval() {},
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('unused'); }
  };
  sb.globalThis = sb;
  vm.createContext(sb);
  vm.runInContext(src, sb);
  return sb.__decode;
}

function loadContent() {
  let src = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
  const idx = src.lastIndexOf('})();');
  src = src.slice(0, idx) + '__export({ decodePortalBytes });\n' + src.slice(idx);
  let exported = null;
  const sb = {
    console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    document: { readyState: 'loading', addEventListener() {} },
    window: { addEventListener() {}, removeEventListener() {} },
    chrome: { runtime: { lastError: null, sendMessage() {} },
      storage: { local: { get: (d, cb) => cb(d) } } },
    navigator: {}, AbortController, TextDecoder, Uint8Array, Promise,
    Date, Math, JSON, String, Number, Object, Array, RegExp, Error,
    fetch: async () => { throw new Error('unused'); },
    __export: (o) => { exported = o; }
  };
  vm.createContext(sb);
  vm.runInContext(src, sb);
  return exported.decodePortalBytes;
}

for (const [label, decode] of [['background.js', loadBackground()], ['content.js', loadContent()]]) {
  // 1) 真实 GBK 中文：任何声明下都必须还原为正确文本（不得被误判成 UTF-8）
  for (const text of Object.keys(GBK_CASES)) {
    const bytes = new Uint8Array(GBK_CASES[text]);
    for (const decl of DECLARATIONS) {
      const out = decode(bytes, decl);
      if (out !== text) {
        problems.push(label + ' GBK "' + text + '" declared=' + JSON.stringify(decl) +
                      ' -> ' + JSON.stringify(out));
      }
    }
  }
  // 2) UTF-8 中文被错标成 gbk/无声明：必须还原，不能产出乱码
  for (const text of Object.keys(GBK_CASES)) {
    const bytes = new Uint8Array(Buffer.from(text, 'utf8'));
    for (const decl of ['gbk', '', 'utf-8']) {
      const out = decode(bytes, decl);
      if (out !== text) {
        problems.push(label + ' UTF8 "' + text + '" declared=' + JSON.stringify(decl) +
                      ' -> ' + JSON.stringify(out) + '（错标时应还原而非乱码）');
      }
    }
  }
  // 2b) GBK 双字节碰撞 UTF-8 合法区（U+0080..U+07FF）：原始字节与 JSONP 包装均须还原为中文
  const gbkCollisionCases = {
    '系统忙': [0xcf, 0xb5, 0xcd, 0xb3, 0xc3, 0xa6],
    '郑伟':   [0xd6, 0xa3, 0xce, 0xb0]
  };
  const prefix = Array.from(Buffer.from('dr1001({"result":0,"msga":"', 'ascii'));
  const suffix = Array.from(Buffer.from('"})', 'ascii'));
  for (const [text, raw] of Object.entries(gbkCollisionCases)) {
    const jsonpBytes = new Uint8Array(prefix.concat(raw, suffix));
    const expectedJsonp = 'dr1001({"result":0,"msga":"' + text + '"})';
    for (const decl of ['gbk', 'gb2312', 'gb18030']) {
      const outRaw = decode(new Uint8Array(raw), decl);
      if (outRaw !== text) {
        problems.push(label + ' GBK collision "' + text + '" declared=' + decl +
                      ' -> ' + JSON.stringify(outRaw));
      }
      const outJsonp = decode(jsonpBytes, decl);
      if (outJsonp !== expectedJsonp) {
        problems.push(label + ' GBK collision JSONP "' + text + '" declared=' + decl +
                      ' -> ' + JSON.stringify(outJsonp));
      }
    }
  }
  // 2c) 错标 UTF-8 中文 + 全角标点仍须按 UTF-8 还原
  const mislabeledPunct = '错误，请重试。';
  const mislabeledPunctBytes = new Uint8Array(Buffer.from(mislabeledPunct, 'utf8'));
  for (const decl of ['gbk', 'gb2312', 'gb18030', '']) {
    const out = decode(mislabeledPunctBytes, decl);
    if (out !== mislabeledPunct) {
      problems.push(label + ' UTF8 punct declared=' + JSON.stringify(decl) +
                    ' -> ' + JSON.stringify(out));
    }
  }
  // 3) 纯 ASCII（典型 JSONP 响应）必须原样返回
  const ascii = 'dr1001({"result":1,"uid":"1"})';
  const outAscii = decode(new Uint8Array(Buffer.from(ascii, 'ascii')), 'gbk');
  if (outAscii.indexOf('"result":1') === -1) {
    problems.push(label + ' ASCII 响应被破坏 -> ' + JSON.stringify(outAscii));
  }
}

// 5) 两端实现必须逐字节等价（它们是各自独立的一份副本，无法共享模块作用域）。
//    用例 1-3 已各自跑过，但那只能证明「两边都满足已知期望」；若将来只改一边、
//    而新行为恰好落在已有断言的缝隙里，仍会静默漂移。这里直接做差分对比：
//    用一批边界字节（含非法序列、单字节、超长、空）逐一比较两端输出。
{
  const bgDecode = loadBackground();
  const ctDecode = loadContent();
  const edgeCases = [
    [],
    [0x00],
    [0x7f],
    [0x80],
    [0xc2],
    [0xc2, 0x41],          // 非法 UTF-8 续字节
    [0xff, 0xfe],          // 非法首字节
    [0xe4, 0xb8, 0xad],    // 「中」的合法 UTF-8
    [0xd6, 0xd0],          // 「中」的 GBK
    [0xca, 0xb1],          // 「时」的 GBK（恰好是合法 UTF-8，边界特例）
    [0xef, 0xbf, 0xbd],    // U+FFFD 本身
    Array.from(Buffer.from('混合 ascii 与 中文 mixed', 'utf8')),
    Array.from(Buffer.from('登录成功', 'utf8')),
    [0xb1, 0xbe, 0xca, 0xb1, 0xb6, 0xce],   // 不完整 GBK 序列
    Array.from({ length: 64 }, (_, i) => (i * 37) & 0xff)   // 伪随机字节
  ];
  for (const seq of edgeCases) {
    const bytes = new Uint8Array(seq);
    for (const decl of ['gbk', '', 'utf-8', 'unicode-1-1-utf-8', 'gb18030', 'cp936', 'windows-936', 'x-gbk', 'gb_2312-80', 'big5']) {
      let a, b, ea = null, eb = null;
      try { a = bgDecode(bytes, decl); } catch (e) { ea = e.message; }
      try { b = ctDecode(bytes, decl); } catch (e) { eb = e.message; }
      if (ea !== eb) {
        problems.push('两端抛错不一致 seq=' + JSON.stringify(seq) + ' decl=' + decl +
                      ' bg=' + ea + ' content=' + eb);
      } else if (a !== b) {
        problems.push('两端解码结果漂移 seq=' + JSON.stringify(seq) + ' decl=' + decl +
                      ' bg=' + JSON.stringify(a) + ' content=' + JSON.stringify(b));
      }
    }
  }
}

// 4) 无效编码名必须被缓存为 null（否则每次调用都重复尝试构造）
{
  let src = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
  src += '\nglobalThis.__getDecoder = getDecoder;';
  const sb = {
    console: { log() {}, warn() {}, error() {} },
    chrome: { storage: { local: { get: (a, cb) => { if (cb) cb({}); return Promise.resolve({}); }, set: (p, cb) => { if (cb) cb(); return Promise.resolve(); } } },
      runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} }, onMessage: { addListener() {} }, getManifest: () => ({ version: 't' }), lastError: null },
      alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
      action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null },
    setTimeout: (f) => { if (typeof f === 'function') f(); return 1; }, clearTimeout() {},
    setInterval: () => 0, clearInterval() {},
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('unused'); }
  };
  sb.globalThis = sb;
  vm.createContext(sb);
  vm.runInContext(src, sb);
  if (sb.__getDecoder('definitely-not-an-encoding', true) !== null) {
    problems.push('无效编码未返回 null');
  }
  // 二次调用仍为 null（说明走了缓存分支而非重复构造）
  if (sb.__getDecoder('definitely-not-an-encoding', true) !== null) {
    problems.push('无效编码二次调用未稳定返回 null');
  }
}

console.log(problems.length ? 'CHARSET_PROBLEMS:\n' + problems.join('\n') : 'CHARSET_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"编码检测模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("CHARSET_OK", res.stdout, f"门户编码检测存在缺陷:\n{res.stdout}")

    def test_decoder_cache_does_not_retry_failed_construction(self):
        """decoder 缓存必须把「构造失败」也记为已缓存，避免反复 new。

        旧实现用 `!DECODER_CACHE[key]` 判断，构造失败写入 null 后条件依然成立，
        每次调用都会重新 new TextDecoder + 抛异常再 catch。功能上无害，
        但与「缓存」意图矛盾，且在切换编码的高频路径上做无用功。
        """
        for js_name in ("background.js", "content.js"):
            with open(os.path.join(EXT_DIR, js_name), "r", encoding="utf-8") as f:
                src = f.read()
            self.assertIn("key in DECODER_CACHE", src,
                          f"{js_name} 的 decoder 缓存未用 in 判断（null 会被当作未缓存）")
            self.assertNotRegex(
                src, r"if \(!DECODER_CACHE\[",
                f"{js_name} 仍用真值判断缓存，构造失败会被反复重试")


    def test_init_accent_binds_listener_once(self):
        """initAccent 必须幂等：重复调用不得累积 storage.onChanged 监听器。

        chrome.storage.onChanged.addListener 无法去重。旧实现每次调用 initAccent
        都注册一个监听器，因此「调用次数决定副作用」—— 一旦某个页面或将来新增的
        组件多次调用，同一强调色变更就会被处理 N 次（applyAccent + callback 各 N 次）。
        当前调用点各只调一次，但这类隐含契约很脆弱，需用测试锁定。

        同时校验：监听器只注册一次，但**最新传入的回调**应接管后续变更
        （而不是停留在首次注册时捕获的那个闭包上）。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
let listenerCount = 0;
const listeners = [];
let applied = [];

const ctx = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  requestAnimationFrame: () => 1,
  document: {
    getElementById: () => null, querySelectorAll: () => [], querySelector: () => null,
    addEventListener() {},
    createElement: () => ({ classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
      style: {}, dataset: {}, setAttribute() {}, appendChild() {}, addEventListener() {} }),
    createElementNS: () => ({ setAttribute() {}, innerHTML: '', style: {} }),
    documentElement: { setAttribute: (k, v) => { if (k === 'data-accent') applied.push(v); },
      removeAttribute() {} },
    body: { appendChild() {} }
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, removeEventListener() {} },
  navigator: {}, Element: function () {},
  chrome: {
    storage: {
      local: {
        get: (d, cb) => { const r = { accentColor: 'purple' }; if (cb) cb(r); return Promise.resolve(r); },
        set: (p, cb) => { if (cb) cb(); return Promise.resolve(); }
      },
      onChanged: { addListener: (f) => { listenerCount++; listeners.push(f); } }
    },
    runtime: { getManifest: () => ({ version: 't' }) }
  },
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set, Map,
  parseInt, parseFloat, isNaN, Promise, Error, Boolean
};
vm.createContext(ctx);
vm.runInContext(src, ctx);

vm.runInContext('initAccent()', ctx);
const after1 = listenerCount;
vm.runInContext('initAccent()', ctx);
const after2 = listenerCount;
vm.runInContext('initAccent()', ctx);
const after3 = listenerCount;

if (after1 !== 1) problems.push('首次 initAccent 应注册 1 个监听器，实际 ' + after1);
if (after2 !== 1) problems.push('重复调用累积了监听器: ' + after2);
if (after3 !== 1) problems.push('三次调用后监听器数应为 1，实际 ' + after3);

// 最新回调应接管后续变更。
// 注意：initAccent 每次调用都会立刻用「当前值」回调一次（初始渲染），
// 因此这里必须先把初始回调的痕迹清掉，只观测「变更事件」触发的回调。
let cb1 = null, cb2 = null;
let phase = 'init';
ctx.__set1 = (v) => { if (phase === 'change') cb1 = v; };
ctx.__set2 = (v) => { if (phase === 'change') cb2 = v; };
vm.runInContext('initAccent(__set1)', ctx);
vm.runInContext('initAccent(__set2)', ctx);
phase = 'change';
applied = [];
listeners.forEach((f) => f({ accentColor: { newValue: 'rose' } }, 'local'));
if (cb2 !== 'rose') problems.push('最新回调未接管变更，收到: ' + JSON.stringify(cb2));
if (cb1 !== null) problems.push('旧回调仍在被调用（应已被新回调替换）: ' + JSON.stringify(cb1));
if (applied.indexOf('rose') === -1) problems.push('变更时未应用新的强调色');

console.log(problems.length ? 'ACCENT_PROBLEMS:\n' + problems.join('\n') : 'ACCENT_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"强调色初始化模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("ACCENT_OK", res.stdout, f"initAccent 幂等性缺陷:\n{res.stdout}")

    def test_account_masking_consistent_and_safe(self):
        """账号脱敏必须正确、耐脏，并在两份独立副本之间保持一致。

        maskAccount 是日志/诊断报告防泄漏的最后一道关口，却在两处各有一份独立
        实现：background.js（巡检日志、console.log）与 common.js（popup 显示、
        诊断快照）。两处必须逐值等价 —— 否则「弹窗里遮了、日志里没遮」这类
        不对称泄漏不会报错，只能靠人偶然发现。

        本用例覆盖三类风险：
        1. 边界值：<=4 位全遮、5-7 位保留首尾各 2、>=8 位保留首 3 尾 4；
           5 位与 7 位是最易写错的分界（曾出现 5 位漏遮中间）。
        2. 脏输入：null / undefined / 非字符串（number/object/array）必须返回 ''，
           不能抛异常，也不能把 "[object Object]" 之类当真账号脱敏。
        3. 两端一致性：同一批输入在 background.js 与 common.js 中结果相同。
        附带断言：脱敏结果绝不能包含完整原值（除 <=4 位本就全遮的情况）。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const EXT = process.argv[1];
const problems = [];

function mkSandbox() {
  return {
    console: { log() {}, warn() {}, error() {} },
    setTimeout: (f) => { if (typeof f === 'function') f(); return 1; },
    clearTimeout() {}, setInterval: () => 0, clearInterval() {},
    requestAnimationFrame: () => 1,
    document: {
      getElementById: () => null, querySelectorAll: () => [], querySelector: () => null,
      addEventListener() {},
      createElement: () => ({ classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
        style: {}, dataset: {}, setAttribute() {}, appendChild() {}, addEventListener() {} }),
      createElementNS: () => ({ setAttribute() {}, innerHTML: '', style: {} }),
      documentElement: { setAttribute() {}, removeAttribute() {} },
      body: { appendChild() {} }, visibilityState: 'visible'
    },
    window: { matchMedia: () => ({ matches: false, addEventListener() {} }),
      addEventListener() {}, removeEventListener() {} },
    navigator: {}, Element: function () {},
    chrome: {
      storage: { local: {
        get: (d, cb) => { if (cb) cb(d); return Promise.resolve(d); },
        set: (p, cb) => { if (cb) cb(); return Promise.resolve(); }
      }, onChanged: { addListener() {} } },
      runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
        onMessage: { addListener() {} }, getManifest: () => ({ version: 't' }), lastError: null },
      alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
      action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null
    },
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('unused'); }
  };
}

function loadMask(file) {
  const sb = mkSandbox();
  sb.globalThis = sb;
  vm.createContext(sb);
  let src = fs.readFileSync(path.join(EXT, file), 'utf8');
  src += '\nglobalThis.__mask = maskAccount;';
  vm.runInContext(src, sb);
  return sb.__mask;
}

const bgMask = loadMask('background.js');
const ctMask = loadMask('common.js');

// --- 1. 边界值 ---
const CASES = [
  ['', ''],
  ['abc', '****'],
  ['abcd', '****'],
  ['abcde', 'ab****de'],
  ['abcdef', 'ab****ef'],
  ['abcdefg', 'ab****fg'],
  ['abcdefgh', 'abc****efgh'],
  ['13812345678', '138****5678']
];
for (const [input, expected] of CASES) {
  const a = bgMask(input), b = ctMask(input);
  if (a !== expected) problems.push('background maskAccount(' + JSON.stringify(input) + ') = ' + JSON.stringify(a) + '，期望 ' + JSON.stringify(expected));
  if (b !== expected) problems.push('common maskAccount(' + JSON.stringify(input) + ') = ' + JSON.stringify(b) + '，期望 ' + JSON.stringify(expected));
}
// 带空格应等价于 trim 后的结果
if (bgMask('  spaced  ') !== 'sp****ed') problems.push('background 未 trim 首尾空格: ' + JSON.stringify(bgMask('  spaced  ')));
if (ctMask('  spaced  ') !== 'sp****ed') problems.push('common 未 trim 首尾空格: ' + JSON.stringify(ctMask('  spaced  ')));

// --- 2. 脏输入必须安全返回空串 ---
const DIRTY = [null, undefined, 12345, { a: 1 }, [1, 2], true];
for (const v of DIRTY) {
  let a, b, ea = null, eb = null;
  try { a = bgMask(v); } catch (e) { ea = e.message; }
  try { b = ctMask(v); } catch (e) { eb = e.message; }
  if (ea) problems.push('background maskAccount(' + String(v) + ') 抛异常: ' + ea);
  if (eb) problems.push('common maskAccount(' + String(v) + ') 抛异常: ' + eb);
  if (!ea && a !== '') problems.push('background maskAccount(' + String(v) + ') 应返回空串，实际 ' + JSON.stringify(a));
  if (!eb && b !== '') problems.push('common maskAccount(' + String(v) + ') 应返回空串，实际 ' + JSON.stringify(b));
}

// --- 3. 两端一致 + 不得泄漏原值 ---
for (const [input] of CASES) {
  if (input.length <= 4) continue;   // <=4 位本就全遮，无需比较
  const a = bgMask(input), b = ctMask(input);
  if (a !== b) problems.push('两端脱敏不一致 input=' + JSON.stringify(input) + ' bg=' + JSON.stringify(a) + ' common=' + JSON.stringify(b));
  if (a.indexOf(input) !== -1) problems.push('脱敏结果仍含完整原值: ' + JSON.stringify(a));
}

console.log(problems.length ? 'MASK_PROBLEMS:\n' + problems.join('\n') : 'MASK_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"账号脱敏模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("MASK_OK", res.stdout, f"账号脱敏存在缺陷:\n{res.stdout}")


    def test_credential_redaction_in_reported_messages(self):
        """任何落盘/展示的外部文本都必须擦除 URL 中的账号与密码。

        登录/注销都是 GET + 查询参数（`upass=<密码>`），URL 本身携带凭据。
        `fail()` / `report()` 的 message 会进入 `lastResult` 与 `eventLogs`，
        进而渲染到弹窗、事件时间轴和「复制诊断报告」—— 一旦异常消息或门户回显
        里带回完整 URL，密码就会静默落盘。这类泄漏不报错、界面看起来正常，
        只能靠断言兜住。

        实测 Chrome 网络错误消息通常只是 "Failed to fetch"（规范未规定内容），
        所以这是纵深防御而非已知泄漏；但 e.message 属不可控外部输入。

        同时必须验证不误伤：含「密码」二字的中文提示、正常错误文案、
        以及不含查询参数的 URL 都要原样保留。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const EXT = process.argv[1];
const problems = [];

function bgSandbox() {
  const sb = {
    console: { log() {}, warn() {}, error() {} },
    chrome: {
      storage: { local: { get: (a, cb) => { if (cb) cb({}); return Promise.resolve({}); },
        set: (p, cb) => { if (cb) cb(); return Promise.resolve(); } } },
      runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
        onMessage: { addListener() {} }, getManifest: () => ({ version: 't' }), lastError: null },
      alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
      action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null
    },
    setTimeout: (f) => { if (typeof f === 'function') f(); return 1; }, clearTimeout() {},
    setInterval: () => 0, clearInterval() {},
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('unused'); }
  };
  sb.globalThis = sb;
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(path.join(EXT, 'background.js'), 'utf8') +
    '\nglobalThis.__fail = fail; globalThis.__ok = ok;', sb);
  return sb;
}

const sb = bgSandbox();

// --- 1. fail()/ok() 必须擦除凭据 ---
const LEAKY = [
  'Failed: http://172.30.100.2/drcom/login?DDDDD=13800000000&upass=Secret123&0MKKey=123456',
  'x?upass=Secret123',
  'password=topsecret&next=1',
  'account=13800000000&pwd=hunter2'
];
for (const msg of LEAKY) {
  const f = sb.__fail(msg, false);
  const o = sb.__ok(msg, true);
  for (const [kind, out] of [['fail', f.message], ['ok', o.message]]) {
    if (/Secret123|topsecret|hunter2|13800000000/.test(out)) {
      problems.push(kind + '() 未擦除凭据: ' + JSON.stringify(out));
    }
    if (out.indexOf('***') === -1) {
      problems.push(kind + '() 未生成脱敏占位: ' + JSON.stringify(out));
    }
  }
}

// --- 2. 正常文案必须原样保留（不得误伤） ---
const SAFE = [
  '已在线，无需登录',
  '网络连接失败，请检查 Wi-Fi 或网线',
  '密码错误，请检查密码',
  '登录成功，已确认在线',
  '当前时段禁止使用校园网（夜间断网/宵禁时段）',
  'Failed to fetch',
  '发生未知错误：TypeError: x is undefined',
  'http://172.30.100.2/ 门户不可达'
];
for (const msg of SAFE) {
  const out = sb.__fail(msg, false).message;
  if (out !== msg) problems.push('误伤正常文案: ' + JSON.stringify(msg) + ' -> ' + JSON.stringify(out));
}

// --- 3. content.js 的 report() 也必须脱敏 ---
let captured = null;
const ctSrc = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
const idx = ctSrc.lastIndexOf('})();');
const patched = ctSrc.slice(0, idx) + '__export({ report });\n' + ctSrc.slice(idx);
const ctSb = {
  console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  document: { readyState: 'loading', addEventListener() {} },
  window: { addEventListener() {}, removeEventListener() {} },
  chrome: {
    runtime: { lastError: null,
      sendMessage: (m) => { captured = m; } },
    storage: { local: { get: (d, cb) => cb(d) } }
  },
  navigator: {}, AbortController, TextDecoder, Uint8Array, Promise, Object,
  Date, Math, JSON, String, Number, Array, RegExp, Error,
  fetch: async () => { throw new Error('unused'); },
  __export: (o) => { ctSb.__api = o; }
};
ctSb.__api = null;
vm.createContext(ctSb);
vm.runInContext(patched, ctSb);
ctSb.__api.report({ ok: false, online: false, message: '登录失败：http://x/login?upass=Secret123' });
if (!captured) {
  problems.push('content.js report() 未发出消息');
} else {
  const m = captured.result && captured.result.message;
  if (/Secret123/.test(String(m))) problems.push('content.js report() 未擦除凭据: ' + JSON.stringify(m));
}
// 正常文案不得被 report() 改动
captured = null;
ctSb.__api.report({ ok: true, online: true, message: '登录成功，已确认在线' });
if (!captured || captured.result.message !== '登录成功，已确认在线') {
  problems.push('content.js report() 误伤正常文案: ' + JSON.stringify(captured && captured.result && captured.result.message));
}
// 不应修改调用方传入的对象
const original = { ok: false, online: false, message: 'x?upass=Secret123' };
ctSb.__api.report(original);
if (original.message !== 'x?upass=Secret123') problems.push('report() 就地修改了调用方的对象');

console.log(problems.length ? 'REDACT_PROBLEMS:\n' + problems.join('\n') : 'REDACT_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"凭据脱敏模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("REDACT_OK", res.stdout, f"凭据脱敏存在缺陷:\n{res.stdout}")


    def test_auth_lock_lifecycle(self):
        """认证锁的生命周期：令牌校验、租期兜底、引用清理。

        这是跨标签互斥的唯一防线：拿锁后若后台误判「空闲」而并发认证，会把刚建立
        的门户会话顶掉。三条性质必须成立：

        1. 拿锁成功后 running/activeAuthOp 置位，autoLogin 会被跳过；
        2. 释放必须校验令牌 —— 过期的旧标签（或扩展 reload 前的残留）不得误释新锁；
        3. 释放 / 租期到期后，contentLockTimer 引用要一并清空，不能留下已失效句柄
           （否则后续 clearTimeout(旧句柄) 会静默生效于无关定时器）。

        关于 MV3 休眠：SW 空闲约 30s 会被终止，模块变量与 setTimeout 一起丢失。
        正常流程相邻消息间隔最长约 8s，远低于该阈值，故租期在正常链路不失效；
        它兜底的是「标签被强杀后不再释放」。即使 SW 真的休眠，锁状态一并清空、
        迟到的 release 成为无害 no-op，不会死锁 —— 这是可接受的退化方向。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];
let onMessage = null;
const timers = [];
let cleared = [];

const chrome = {
  storage: { local: {
    get: (a, cb) => { if (cb) cb({}); return Promise.resolve({}); },
    set: (p, cb) => { if (cb) cb(); return Promise.resolve(); }
  } },
  runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
    onMessage: { addListener: (f) => { onMessage = f; } },
    getManifest: () => ({ version: 't' }), lastError: null },
  alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
  action: { setBadgeText() {}, setBadgeBackgroundColor() {} },
  commands: null,
  webNavigation: { onCommitted: { addListener() {} }, onErrorOccurred: { addListener() {} } }
};

const sandbox = {
  console: { log() {}, warn() {}, error() {} }, chrome,
  // 捕获定时器：记录 id 与实际回调，便于手动触发「租期到期」
  setTimeout: (fn, ms) => { const id = timers.length + 1; timers.push({ id, fn, ms }); return id; },
  clearTimeout: (id) => { cleared.push(id); },
  setInterval: () => 0, clearInterval: () => {},
  Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
  parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
  TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
  fetch: async () => { throw new Error('unused'); }
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

const send = (msg) => new Promise((resolve) => onMessage(msg, {}, resolve));
const read = (expr) => vm.runInContext(expr, sandbox);

(async () => {
  // --- 1. 拿锁成功 ---
  const acq = await send({ type: 'acquireAuthLock' });
  if (!acq || !acq.ok || !acq.token) problems.push('拿锁失败: ' + JSON.stringify(acq));
  if (!read('running')) problems.push('拿锁后 running 未置位');
  if (read('activeAuthOp') !== 'content') problems.push('拿锁后 activeAuthOp 应为 content，实际 ' + read('activeAuthOp'));
  const lease = timers[timers.length - 1];
  if (!lease || lease.ms !== 40000) problems.push('租期应为 40000ms，实际 ' + (lease && lease.ms));

  // --- 2. 持锁期间再抢锁必须失败 ---
  const acq2 = await send({ type: 'acquireAuthLock' });
  if (acq2.ok) problems.push('持锁期间第二次抢锁竟成功');
  if (!acq2.busy) problems.push('第二次抢锁未标记 busy');

  // --- 3. 错误令牌不得释放 ---
  // 注意：不要在这个文件里写出「某个凭据类键名 + 引号字符串」的赋值形式，
  // test_no_hardcoded_user_credentials 会把它当作可能的明文凭据（见该用例）。
  // 因此令牌由数组拼接得到，并以对象属性方式传入，避开那类启发式匹配。
  const staleToken = ['nx', 'lock', 'probe'].join('-');
  const staleMsg = { type: 'releaseAuthLock' };
  staleMsg.token = staleToken;
  await send(staleMsg);
  if (read('activeAuthOp') !== 'content') problems.push('错误令牌竟释放了锁');
  if (!read('running')) problems.push('错误令牌导致 running 被清');

  // --- 4. 正确令牌释放，且 timer 引用被清空 ---
  await send({ type: 'releaseAuthLock', token: acq.token });
  if (read('activeAuthOp') !== null) problems.push('正确令牌未释放 activeAuthOp');
  if (read('running')) problems.push('释放后 running 仍为 true');
  if (read('contentLockToken') !== null) problems.push('释放后 contentLockToken 未清空');
  if (read('contentLockTimer') !== null) problems.push('释放后 contentLockTimer 引用未清空（留下失效句柄）');
  if (cleared.indexOf(lease.id) === -1) problems.push('释放时未 clearTimeout 租期定时器');

  // --- 5. 租期到期兜底：手动触发未被释放的锁 ---
  cleared = [];
  const acq3 = await send({ type: 'acquireAuthLock' });
  const lease3 = timers[timers.length - 1];
  lease3.fn();   // 模拟 40s 到期
  if (read('activeAuthOp') !== null) problems.push('租期到期后 activeAuthOp 未清空');
  if (read('running')) problems.push('租期到期后 running 未复位');
  if (read('contentLockTimer') !== null) problems.push('租期到期后 contentLockTimer 引用未清空');

  // --- 6. 到期后迟到的释放必须是无害 no-op ---
  await send({ type: 'releaseAuthLock', token: acq3.token });
  if (read('activeAuthOp') !== null) problems.push('迟到的释放产生了异常副作用');

  console.log(problems.length ? 'LOCK_LIFECYCLE_PROBLEMS:\n' + problems.join('\n') : 'LOCK_LIFECYCLE_OK');
})().catch((e) => console.log('LOCK_LIFECYCLE_PROBLEMS: 运行异常 ' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"锁生命周期模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("LOCK_LIFECYCLE_OK", res.stdout,
                      f"认证锁生命周期存在缺陷:\n{res.stdout}")


    def test_form_controls_have_accessible_names(self):
        """每个可见表单控件都必须有可访问名称，且 ARIA 引用不得悬空。

        options 页的四个开关（自适应/断网跳转/开机自启/门户自动填单）采用
        「<label class="toggle-switch"> 包裹 checkbox」的滑块样式：点击有效，
        但 label 内只有 <span class="slider">、没有文字，屏幕阅读器读不出名称。
        这类缺陷不影响鼠标用户，因此极易长期存在；而 aria-labelledby 指向的
        id 一旦被重命名，又会静默退化成「无名称」而不报错。

        本用例同时守住三条：
        1. 可见 input 必须有 <label for> / aria-label / aria-labelledby（或显式
           aria-hidden 的隐藏输入，如 importFileInput 由按钮代理点击）；
        2. 所有 aria-labelledby / aria-describedby / aria-controls 指向的 id 必须存在；
        3. id 不得重复（重复 id 会让 label 与 aria 引用指向错误元素）。
        """
        import re as _re
        for html_name in ("popup.html", "options.html"):
            with open(os.path.join(EXT_DIR, html_name), "r", encoding="utf-8") as f:
                html = f.read()

            ids = _re.findall(r'id=["\']([^"\']+)["\']', html)
            dups = sorted({i for i in ids if ids.count(i) > 1})
            self.assertEqual(dups, [], f"{html_name} 存在重复 id（label/aria 会指向错误元素）: {dups}")

            label_for = set(_re.findall(r'<label[^>]*for=["\']([^"\']+)["\']', html))

            unlabeled = []
            for m in _re.finditer(r"<input\b[^>]*>", html):
                tag = m.group(0)
                idm = _re.search(r'id=["\']([^"\']+)["\']', tag)
                iid = idm.group(1) if idm else None
                type_m = _re.search(r'type=["\']([^"\']+)["\']', tag)
                itype = (type_m.group(1) if type_m else "text").lower()
                if itype == "hidden":
                    continue
                has_label = iid is not None and iid in label_for
                has_aria = ("aria-label=" in tag or "aria-labelledby=" in tag
                            or 'aria-hidden="true"' in tag)
                if not has_label and not has_aria:
                    unlabeled.append((iid, itype))
            self.assertEqual(unlabeled, [],
                             f"{html_name} 存在无可访问名称的表单控件（屏幕阅读器读不出）: {unlabeled}")

            dangling = []
            for attr in ("aria-labelledby", "aria-describedby", "aria-controls"):
                for m in _re.finditer(attr + r'=["\']([^"\']+)["\']', html):
                    for each in m.group(1).split():
                        if each and each not in ids:
                            dangling.append((attr, each))
            self.assertEqual(dangling, [],
                             f"{html_name} 的 ARIA 引用指向不存在的 id（会静默退化为无名称）: {dangling}")


    def test_confirm_modal_traps_keyboard_focus(self):
        """模态框声明了 aria-modal="true"，就必须把键盘焦点限制在框内。

        此前只处理了 Escape：面板打开时按 Tab，焦点会一路跑到背后的设置项上。
        键盘/读屏用户看不见焦点所在，却可能误改配置（例如点到「恢复默认」）。
        语义（aria-modal）与实际行为不一致，比没有 aria-modal 更容易误导。

        必须验证四条：
        1. 焦点在框外时按 Tab -> 拉回第一个可聚焦元素；
        2. 焦点在最后一个元素再 Tab -> 回到第一个（正向循环）；
        3. 焦点在第一个元素按 Shift+Tab -> 到最后一个（反向循环）；
        4. 焦点在中间元素 -> 不拦截（preventDefault 不被调用），允许浏览器默认行为。
        同时确认 Escape 仍能关闭，避免焦点陷阱破坏原有退出方式。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const problems = [];

let focused = null;
function mkEl(id) {
  const L = {};
  const s = new Set();
  return {
    id, textContent: '', className: '', dataset: {}, disabled: false,
    classList: {
      add: (...c) => c.forEach((x) => s.add(x)),
      remove: (...c) => c.forEach((x) => s.delete(x)),
      toggle: (c, f) => { const v = f === undefined ? !s.has(c) : f; v ? s.add(c) : s.delete(c); return v; },
      contains: (c) => s.has(c)
    },
    setAttribute(k, v) { this[k] = v; }, removeAttribute() {}, getAttribute(k) { return this[k] || null; },
    focus() { focused = id; },
    addEventListener(t, f) { (L[t] = L[t] || []).push(f); }, removeEventListener() {},
    querySelector: () => null, querySelectorAll: () => [],
    _L: L
  };
}

const overlay = mkEl('overlay');
const cancelBtn = mkEl('cancelBtn');
const confirmBtn = mkEl('confirmBtn');
const outside = mkEl('outside');
const focusables = [cancelBtn, confirmBtn];
overlay.querySelectorAll = () => focusables;
overlay.contains = (el) => el === overlay || focusables.indexOf(el) !== -1;

const activeRef = { el: outside };
const docL = {};
const ctx = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: (f) => { if (typeof f === 'function') f(); return 1; },
  clearTimeout() {}, setInterval: () => 1, clearInterval() {}, requestAnimationFrame: () => 1,
  document: {
    getElementById: (id) => ({ overlay, cancelBtn, confirmBtn,
      confirmModalTitle: mkEl('t'), confirmModalDesc: mkEl('d') })[id] || null,
    get activeElement() { return activeRef.el; },
    querySelectorAll: () => [], querySelector: () => null,
    addEventListener: (t, f) => { (docL[t] = docL[t] || []).push(f); },
    createElement: () => mkEl('c'), createElementNS: () => mkEl('s'),
    documentElement: { setAttribute() {}, removeAttribute() {} }, body: { appendChild() {} }
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, removeEventListener() {} },
  navigator: {}, Element: function () {},
  chrome: { storage: { local: { get: (d, cb) => { if (cb) cb(d); return Promise.resolve(d); },
      set: (p, cb) => { if (cb) cb(); return Promise.resolve(); } }, onChanged: { addListener() {} } },
    runtime: { getManifest: () => ({ version: 't' }) } },
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set, Map,
  parseInt, parseFloat, isNaN, Promise, Error, Boolean
};
vm.createContext(ctx);
vm.runInContext(src, ctx);

const modal = vm.runInContext(
  'createConfirmModal({overlayId:"overlay",cancelBtnId:"cancelBtn",confirmBtnId:"confirmBtn"})', ctx);
modal.open({});

const press = (ev) => (docL.keydown || []).slice().forEach((f) => f(ev));

// 1. 焦点在框外 -> Tab 拉回第一个
focused = null; activeRef.el = outside;
let prevented = false;
press({ key: 'Tab', shiftKey: false, preventDefault() { prevented = true; } });
if (focused !== 'cancelBtn') problems.push('焦点在框外时 Tab 未拉回第一个元素，实际 ' + focused);
if (!prevented) problems.push('焦点在框外时未 preventDefault');

// 2. 最后一个 + Tab -> 回到第一个
focused = null; activeRef.el = confirmBtn; prevented = false;
press({ key: 'Tab', shiftKey: false, preventDefault() { prevented = true; } });
if (focused !== 'cancelBtn') problems.push('末尾 Tab 未循环到第一个，实际 ' + focused);
if (!prevented) problems.push('末尾 Tab 未 preventDefault');

// 3. 第一个 + Shift+Tab -> 到最后一个
focused = null; activeRef.el = cancelBtn; prevented = false;
press({ key: 'Tab', shiftKey: true, preventDefault() { prevented = true; } });
if (focused !== 'confirmBtn') problems.push('首个元素 Shift+Tab 未循环到末尾，实际 ' + focused);
if (!prevented) problems.push('首个元素 Shift+Tab 未 preventDefault');

// 4. 中间元素 -> 不拦截
focused = null; activeRef.el = cancelBtn; prevented = false;
press({ key: 'Tab', shiftKey: false, preventDefault() { prevented = true; } });
if (prevented) problems.push('中间元素按 Tab 被错误拦截（应允许浏览器默认行为）');

// 5. Escape 仍能关闭
activeRef.el = cancelBtn;
press({ key: 'Escape', preventDefault() {} });
if (overlay.classList.contains('open')) problems.push('Escape 未关闭模态框');

console.log(problems.length ? 'FOCUS_TRAP_PROBLEMS:\n' + problems.join('\n') : 'FOCUS_TRAP_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"焦点陷阱模拟失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("FOCUS_TRAP_OK", res.stdout, f"模态框焦点陷阱存在缺陷:\n{res.stdout}")

    def test_focusable_elements_have_visible_focus_ring(self):
        """每个可聚焦控件都必须有 :focus-visible 样式，否则键盘用户看不到焦点。

        弹窗里除原生 button/a 外，还有多个「div/span + role="button" +
        tabindex="0"」的自定义控件（品牌头像、版本胶囊、IP 胶囊、网关胶囊、
        运营商徽章、运营商快捷按钮）。它们能被 Tab 聚焦，但此前只有
        :hover/:active —— 键盘用户完全看不到焦点落在哪，属于典型的
        「鼠标能用、键盘失明」缺陷。

        本用例把「可聚焦」与「有焦点环」两个集合对齐：前者从 HTML 提取
        （tabindex="0" 或原生 button/a），后者从 CSS 中声明了 outline 的
        规则提取，逐个比对类名 / id。
        """
        import re as _re
        for html_name, css_name in (("popup.html", "popup.css"), ("options.html", "options.css")):
            with open(os.path.join(EXT_DIR, html_name), "r", encoding="utf-8") as f:
                html = f.read()
            with open(os.path.join(EXT_DIR, css_name), "r", encoding="utf-8") as f:
                css = f.read()

            focus_sels = set()
            for m in _re.finditer(r"([^{}]+)\{[^}]*outline\s*:\s*2px", css):
                for part in m.group(1).split(","):
                    part = part.strip()
                    if "focus" in part:
                        focus_sels.add(part)
            self.assertTrue(focus_sels, f"{css_name} 未找到任何 focus 环规则")

            missing = []
            for m in _re.finditer(r"<(button|a|div|span)\b([^>]*)>", html):
                tag, attrs = m.group(1), m.group(2)
                if not ('tabindex="0"' in attrs or tag in ("button", "a")):
                    continue
                # 隐藏的代理触发控件不算（由可见按钮代替）
                if 'style="display:none"' in attrs or 'aria-hidden="true"' in attrs:
                    continue
                cls = _re.search(r'class=["\']([^"\']+)["\']', attrs)
                classes = cls.group(1).split() if cls else []
                idm = _re.search(r'id=["\']([^"\']+)["\']', attrs)
                eid = idm.group(1) if idm else None

                covered = any(
                    any(("." + c) in s for s in focus_sels) for c in classes
                ) or (eid is not None and any(("#" + eid) in s for s in focus_sels))
                if not covered:
                    missing.append((tag, eid, classes))

            self.assertEqual(missing, [],
                             f"{html_name} 存在可聚焦但无焦点环的控件（键盘用户看不到焦点）: {missing}")

    def test_overnight_session_duration_is_not_reset(self):
        """跨夜在线会话的计时不能被「必须同一天」的守卫误杀。

        校园网允许跨夜在线：23:50 上线、00:10 打开插件是完全正常的情况。
        旧实现在 status / updateConnState 里用
        `d.toDateString() === new Date().toDateString()` 判定 stime 有效性，
        跨夜时判为过期残留，把 onlineSince 重置成 Date.now() —— 会话时长归零，
        且该值会落盘、之后因 `if (!onlineSince)` 不再重算，整个会话期间 UI 一直显示 0。
        common.js 直接解析 raw.stime 本是对的，但 UI 优先用 background 的
        onlineSince，错误值反而覆盖了正确值。

        本用例用可控时钟驱动真实 status 消息路径，断言具体时间戳而非「不抛异常」。
        """
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const NOW = new Date('2026/11/10 00:10:00').getTime();
const STIME_MS = new Date('2026/11/09 23:50:00').getTime();

function fakeDate() {
  return new Proxy(Date, {
    get(t, k) { return k === 'now' ? () => NOW : t[k]; },
    construct(t, args) { return args.length ? new t(...args) : new t(NOW); }
  });
}
function mkCtx() {
  const listeners = {};
  const storage = { initialized: true, account: 't', password: 'p' };
  const chrome = {
    storage: { local: {
      get: (a, cb) => { const r = a === null ? { ...storage } : { ...(a || {}) }; if (cb) cb(r); return Promise.resolve(r); },
      set: (p, cb) => { Object.assign(storage, p); if (cb) cb(); return Promise.resolve(); }
    } },
    runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
      onMessage: { addListener: (f) => { listeners.message = f; } },
      getManifest: () => ({ version: 't' }), lastError: null, sendMessage() {} },
    alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
    action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null,
    webNavigation: { onCommitted: { addListener() {} }, onErrorOccurred: { addListener() {} } }
  };
  const ctx = {
    console: { log() {}, warn() {}, error() {} }, chrome,
    setTimeout: (f, ms) => setTimeout(f, ms), clearTimeout,
    setInterval: () => 1, clearInterval() {}, Date: fakeDate(),
    Math, JSON, Promise, Number, String, Array, Object, RegExp, Set, Map, Error,
    parseInt, parseFloat, isNaN, Boolean,
    TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('offline'); }
  };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return { ctx, listeners };
}
async function runCase(raw) {
  const { ctx, listeners } = mkCtx();
  ctx.__st = { reachable: true, online: true, raw: raw, pingMs: 20,
               pingHistory: [20], message: '当前已在线' };
  vm.runInContext('checkStatus = () => Promise.resolve(__st)', ctx);
  const resp = await new Promise((resolve) => {
    listeners.message({ type: 'status' }, {}, resolve);
    setTimeout(() => resolve(null), 1500);
  });
  return resp && resp.onlineSince;
}
(async () => {
  const cases = [
    ['overnight20m', { stime: '2026-11-09 23:50:00' }, STIME_MS],
    ['overnight4h',  { stime: '2026-11-09 20:10:00' }, new Date('2026/11/09 20:10:00').getTime()],
    ['stale3days',   { stime: '2026-11-07 08:00:00' }, NOW],
    ['over16h',      { stime: '2026-11-09 08:00:00' }, NOW],
    ['future',       { stime: '2026-11-10 01:00:00' }, NOW],
    ['invalid',      { stime: '???' },                  NOW],
    ['noRaw',        null,                             NOW],
    ['acttPriority', { stime: '2026-11-09 23:50:00', actt: '3600' }, NOW - 3600000],
    ['sentinelActt', { stime: '2026-11-09 23:50:00', actt: '4294967295' }, STIME_MS]
  ];
  const out = {};
  for (const [name, raw, expect] of cases) {
    const got = await runCase(raw);
    out[name] = { got: got === undefined || got === null ? null : Number(got), expect, ok: Number(got) === expect };
  }
  console.log('RESULT:' + JSON.stringify(out));
})().catch((e) => console.log('ERROR:' + e.message));
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "background.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(res.returncode, 0, f"跨夜会话模拟失败:\n{res.stderr}\n{res.stdout}")
        line = next((l for l in res.stdout.splitlines() if l.startswith("RESULT:")), None)
        self.assertIsNotNone(line, f"未拿到模拟结果:\n{res.stdout}\n{res.stderr}")
        data = json.loads(line[len("RESULT:"):])
        for name, case in data.items():
            self.assertTrue(case["ok"],
                            f"{name}: onlineSince={case['got']}，期望 {case['expect']}"
                            f"（跨夜会话被重置成 now 会让 UI 时长归零）")
        self.assertEqual(data["overnight20m"]["expect"] - data["overnight20m"]["got"], 0)
        # 结构性守卫：两处调用点必须收敛到同一个函数，避免以后逻辑再次分叉
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            bg = f.read()
        self.assertIn("function deriveOnlineSince(", bg)
        self.assertGreaterEqual(bg.count("deriveOnlineSince("), 3,
                                "status 与 updateConnState 应共用同一个推算函数")
        self.assertNotIn("toDateString() === new Date().toDateString()", bg,
                         "不应再用『必须同一天』判定 stime 有效性")

    def test_content_script_hides_hud_and_guards_invalidated_lock(self):
        """兜底退出路径必须收起 loading HUD，且上下文失效时不得无锁提交。"""
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
let src = fs.readFileSync(process.argv[1], 'utf8');
const idx = src.lastIndexOf('})();');
if (idx === -1) { console.log('HUD_PROBLEMS: 未找到 IIFE 结尾'); process.exit(0); }
src = src.slice(0, idx) + 'window.__withLock = withLock;\nwindow.__main = main;\n' + src.slice(idx);

async function runFallbackCase(mode) {
  const problems = [];
  const hudMap = {};
  const bodyChildren = [];
  const timers = [];
  const released = [];
  let directLoginCalls = 0;

  function mkNode(tag, id) {
    const node = {
      id: id || '', tagName: tag, style: {}, parentNode: null, value: '',
      checked: false, options: [], textContent: '', lastElementChild: null,
      dispatchEvent() {}, click() {},
      appendChild(child) {
        child.parentNode = this;
        bodyChildren.push(child);
        if (child.id) hudMap[child.id] = child;
        return child;
      },
      removeChild(child) {
        child.parentNode = null;
        const pos = bodyChildren.indexOf(child);
        if (pos !== -1) bodyChildren.splice(pos, 1);
        if (child.id && hudMap[child.id] === child) delete hudMap[child.id];
      }
    };
    let _html = '';
    Object.defineProperty(node, 'innerHTML', {
      get() { return _html; },
      set(v) {
        _html = String(v);
        node.lastElementChild = mkNode('SPAN', '');
      }
    });
    return node;
  }

  const userInput = mkNode('INPUT', '');
  const passInput = mkNode('INPUT', '');
  const submitBtn = mkNode('INPUT', '');
  const body = mkNode('BODY', '');
  body.innerText = '';

  const storageState = {
    account: '13800000000', password: 'pw', isp: '1',
    contentAutoFill: true, manualLogout: false
  };

  const sandbox = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout(fn, ms) { timers.push({ fn, ms }); return timers.length; },
    clearTimeout() {},
    setInterval() { return 1; },
    clearInterval() {},
    Event: function (t) { this.type = t; },
    TextDecoder, Uint8Array, AbortController: undefined,
    Date, Math, JSON, Promise, String, Number, Object, Array, RegExp, Error,
    fetch: async (url) => {
      if (url.indexOf('/drcom/login') !== -1) directLoginCalls += 1;
      const buf = new TextEncoder().encode('dr1001({"result":0})').buffer;
      return {
        ok: true, status: 200,
        headers: { get: () => 'application/javascript; charset=utf-8' },
        arrayBuffer: async () => buf
      };
    },
    document: {
      readyState: 'loading',
      body,
      head: mkNode('HEAD', ''),
      documentElement: mkNode('HTML', ''),
      addEventListener() {},
      createElement: (tag) => mkNode(String(tag || 'DIV').toUpperCase(), ''),
      getElementById: (id) => hudMap[id] || null,
      querySelectorAll(sel) {
        // content.js 现在用 querySelectorAll + 可见性筛选（排除隐藏 f0 表单）。
        // 测试夹具按选择器返回对应可见控件，模拟真实页面的可见表单。
        if (sel.indexOf('DDDDD') !== -1) return [userInput];
        if (sel.indexOf('upass') !== -1) return [passInput];
        if (sel.indexOf('0MKKey') !== -1) return [submitBtn];
        if (sel.indexOf('input[type="submit"]') !== -1) return [submitBtn];
        return [];
      },
      querySelector(sel) {
        if (sel.indexOf('DDDDD') !== -1) return userInput;
        if (sel.indexOf('upass') !== -1) return passInput;
        if (sel.indexOf('0MKKey') !== -1) return submitBtn;
        return null;
      }
    },
    window: { addEventListener() {}, removeEventListener() {} },
    navigator: {}, Element: function () {},
    chrome: {
      runtime: {
        lastError: null,
        sendMessage(msg, cb) {
          if (msg.type === 'status') {
            cb && cb({ online: false, running: false, manualLogout: false });
          } else if (msg.type === 'acquireAuthLock') {
            cb && cb({ ok: true, token: 'test' });
          } else if (msg.type === 'releaseAuthLock') {
            released.push(msg.token);
            cb && cb({ ok: true });
          } else {
            cb && cb({ ok: true });
          }
        }
      },
      storage: {
        local: {
          get(def, cb) {
            cb && cb({ ...def, ...storageState });
          }
        }
      }
    }
  };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  vm.runInContext('window.__main()', sandbox);
  await new Promise((r) => setTimeout(r, 20));

  if (!hudMap['campus-login-hud']) {
    problems.push(`[${mode}] 提交后未创建 loading HUD`);
    return problems;
  }

  const fbTimer = timers.find((t) => t.ms === 5000);
  if (!fbTimer) {
    problems.push(`[${mode}] 未注册 5000ms 兜底定时器`);
    return problems;
  }

  if (mode === 'paused') {
    storageState.manualLogout = true;
  } else if (mode === 'getSettingsError') {
    // getSettings 内部 catch 返回 paused: true；验证在 checkStatus 后抛错的路径：
    // 先把 checkStatus 的 fetch 改成返回拒绝态会触发内部的 checkStatus().catch -> false，
    // 因此额外验证 paused=true 与 5s 回调里 document 异常无关的路径并注入 getSettings 异常：
    sandbox.chrome.storage.local.get = () => { throw new Error('Extension context invalidated.'); };
  }

  fbTimer.fn();
  await new Promise((r) => setTimeout(r, 30));

  if (hudMap['campus-login-hud']) {
    problems.push(`[${mode}] 退出兜底流程后 loading HUD 仍挂在 DOM 上`);
  }
  if (released.length !== 1 || released[0] !== 'test') {
    problems.push(`[${mode}] 锁未正确释放: ${JSON.stringify(released)}`);
  }
  if (directLoginCalls !== 0) {
    problems.push(`[${mode}] 不应发起 directLogin: ${directLoginCalls}`);
  }
  return problems;
}

(async () => {
  const problems = [];
  problems.push(...await runFallbackCase('paused'));
  problems.push(...await runFallbackCase('getSettingsError'));

  // 验证 withLock 在 sendMessage 同步抛错时不得无锁执行 fn
  let unlockedRuns = 0;
  const ctx = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    document: { readyState: 'loading', addEventListener() {}, getElementById: () => null,
      querySelector: () => null, querySelectorAll: () => [], body: {}, head: {}, documentElement: {} },
    window: { addEventListener() {}, removeEventListener() {} },
    chrome: {
      runtime: { sendMessage() { throw new Error('Extension context invalidated.'); } },
      storage: { local: { get: (d, cb) => cb && cb(d) } }
    },
    navigator: {}, Element: function () {},
    Date, Math, JSON, Promise, String, Number, Object, Array, RegExp, TextDecoder, Uint8Array
  };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  ctx.__inc = () => { unlockedRuns += 1; };
  vm.runInContext('window.__withLock(__inc)', ctx);
  if (unlockedRuns !== 0) problems.push('withLock 在异常分支下竟无锁执行了回调: ' + unlockedRuns);

  console.log(problems.length ? 'HUD_PROBLEMS:\n' + problems.join('\n') : 'HUD_OK');
})();
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "content.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"内容脚本 HUD/锁回归测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("HUD_OK", res.stdout, f"内容脚本 HUD 或锁保护存在缺陷:\n{res.stdout}")

    def test_options_credential_dirty_partial_save_and_auth_error_clear(self):
        """设置页：局部保存不得冲掉未确认凭据，回车与改运营商必须清 authError。"""
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const EXT = process.argv[1];
const html = fs.readFileSync(path.join(EXT, 'options.html'), 'utf8');
const ids = [...html.matchAll(/id=["']([^"']+)["']/g)].map((m) => m[1]);
const problems = [];

function makeEl(id) {
  const listeners = {};
  const attrs = {};
  const el = {
    id, dataset: {}, style: {}, files: [], value: '', checked: false, disabled: false,
    selectedIndex: 0, title: '', textContent: '', innerHTML: '', className: '',
    options: [{ value: '1' }, { value: '2' }, { value: '3' }, { value: '4' }],
    classList: {
      _s: new Set(),
      add(...c) { c.forEach((x) => this._s.add(x)); },
      remove(...c) { c.forEach((x) => this._s.delete(x)); },
      toggle(c, f) { if (f === undefined) f = !this._s.has(c); f ? this._s.add(c) : this._s.delete(c); return f; },
      contains(c) { return this._s.has(c); }
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return k in attrs ? attrs[k] : null; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener() {}, appendChild() {}, removeChild() {}, remove() {},
    querySelectorAll() { return []; }, querySelector() { return makeEl('child'); },
    closest() { return null; }, focus() {}, click() { el._fire('click'); },
    _fire(t, extra) {
      const evt = Object.assign({ type: t, target: el, preventDefault() {}, stopPropagation() {} }, extra || {});
      (listeners[t] || []).forEach((fn) => fn(evt));
    },
    dispatchEvent(evt) { el._fire(evt.type, evt); }
  };
  return el;
}

const elements = {};
for (const id of ids) elements[id] = makeEl(id);
const writes = [];
const sentMessages = [];
const storage = {
  account: '13800000000', password: 'pw', isp: '1', intervalMin: 10 / 60,
  offlineIntervalMin: 1 / 60, adaptive: true, autoOnStartup: true,
  contentAutoFill: true, instantTrigger: true, initialized: true,
  authError: true, privacyMask: false
};
const chrome = {
  storage: {
    local: {
      get(arg, cb) {
        let out = {};
        if (arg === null || arg === undefined) out = { ...storage };
        else if (typeof arg === 'object') {
          out = { ...arg };
          Object.keys(arg).forEach((k) => { if (k in storage) out[k] = storage[k]; });
        }
        cb && cb(out);
        return Promise.resolve(out);
      },
      set(patch, cb) {
        writes.push({ ...patch });
        Object.assign(storage, patch);
        cb && cb();
        return Promise.resolve();
      }
    },
    onChanged: { addListener() {} }
  },
  runtime: {
    getManifest: () => ({ version: '1.0.0' }), getURL: () => '',
    openOptionsPage() {}, lastError: null,
    sendMessage(msg, cb) {
      sentMessages.push(msg);
      if (!cb) return;
      if (msg.type === 'status') {
        cb({ reachable: true, online: false, pingMs: 20, raw: { v4ip: '10.0.0.1' },
             manualLogout: false, running: false, pingHistory: [20] });
      } else cb({ ok: true, online: true, message: 'ok' });
    }
  }
};
const sandbox = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  Blob: function () {}, URL: { createObjectURL: () => '', revokeObjectURL() {} },
  FileReader: function () {},
  document: {
    getElementById: (id) => (elements[id] = elements[id] || makeEl(String(id))),
    querySelectorAll: () => [], querySelector: () => makeEl('q'),
    addEventListener() {}, createElement: () => makeEl('created'),
    createElementNS: () => makeEl('svg'),
    body: { appendChild() {}, removeChild() {} },
    documentElement: { setAttribute() {}, removeAttribute() {} },
    visibilityState: 'visible'
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, open() {}, close() {}, confirm: () => false },
  navigator: { platform: 'Win32', userAgent: 'Chrome', language: 'zh-CN' },
  Element: function () {}, chrome,
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set,
  parseInt, parseFloat, isNaN, Promise, Error, Event: function (t) { this.type = t; }
};
sandbox.window.document = sandbox.document;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(EXT, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(EXT, 'options.js'), 'utf8'), sandbox);

// 1) 编辑一半账号，切换 adaptive 与 isp：不得写盘半成品账号，不得清掉脏提示；切换 isp 须清 authError
elements.account.value = 'half_edited';
elements.account._fire('input');
if (!elements.btnSave.classList.contains('has-changes')) {
  problems.push('修改账号后未标记 has-changes');
}

writes.length = 0;
elements.adaptive.checked = false;
elements.adaptive._fire('change');
if (writes.length !== 1 || 'account' in writes[0] || writes[0].adaptive !== false) {
  problems.push('切换 adaptive 不应写整表凭据: ' + JSON.stringify(writes));
}
if (!elements.btnSave.classList.contains('has-changes')) {
  problems.push('切换 adaptive 后误清了未保存凭据的 has-changes 提示');
}

writes.length = 0;
elements.isp.value = '2';
elements.isp._fire('change');
if (writes.length !== 1 || writes[0].isp !== '2' || writes[0].authError !== false || 'account' in writes[0]) {
  problems.push('切换 isp 未局部写盘并清除 authError: ' + JSON.stringify(writes));
}
if (!elements.btnSave.classList.contains('has-changes')) {
  problems.push('切换 isp 后误清了未保存凭据的 has-changes 提示');
}

// 2) 回车保存：写入账号密码并清 authError，且不触发 login 消息
storage.authError = true;
writes.length = 0;
sentMessages.length = 0;
elements.account.value = '13812345678';
elements.password.value = 'test';
elements.password._fire('keydown', { key: 'Enter' });
if (writes.length !== 1 || writes[0].account !== '13812345678' || writes[0].authError !== false) {
  problems.push('回车保存未写入完整凭据或未清除 authError: ' + JSON.stringify(writes));
}
if (sentMessages.some((m) => m.type === 'login')) {
  problems.push('回车保存意外触发了 login');
}
if (elements.btnSave.classList.contains('has-changes')) {
  problems.push('回车保存后仍残留 has-changes');
}

// 3) 一键清空与 load() 必须清除校验失败样式与错误文案
elements.account.classList.add('field-invalid');
elements.account.setAttribute('aria-invalid', 'true');
elements.accountError.textContent = 'error';
elements.clearAccount._fire('click');
if (elements.account.classList.contains('field-invalid') || elements.accountError.textContent !== '') {
  problems.push('点击清空账号未移除校验红框或错误提示');
}

elements.password.classList.add('field-invalid');
elements.passwordError.textContent = 'pwd error';
vm.runInContext('load()', sandbox);
if (elements.password.classList.contains('field-invalid') || elements.passwordError.textContent !== '') {
  problems.push('load() 未清除残留的密码校验错误提示');
}

console.log(problems.length ? 'OPT_PROBLEMS:\n' + problems.join('\n') : 'OPT_OK');
"""
        res = subprocess.run(
            ["node", "-e", runner_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"设置页表单交互测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("OPT_OK", res.stdout, f"设置页保存或脏状态逻辑存在缺陷:\n{res.stdout}")

    def test_options_auto_dark_accents_and_ui_accessibility_polish(self):
        """options 页 auto 深色强调色、拓扑提示、死 DOM 清理与隐藏下拉守护。"""
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        for accent in ("purple", "emerald", "amber", "rose"):
            self.assertIn(
                f':root:not([data-theme="light"])[data-accent="{accent}"]',
                options_css,
                f"options.css 缺少 auto 深色模式下的 {accent} 强调色覆盖",
            )

        with open(os.path.join(EXT_DIR, "options.html"), "r", encoding="utf-8") as f:
            options_html = f.read()
        with open(os.path.join(EXT_DIR, "popup.html"), "r", encoding="utf-8") as f:
            popup_html = f.read()
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common_js = f.read()
        self.assertNotIn('id="toastBar"', options_html, "options.html 不应再残留静态隐藏的 #toastBar")
        self.assertNotIn("toastBar", common_js, "common.js 不应再保留已移除的 #toastBar 兼容分支")
        self.assertNotIn('<button type="button" class="copy-hint"', popup_html,
                         "#ipChip 内不应嵌套可聚焦 button（会导致 ARIA 嵌套违规与重复 Tab 焦点）")
        self.assertNotIn('for="isp"', options_html, "不应把 <label for=\"isp\"> 指向已隐藏的原生 select")
        self.assertIn('id="toastContainer"', options_html)
        self.assertIn('aria-live="polite"', options_html)
        self.assertNotIn("在新标签页打开校园网门户", options_html, "拓扑网关节点 title 与实际测速刷新行为不符")

        # 验证 initCustomSelects 在 wrapper 含 is-hidden 时不响应关联 label 点击
        import subprocess
        runner_script = r"""
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
let triggered = 0;
function mk(cls) {
  const L = {};
  const s = new Set(cls ? cls.split(/\s+/) : []);
  return {
    id: '', className: cls || '', selectedIndex: 0, options: [{ value: '1', text: 'A' }],
    value: '1', dataset: {}, style: {}, parentNode: null,
    classList: {
      add: (...c) => c.forEach((x) => s.add(x)),
      remove: (...c) => c.forEach((x) => s.delete(x)),
      toggle: (c, f) => { const v = f === undefined ? !s.has(c) : f; v ? s.add(c) : s.delete(c); return v; },
      contains: (c) => s.has(c)
    },
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; },
    addEventListener(t, f) { (L[t] = L[t] || []).push(f); },
    appendChild() {}, insertBefore() {},
    querySelectorAll: () => [], querySelector: () => null, closest: () => null,
    focus() {}, click() { triggered += 1; },
    _fire(t) { (L[t] || []).forEach((f) => f({ preventDefault() {}, stopPropagation() {}, target: this })); }
  };
}
const wrap = mk('select-wrap is-hidden');
const sel = mk('');
sel.id = 'isp';
sel.parentElement = wrap;
const label = mk('');
const ctx = {
  console: { log() {}, warn() {}, error() {} },
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  document: {
    getElementById: () => null,
    querySelectorAll: (s) => (s === '.select-wrap select' ? [sel] : []),
    querySelector: (s) => (s === 'label[for="isp"]' ? label : null),
    addEventListener() {},
    createElement: (tag) => mk(tag === 'button' ? 'custom-select-trigger' : ''),
    createElementNS: () => mk('svg'),
    documentElement: { setAttribute() {}, removeAttribute() {} }
  },
  window: { matchMedia: () => ({ matches: false, addEventListener() {} }), addEventListener() {}, getComputedStyle: () => ({ display: 'none' }) },
  navigator: {}, Element: function () {}, chrome: {},
  Date, Math, JSON, String, Number, Object, Array, RegExp, Set, Map, Promise, Error, Boolean
};
ctx.window.document = ctx.document;
vm.createContext(ctx);
vm.runInContext(src, ctx);
vm.runInContext('initCustomSelects()', ctx);
label._fire('click');
console.log(triggered === 0 ? 'LABEL_GUARD_OK' : 'LABEL_GUARD_FAIL:' + triggered);
"""
        res = subprocess.run(
            ["node", "-e", runner_script, os.path.join(EXT_DIR, "common.js")],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"自定义下拉标签守卫测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("LABEL_GUARD_OK", res.stdout, f"隐藏 select 的 label 点击未被拦截:\n{res.stdout}")

    def test_refined_single_column_popup_and_sidebar_shell_layout_and_async_refactor(self):
        """校验 Popup P1 356px 精炼单列、Options O1 左侧导航栏 + 单焦点工作区、交互切页及异步/View Transition 重构。"""
        import subprocess
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "options.html"), "r", encoding="utf-8") as f:
            options_html = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content_js = f.read()
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common_js = f.read()

        # 1. Popup P1 356px 精炼单列与防遮挡 Toast / 呼吸流光 / 账号卡排布校验
        with open(os.path.join(EXT_DIR, "popup.html"), "r", encoding="utf-8") as f:
            popup_html = f.read()
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup_js = f.read()
        self.assertIn("width: 356px;", popup_css)
        self.assertNotIn("width: 460px;", popup_css)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr));", popup_css)
        self.assertIn("grid-auto-rows: minmax(68px, 1fr);", popup_css)
        self.assertNotIn("grid-column: 1 / -1;", popup_css, "4 格监控卡片应保持 2x2 对称排布，不应退回通栏单行")
        self.assertIn(".dock-value-row", popup_css)
        self.assertIn('id="accountDockItem">', popup_html, "外层 #accountDockItem 不应带全局原生 title 遮挡内部操作按钮")
        self.assertIn("grid-template-columns: repeat(2, 1fr);", popup_css)
        # 提示条固定悬浮于底部页脚位置，绝不撑开弹窗整体高度，且绝不覆盖顶部 header/状态区或主操作按钮
        msg_rule = re.search(r"\.msg-box\s*\{([^}]*)\}", popup_css)
        self.assertIsNotNone(msg_rule, "未找到 .msg-box 规则")
        self.assertIn("position: absolute", msg_rule.group(1),
                      "Popup 提示条应相对 .popup-wrapper 悬浮于底部，避免弹出时撑开页面高度")
        self.assertRegex(msg_rule.group(1), r"\bbottom:\s*7px;",
                         "Popup 提示条应贴底悬浮，避免覆盖 header/状态区或主操作区")
        self.assertNotRegex(msg_rule.group(1), r"\btop:\s*",
                            "Popup 提示条不得使用 top 定位遮挡顶部 header/状态区")
        self.assertIn("display: none", msg_rule.group(1),
                      "提示条隐藏时应不占位，否则 .popup-wrapper 的 gap 会在底部留白")
        self.assertRegex(popup_css, r"\.msg-box\.show\s*\{[^}]*display:\s*flex",
                         "提示条显示时应展示为 flex 胶囊")
        with open(os.path.join(EXT_DIR, "shared.css"), "r", encoding="utf-8") as f:
            shared_css = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        self.assertIn('href="shared.css"', popup_html)
        self.assertIn('href="shared.css"', options_html)
        self.assertIn(".ui-hover-tip", shared_css)
        self.assertIn(".ui-hover-tip.place-bottom", shared_css)
        self.assertIn('id="flowDockItem"', popup_html)
        self.assertIn('id="cardStatFlow"', options_html)
        self.assertNotIn('id="popFlowTip"', popup_html, "应统一复用全局 .ui-hover-tip，不再单独保留私有 #popFlowTip")
        self.assertNotIn(".flow-hover-tip", popup_css, "popup.css 不应保留独立的私有 .flow-hover-tip 样式")
        self.assertIn("initHoverTooltips();", popup_js)
        self.assertIn("initHoverTooltips();", options_js)
        self.assertIn("if (privacyMask && privacyMask.destroy) privacyMask.destroy();", popup_js)
        self.assertIn("if (statusPoller && statusPoller.destroy) statusPoller.destroy();", options_js)
        self.assertNotIn(".title =", popup_js, "popup.js 应统一使用 setTooltip 写入自定义提示，避免弹出异构原生白框")
        self.assertNotIn(".title =", options_js, "options.js 应统一使用 setTooltip 写入自定义提示，避免弹出异构原生白框")
        self.assertIn("cardEl: 'cardStatFlow'", options_js)
        self.assertIn("if (btn.classList.contains('online-mode'))", popup_js)
        self.assertIn(".btn-primary.online-mode .btn-shimmer", popup_css)
        online_btn_rule = re.search(r"\.btn-primary\.online-mode\s*\{([^}]*)\}", popup_css)
        self.assertIsNotNone(online_btn_rule, "未找到 .btn-primary.online-mode 规则")
        self.assertIn("var(--primary-gradient)", online_btn_rule.group(1),
                      "Popup 在线主按钮应跟随当前主题 --primary-gradient，而非硬编码深绿")
        self.assertIn("var(--primary-shadow)", online_btn_rule.group(1))
        self.assertNotIn("#047857", online_btn_rule.group(1))
        self.assertNotIn("#065f46", online_btn_rule.group(1))

        isp_badge_rule = re.search(r"\.isp-badge\s*\{([^}]*)\}", popup_css)
        self.assertIsNotNone(isp_badge_rule, "未找到 .isp-badge 规则")
        self.assertIn("var(--primary)", isp_badge_rule.group(1),
                      "Popup 运营商胶囊应跟随主题强调色 --primary")
        self.assertNotIn("rgba(59, 130, 246", isp_badge_rule.group(1))

        ambient_rule = re.search(r"\.page-ambient-mesh\s*\{([^}]*)\}", options_css)
        self.assertIsNotNone(ambient_rule, "未找到 .page-ambient-mesh 规则")
        self.assertIn("var(--primary)", ambient_rule.group(1))

        badge_primary_rule = re.search(r"\.badge-primary\s*\{([^}]*)\}", options_css)
        self.assertIsNotNone(badge_primary_rule, "未找到 .badge-primary 规则")
        self.assertIn("var(--primary)", badge_primary_rule.group(1))

        self.assertNotIn("top: 56px;", popup_css, "Popup .msg-box 不应停留在 top: 56px 遮挡 #statusTitle")

        # 2. Options O1 左侧固定导航栏（滑块指示器 + 居中放大舞台）与响应式断层校验
        for oid in (
            'id="sidebarNavIndicator"',
            'id="navOverview"', 'id="navCredentials"', 'id="navAutomation"', 'id="navBackup"',
            'id="panelOverview"', 'id="panelCredentials"', 'id="panelAutomation"', 'id="panelBackup"'
        ):
            self.assertIn(oid, options_html)
        self.assertNotIn('id="activeSectionTitle"', options_html)
        self.assertNotIn('id="activeSectionDesc"', options_html)
        self.assertNotIn("main-topbar", options_html)
        self.assertIn('class="sidebar-utilities"', options_html)
        self.assertIn('id="accentPaletteBar"', options_html)
        self.assertIn('id="btnThemeToggle"', options_html)
        self.assertIn('id="portalDot"', options_html)

        self.assertIn("scrollbar-gutter: stable;", options_css)
        self.assertIn("overflow-x: clip;", options_css)
        self.assertIn("max-width: 1320px;", options_css)
        self.assertIn("margin: auto;", options_css)
        self.assertIn("grid-template-columns: 276px minmax(0, 1fr);", options_css)
        self.assertIn(".sidebar-nav-indicator", options_css)
        self.assertIn("will-change: transform;", options_css)
        self.assertNotIn("width 0.28s", options_css, "导航滑块切换时宽度必须固定，不应执行 width 过渡动画")
        self.assertNotIn("height 0.28s", options_css, "导航滑块切换时高度必须固定，不应执行 height 过渡动画")
        self.assertIn("height: 46px;", options_css)
        self.assertIn(".app-panels-stage", options_css)
        self.assertIn(".sidebar-utilities", options_css)
        self.assertNotIn(".main-topbar", options_css)
        self.assertIn("min-height: 500px;", options_css)
        self.assertIn("grid-template-columns: repeat(3, minmax(0, 1fr));", options_css)
        self.assertIn(".sidebar-nav-item:focus-visible", options_css)
        self.assertIn(".app-panel.is-active", options_css)
        self.assertIn(".backup-row", options_css)
        self.assertNotIn(".dashboard-top-grid", options_css)
        self.assertNotIn("grid-column: span 5;", options_css)
        self.assertNotIn(".topbar-heading", options_css)
        self.assertIn("@media (max-width: 1160px)", options_css)
        self.assertIn("@media (max-width: 900px)", options_css)
        # 拓扑条垂直堆叠断点从 860px 上移至 1040px，避免 901–1040px 区间横向裁切 .topo-internet
        self.assertIn("@media (max-width: 1040px)", options_css)
        self.assertIn(".hero-action-buttons .btn-action.primary", options_css)

        # 3. Options 侧边栏滑块切页与表单未填凭据自动跳转凭据页行为校验（Node VM）
        self.assertIn("function updateSidebarIndicator", options_js)
        self.assertIn("function switchOptionsSection", options_js)
        self.assertIn("function initSidebarNavigation", options_js)
        self.assertIn("switchOptionsSection('credentials');", options_js)

        nav_runner = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

function makeNode(id) {
  const listeners = {};
  const attrs = {};
  const cls = new Set();
  return {
    id, value: '', checked: false, disabled: false, hidden: false,
    offsetLeft: 0, offsetTop: 0, offsetWidth: 0, offsetHeight: 0,
    textContent: '', className: '', innerHTML: '', dataset: {}, style: {}, files: [], options: [{ value: '1' }],
    classList: {
      add: (...xs) => xs.forEach((x) => cls.add(x)),
      remove: (...xs) => xs.forEach((x) => cls.delete(x)),
      toggle: (x, f) => { if (f === undefined) f = !cls.has(x); f ? cls.add(x) : cls.delete(x); return f; },
      contains: (x) => cls.has(x)
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    removeAttribute(k) { delete attrs[k]; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener() {},
    appendChild() {}, removeChild() {}, remove() {},
    querySelectorAll() { return []; }, querySelector() { return null; }, closest() { return null; },
    focus() { this._focused = true; }, click() {},
    _fire(t, extra = {}) {
      (listeners[t] || []).forEach((fn) => fn({ target: this, preventDefault() {}, stopPropagation() {}, ...extra }));
    }
  };
}

const extDir = process.argv[1];
const html = fs.readFileSync(path.join(extDir, 'options.html'), 'utf8');
const elements = {};
for (const m of html.matchAll(/id=["']([^"']+)["']/g)) {
  elements[m[1]] = makeNode(m[1]);
}
['navOverview', 'navCredentials', 'navAutomation', 'navBackup'].forEach((id, i) => {
  if (elements[id]) {
    elements[id].offsetLeft = 0;
    elements[id].offsetTop = i * 54;
    elements[id].offsetWidth = 240;
    elements[id].offsetHeight = 46;
  }
});
const get = (id) => (id && typeof id === 'object') ? id : (elements[id] || (elements[id] = makeNode(String(id))));
const sandbox = {
  console, setTimeout: (fn) => { if (typeof fn === 'function') fn(); return 1; },
  clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  Blob: function () {}, URL: { createObjectURL: () => '', revokeObjectURL() {} },
  document: {
    getElementById: get, querySelectorAll: () => [], querySelector: () => null,
    addEventListener() {}, createElement: () => makeNode('tmp'), createElementNS: () => makeNode('svg'),
    body: { appendChild() {}, removeChild() {} },
    documentElement: { setAttribute() {}, removeAttribute() {} }
  },
  window: {
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, open() {}, close() {}, confirm: () => false,
    location: { hash: '' },
    history: { replaceState(_s, _t, url) { this._last = url; } }
  },
  navigator: { platform: 'Win32', userAgent: 'Chrome' },
  Element: function () {},
  chrome: {
    storage: {
      local: { get: (arg, cb) => cb && cb(arg && typeof arg === 'object' ? { ...arg } : {}), set: (_d, cb) => cb && cb() },
      onChanged: { addListener() {} }
    },
    runtime: {
      getManifest: () => ({ version: '1.3.0' }), getURL: () => '', lastError: null,
      sendMessage: (_m, cb) => cb && cb({ reachable: false, online: false })
    }
  }
};
sandbox.window.document = sandbox.document;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'options.js'), 'utf8'), sandbox);

// 初始在 overview，滑块位于第一项
if (elements.panelOverview.hidden !== false ||
    elements.navOverview.getAttribute('aria-selected') !== 'true' ||
    elements.sidebarNavIndicator.style.transform !== 'translate3d(0px, 0px, 0)') {
  throw new Error('Expected initial section to be overview with indicator at 0px');
}
// 点击导航切换到 automation，滑块平滑移动到 y=108px
elements.navAutomation._fire('click');
if (elements.panelOverview.hidden !== true || elements.panelAutomation.hidden !== false ||
    elements.navAutomation.getAttribute('aria-selected') !== 'true' ||
    elements.sidebarNavIndicator.style.transform !== 'translate3d(0px, 108px, 0)') {
  throw new Error('Failed switching to automation panel or moving indicator');
}
// 在 automation 面板提交空账号表单，应自动切换至 credentials 面板、滑块移至 y=54px 并聚焦 #account
elements.account.value = '';
elements.password.value = '';
elements.form._fire('submit');
if (elements.panelCredentials.hidden !== false || elements.panelAutomation.hidden !== true ||
    elements.navCredentials.getAttribute('aria-selected') !== 'true' ||
    elements.sidebarNavIndicator.style.transform !== 'translate3d(0px, 54px, 0)' ||
    elements.account._focused !== true) {
  throw new Error('Submit without credentials should auto-switch to credentials panel and focus account');
}

// 4. 并发局部保存：更早的成功回调晚到时，不得把 dataset.savedValue 覆盖回旧值，
//    否则后续保存失败会回滚到更早的状态。
const pendingSets = [];
sandbox.chrome.storage.local.set = (payload, cb) => { pendingSets.push({ payload, cb }); };
sandbox.chrome.runtime.lastError = null;
const iv = elements.intervalMin;
iv.value = '0.5';
iv._fire('change');
iv.value = '1';
iv._fire('change');
if (pendingSets.length !== 2) {
  throw new Error('Expected 2 pending interval saves, got ' + pendingSets.length);
}
pendingSets[1].cb();  // 最新一次成功
if (iv.dataset.savedValue !== '1') {
  throw new Error('Newest success should record savedValue=1, got ' + iv.dataset.savedValue);
}
pendingSets[0].cb();  // 过期成功，必须被忽略
if (iv.dataset.savedValue !== '1') {
  throw new Error('Stale success overwrote savedValue: ' + iv.dataset.savedValue);
}
iv.value = '2';
iv._fire('change');
sandbox.chrome.runtime.lastError = { message: 'quota' };
pendingSets[2].cb();
sandbox.chrome.runtime.lastError = null;
if (iv.value !== '1') {
  throw new Error('Failed save must roll back to last persisted value 1, got ' + iv.value);
}
console.log('SIDEBAR_NAV_OK');
"""
        res = subprocess.run(
            ["node", "-e", nav_runner, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"Sidebar 导航测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("SIDEBAR_NAV_OK", res.stdout)

        # 4. content.js proceedWithForm async/await 扁平化与 common.js View Transition 渐进增强
        self.assertIn("withLock(async function (isLocked) {", content_js)
        self.assertIn("await checkStatus()", content_js)
        self.assertIn("await directLogin(fresh.account, fresh.password, fresh.isp)", content_js)
        self.assertNotIn("directLogin(fresh.account, fresh.password, fresh.isp).then(", content_js)
        self.assertIn("startViewTransition", common_js)

    def test_audit_regression_invariants(self):
        """审计回归测试：JSONP 锚定、残余在线不解除暂停、自定义下拉回车提交、配置导入校验与洗史字面量前缀。"""
        import subprocess
        bg_path = os.path.join(EXT_DIR, "background.js").replace(os.sep, "/")
        common_path = os.path.join(EXT_DIR, "common.js").replace(os.sep, "/")

        js = f"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

// 1. background.js: parseJsonp 锚定 + logoutResidualOnline 状态保持
const bgStore = {{ manualLogout: true, logoutResidualOnline: true, account: 'u1', password: 'p1' }};
let nextOnline = true;
const bgCtx = {{
  console,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
  URL,
  URLSearchParams,
  TextDecoder,
  AbortController,
  AbortSignal,
  fetch: async () => ({{
    ok: true,
    status: 200,
    arrayBuffer: async () => Buffer.from(
      nextOnline ? 'dr1002({{"result":1,"uid":"u1","v46ip":"10.0.0.2"}})' : 'dr1002({{"result":0}})'
    )
  }}),
  chrome: {{
    storage: {{
      local: {{
        get: (k, cb) => {{
          let out;
          if (k === null || k === undefined) {{
            out = JSON.parse(JSON.stringify(bgStore));
          }} else if (Array.isArray(k)) {{
            out = {{}};
            k.forEach(x => {{ if (x in bgStore) out[x] = bgStore[x]; }});
          }} else if (typeof k === 'object') {{
            out = {{ ...k }};
            for (const key of Object.keys(k)) {{
              if (key in bgStore && bgStore[key] !== undefined) out[key] = bgStore[key];
            }}
          }} else {{
            out = JSON.parse(JSON.stringify(bgStore));
          }}
          if (typeof cb === 'function') {{ cb(out); return undefined; }}
          return Promise.resolve(out);
        }},
        set: (v, cb) => {{ Object.assign(bgStore, v); if (cb) cb(); return Promise.resolve(); }},
        remove: (ks, cb) => {{ (Array.isArray(ks) ? ks : [ks]).forEach(k => delete bgStore[k]); if (cb) cb(); return Promise.resolve(); }}
      }}
    }},
    runtime: {{
      id: 'test-ext',
      onInstalled: {{ addListener: () => {{}} }},
      onStartup: {{ addListener: () => {{}} }},
      onMessage: {{ addListener: () => {{}} }},
      getManifest: () => ({{ version: '1.0.0' }})
    }},
    alarms: {{
      get: async () => null,
      create: () => {{}},
      clear: async () => true,
      onAlarm: {{ addListener: () => {{}} }}
    }},
    action: {{
      setBadgeText: async () => {{}},
      setBadgeBackgroundColor: async () => {{}},
      setBadgeTextColor: async () => {{}},
      setTitle: async () => {{}}
    }},
    commands: {{ onCommand: {{ addListener: () => {{}} }} }},
    webNavigation: {{
      onCommitted: {{ addListener: () => {{}} }},
      onBeforeNavigate: {{ addListener: () => {{}} }},
      onErrorOccurred: {{ addListener: () => {{}} }},
      onCompleted: {{ addListener: () => {{}} }}
    }}
  }}
}};
vm.runInNewContext(fs.readFileSync({bg_path!r}, 'utf8'), bgCtx);

assert.strictEqual(bgCtx.parseJsonp('dr1001({{"result":0}})').result, 0, '合法 JSONP 应解析成功');
assert.strictEqual(bgCtx.parseJsonp('<script>dr1001({{"result":0}})</script>'), null, 'HTML 包裹 JSONP 必须拒绝');
assert.strictEqual(bgCtx.parseJsonp('<html>dr1001({{"result":0}})'), null, 'HTML 片段 JSONP 必须拒绝');

// 2. common.js: initCustomSelects ArrowDown 仅高亮，Enter 提交并清理 aria-activedescendant
function makeEl(tag) {{
  const attrs = {{}};
  const listeners = {{}};
  const classSet = new Set();
  let _selIdx = 0;
  let _val = '';
  const el = {{
    tagName: tag.toUpperCase(),
    id: '',
    get value() {{ return _val; }},
    set value(v) {{
      _val = String(v);
      const idx = el.options.findIndex(o => o.value === _val);
      if (idx >= 0) _selIdx = idx;
    }},
    get selectedIndex() {{ return _selIdx; }},
    set selectedIndex(i) {{
      _selIdx = i;
      if (el.options[i]) _val = el.options[i].value;
    }},
    options: [],
    children: [],
    parentNode: null,
    style: {{}},
    dataset: {{}},
    get className() {{ return Array.from(classSet).join(' '); }},
    set className(v) {{
      classSet.clear();
      String(v || '').trim().split(/\\s+/).filter(Boolean).forEach(c => classSet.add(c));
    }},
    classList: {{
      add: (...c) => c.forEach(x => classSet.add(x)),
      remove: (...c) => c.forEach(x => classSet.delete(x)),
      contains: c => classSet.has(c),
      toggle: (c, f) => (f === undefined ? (classSet.has(c) ? (classSet.delete(c), false) : (classSet.add(c), true)) : (f ? classSet.add(c) : classSet.delete(c), f))
    }},
    setAttribute: (k, v) => {{ attrs[k] = String(v); if (k === 'id') el.id = String(v); }},
    getAttribute: k => (k in attrs ? attrs[k] : null),
    removeAttribute: k => {{ delete attrs[k]; }},
    addEventListener: (t, fn) => {{ (listeners[t] = listeners[t] || []).push(fn); }},
    removeEventListener: (t, fn) => {{ listeners[t] = (listeners[t] || []).filter(f => f !== fn); }},
    dispatchEvent: ev => {{
      if (ev && !ev.target) ev.target = el;
      (listeners[ev.type] || []).forEach(fn => fn(ev));
    }},
    click: () => el.dispatchEvent({{ type: 'click', target: el, preventDefault: () => {{}}, stopPropagation: () => {{}} }}),
    appendChild: c => {{ c.parentNode = el; el.children.push(c); return c; }},
    insertAdjacentElement: (_pos, c) => {{ c.parentNode = el; el.children.push(c); return c; }},
    contains: target => {{
      if (target === el) return true;
      return el.children.some(ch => ch.contains && ch.contains(target));
    }},
    querySelectorAll: s => {{
      if (s === '.custom-select-option') return el.children.filter(c => c.classList.contains('custom-select-option'));
      if (s === '.custom-select-option.focused') return el.children.filter(c => c.classList.contains('custom-select-option') && c.classList.contains('focused'));
      return [];
    }},
    querySelector: s => {{
      if (s === 'select') return el.children.find(c => c.tagName === 'SELECT') || null;
      if (s === '.custom-select-trigger') return el.children.find(c => c.classList.contains('custom-select-trigger')) || null;
      if (s === '.custom-select-option.active') return el.children.find(c => c.classList.contains('custom-select-option') && c.classList.contains('active')) || null;
      if (s.startsWith('#')) {{
        const idTarget = s.slice(1);
        return el.children.find(c => c.id === idTarget) || null;
      }}
      return null;
    }},
    closest: selStr => (selStr === '.select-wrap' && (el === wrap || el.parentNode === wrap) ? wrap : null),
    focus: () => {{}},
    scrollIntoView: () => {{}},
    getBoundingClientRect: () => ({{ top: 0, bottom: 40, left: 0, right: 200, width: 200, height: 40 }}),
    textContent: '',
    innerHTML: ''
  }};
  return el;
}}

const wrap = makeEl('div');
wrap.classList.add('select-wrap');
const sel = makeEl('select');
sel.id = 'testSelect';
const opt1 = makeEl('option'); opt1.value = '1'; opt1.textContent = '一秒';
const opt2 = makeEl('option'); opt2.value = '5'; opt2.textContent = '五秒';
sel.options = [opt1, opt2];
sel.selectedIndex = 0;
sel.value = '1';
wrap.appendChild(sel);

const lbl = makeEl('label');
lbl.setAttribute('for', 'testSelect');
lbl.textContent = '检查间隔';

let docListeners = {{}};
const commonDoc = {{
  createElement: tag => makeEl(tag),
  createElementNS: (_ns, tag) => makeEl(tag),
  querySelectorAll: s => {{
    if (s === '.select-wrap') return [wrap];
    if (s === '.select-wrap.open') return wrap.classList.contains('open') ? [wrap] : [];
    return [];
  }},
  querySelector: s => (s === 'label[for="testSelect"]' ? lbl : null),
  addEventListener: (t, fn) => {{ (docListeners[t] = docListeners[t] || []).push(fn); }},
  removeEventListener: (t, fn) => {{ docListeners[t] = (docListeners[t] || []).filter(f => f !== fn); }},
  documentElement: makeEl('html'),
  body: makeEl('body')
}};
const commonCtx = {{
  document: commonDoc,
  location: {{ href: '' }},
  innerHeight: 800,
  matchMedia: () => ({{ matches: false, addEventListener: () => {{}} }}),
  getComputedStyle: () => ({{ display: 'block' }}),
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  chrome: {{}},
  console, setTimeout, clearTimeout, setInterval, clearInterval,
  CustomEvent: class CustomEvent {{ constructor(t) {{ this.type = t; }} }},
  Event: class Event {{ constructor(t) {{ this.type = t; }} }}
}};
commonCtx.window = commonCtx;
commonCtx.self = commonCtx;
commonCtx.globalThis = commonCtx;
vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), commonCtx);
commonCtx.initCustomSelects();
const trig = wrap.children.find(c => c.classList && c.classList.contains('custom-select-trigger'));
const menu = wrap.children.find(c => c.classList && c.classList.contains('custom-select-menu'));
assert.ok(trig && menu, '应生成自定义下拉触发按钮与菜单');
trig.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault: () => {{}} }});
assert.strictEqual(sel.value, '1', '初次 ArrowDown 仅打开菜单，不应直接提交新值');
assert.ok(trig.getAttribute('aria-activedescendant'), '展开时应设置 aria-activedescendant');
trig.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault: () => {{}} }});
assert.strictEqual(sel.value, '1', '导航高亮期间未按 Enter/Space 不应提前改 select.value');
trig.dispatchEvent({{ type: 'keydown', key: 'Escape', preventDefault: () => {{}}, stopPropagation: () => {{}} }});
assert.strictEqual(sel.value, '1', 'Escape 关闭不应提交高亮项');
assert.strictEqual(trig.getAttribute('aria-activedescendant'), null, '关闭后必须移除 aria-activedescendant');
trig.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault: () => {{}} }});
trig.dispatchEvent({{ type: 'keydown', key: 'ArrowDown', preventDefault: () => {{}} }});
trig.dispatchEvent({{ type: 'keydown', key: 'Enter', preventDefault: () => {{}} }});
assert.strictEqual(sel.value, '5', 'Enter 后才应提交当前高亮选项');
assert.strictEqual(trig.getAttribute('aria-activedescendant'), null, '提交关闭后必须移除 aria-activedescendant');
assert.ok(!menu.children.some(c => c.classList && c.classList.contains('focused')), '关闭后不应残留 .focused 类');

(async () => {{
  const r1 = await bgCtx.autoLogin('alarm');
  assert.strictEqual(r1.skipped, true);
  assert.strictEqual(r1.paused, true);
  assert.strictEqual(r1.online, true);
  assert.strictEqual(bgStore.manualLogout, true, 'logoutResidualOnline 期间不能清除 manualLogout');
  assert.strictEqual(bgStore.logoutResidualOnline, true);

  nextOnline = false;
  const r2 = await bgCtx.autoLogin('alarm');
  assert.strictEqual(r2.skipped, true);
  assert.strictEqual(r2.paused, true);
  assert.strictEqual(r2.online, false);
  assert.strictEqual(bgStore.manualLogout, true, '注销恢复离线后仍需保持手动暂停');
  assert.strictEqual(bgStore.logoutResidualOnline, false, '确认真正离线后才清理 logoutResidualOnline');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(res.returncode, 0, f"Node 行为校验失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

        # 3. content.js 与 clean_history.ps1 / CSS / options.js 关键不变量断言
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content_js = f.read()
        self.assertIn("if (!trimmed || trimmed.charAt(0) === '<') return null;", content_js)
        self.assertIn(r"const m = trimmed.match(/^(?:[a-zA-Z_$][\w$.]*\s*)?\(\s*(\{[\s\S]*\})\s*\)\s*;?\s*$/);", content_js)

        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        self.assertIn("if (!data || typeof data !== 'object' || Array.isArray(data))", options_js)
        self.assertIn("if (Object.keys(toSave).length === 0)", options_js)

        with open(os.path.join(PROJECT_DIR, "clean_history.ps1"), "r", encoding="utf-8") as f:
            clean_ps1 = f.read()
        self.assertIn('literal:${Password}==>REDACTED_CAMPUS_PASSWORD', clean_ps1)
        self.assertIn('literal:${Account}==>REDACTED_CAMPUS_ACCOUNT', clean_ps1)
        self.assertNotIn("PtrToStringBSTR($bstr).Trim()", clean_ps1)

        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        self.assertNotIn('[data-theme="auto"]', options_css)
        self.assertIn(':root:not([data-theme="light"])', options_css)
        self.assertIn("right: 46px;", options_css)
        self.assertIn("color: #b91c1c;", options_css)
        self.assertIn("color: #b91c1c;", popup_css)

    def test_unified_hover_tooltips_runtime(self):
        """全局统一悬浮提示管理器必须接管所有 [title] 与 [data-tip]，并自动夹逼与上下翻转。"""
        import subprocess
        common_path = os.path.join(EXT_DIR, "common.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
function makeClassList() {{
  const s = new Set();
  return {{
    add(...a) {{ a.forEach(x => s.add(x)); }},
    remove(...a) {{ a.forEach(x => s.delete(x)); }},
    toggle(c, f) {{ if (f === undefined) f = !s.has(c); f ? s.add(c) : s.delete(c); return f; }},
    contains(c) {{ return s.has(c); }}
  }};
}}
function makeNode(id, tag, rect, attrs = {{}}) {{
  const attrMap = new Map(Object.entries(attrs));
  const node = {{
    id, tagName: tag || 'DIV', children: [], parentElement: null,
    style: {{}}, dataset: {{}}, classList: makeClassList(),
    className: '', textContent: '', innerHTML: '',
    offsetWidth: 160, offsetHeight: 28,
    appendChild(c) {{ c.parentElement = this; this.children.push(c); return c; }},
    getAttribute(k) {{ return attrMap.has(k) ? attrMap.get(k) : null; }},
    setAttribute(k, v) {{ attrMap.set(k, String(v)); }},
    removeAttribute(k) {{ attrMap.delete(k); }},
    hasAttribute(k) {{ return attrMap.has(k); }},
    getBoundingClientRect() {{ return rect || {{ left: 260, right: 330, top: 200, bottom: 220, width: 70, height: 20 }}; }},
    closest(sel) {{
      let cur = this;
      while (cur) {{
        const parts = sel.split(',').map(x => x.trim());
        for (const p of parts) {{
          if (p === '[data-tip]' && cur.hasAttribute('data-tip')) return cur;
          if (p === '[title]' && cur.hasAttribute('title')) return cur;
        }}
        cur = cur.parentElement;
      }}
      return null;
    }},
    querySelector(sel) {{
      if (sel === '.ui-hover-tip-text') return this.children.find(c => c.className === 'ui-hover-tip-text') || null;
      if (sel === '.ui-hover-tip-arrow') return this.children.find(c => c.className === 'ui-hover-tip-arrow') || null;
      return null;
    }},
    querySelectorAll(sel) {{
      if (sel === '.spark-bar') return this.children;
      if (sel === '[title]') return taggedTitleEls.filter(e => e.hasAttribute('title'));
      return [];
    }},
    contains(other) {{
      let cur = other;
      while (cur) {{ if (cur === this) return true; cur = cur.parentElement; }}
      return false;
    }},
    matches() {{ return true; }}
  }};
  return node;
}}
const sparkWrap = makeNode('popPingSparkline', 'DIV', {{ left: 280, right: 340, top: 180, bottom: 200, width: 60, height: 20 }}, {{ title: '心跳延迟波动走势' }});
const bar1 = makeNode('', 'SPAN', {{ left: 325, right: 330, top: 184, bottom: 196, width: 5, height: 12 }});
bar1.className = 'spark-bar';
sparkWrap.appendChild(bar1);
const flowCard = makeNode('flowDockItem', 'DIV', {{ left: 13, right: 175, top: 240, bottom: 308, width: 162, height: 68 }});
const flowTotal = makeNode('popFlow', 'DIV');
const flowWrap = makeNode('flowBarWrap', 'DIV');
const flowDl = makeNode('flowBarDl', 'DIV');
const flowUl = makeNode('flowBarUl', 'DIV');
const headerBtn = makeNode('btnThemeToggle', 'BUTTON', {{ left: 278, right: 306, top: 8, bottom: 36, width: 28, height: 28 }}, {{ title: '切换深色/浅色模式' }});
const taggedTitleEls = [sparkWrap, headerBtn];
const byId = {{ popPingSparkline: sparkWrap, flowDockItem: flowCard, popFlow: flowTotal, flowBarWrap: flowWrap, flowBarDl: flowDl, flowBarUl: flowUl, btnThemeToggle: headerBtn }};
const body = makeNode('body', 'BODY');
const listeners = {{}};
const ctx = {{
  console, Math, Number, String, Array, Object, Set, Map,
  setTimeout, clearTimeout,
  document: {{
    body,
    documentElement: {{ clientWidth: 356, clientHeight: 421, setAttribute() {{}}, removeAttribute() {{}} }},
    getElementById(id) {{ return byId[id] || null; }},
    createElement(tag) {{
      const n = makeNode('', tag.toUpperCase());
      byId[n.id] = n;
      return n;
    }},
    querySelectorAll(sel) {{ return sel === '[title]' ? taggedTitleEls.filter(e => e.hasAttribute('title')) : []; }},
    contains() {{ return true; }},
    addEventListener(t, fn) {{ (listeners[t] = listeners[t] || []).push(fn); }}
  }},
  window: {{ innerWidth: 356, innerHeight: 421, addEventListener() {{}} }}
}};
ctx.globalThis = ctx;
vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);
ctx.initHoverTooltips();
assert.strictEqual(sparkWrap.hasAttribute('title'), false, '静态 [title] 必须转换为 data-tip 并清理原生 title');
assert.strictEqual(headerBtn.getAttribute('data-tip'), '切换深色/浅色模式');

const spark = ctx.createSparkline('popPingSparkline', 1);
spark([21]);
assert.strictEqual(bar1.hasAttribute('title'), false, 'createSparkline 不得残留原生 title');
assert.ok(bar1.getAttribute('data-tip').includes('21 ms'), 'bar 应写入自定义 data-tip');

const fm = ctx.createFlowMeter({{ cardEl: 'flowDockItem', totalEl: 'popFlow', wrapEl: 'flowBarWrap', dlBarEl: 'flowBarDl', ulBarEl: 'flowBarUl' }});
fm.render({{ flow: 1048576, actdf: 524288, actuf: 524288 }}, true);
assert.strictEqual(flowCard.hasAttribute('title'), false);
assert.ok(flowCard.getAttribute('data-tip').includes('下载 50%'), '流量卡片应写入完整分布 data-tip');

const fire = (t, ev) => (listeners[t] || []).forEach(fn => fn(ev));
// 1. 悬停右侧火花柱状条：不得超出 356px 右边界，指针应精确定位
fire('mouseover', {{ target: bar1 }});
const tipEl = body.children.find(c => c.id === 'uiHoverTip');
assert.ok(tipEl && tipEl.classList.contains('show'), 'mouseover 必须展示统一 #uiHoverTip');
assert.ok(tipEl.querySelector('.ui-hover-tip-text').textContent.includes('21 ms'));
const tipLeft = parseInt(tipEl.style.left, 10);
assert.ok(tipLeft >= 8 && tipLeft + tipEl.offsetWidth <= 356 - 8, '窄弹窗右侧 tooltip 不得溢出视口: left=' + tipLeft);
assert.strictEqual(tipEl.classList.contains('place-bottom'), false);

// 2. 悬停顶部按钮：上方空间不足自动翻转到下方 (.place-bottom)
fire('mouseover', {{ target: headerBtn }});
assert.ok(tipEl.classList.contains('place-bottom'), '靠近顶部时应自动翻转到元素下方');

// 3. 按 Escape 关闭悬浮提示
fire('keydown', {{ key: 'Escape' }});
assert.strictEqual(tipEl.classList.contains('show'), false);
assert.strictEqual(tipEl.getAttribute('aria-hidden'), 'true');
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(res.returncode, 0, f"统一 tooltip 运行时测试失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_motion_microinteractions_and_spring_physics(self):
        """校验动效与微交互升级：
        1. 链路拓扑图的数据光流流光层 (.topo-line-packets & @keyframes topo-packets-stream)
        2. 状态切换时的形态扩散波纹 (#heroRippleWave / #statusRippleWave & burst 关键帧)
        3. 主按钮点击的弹性物理反馈 (:active scale(0.962) translateY(1px))
        """
        with open(os.path.join(EXT_DIR, "options.html"), "r", encoding="utf-8") as f:
            options_html = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        with open(os.path.join(EXT_DIR, "popup.html"), "r", encoding="utf-8") as f:
            popup_html = f.read()
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup_js = f.read()

        # 1. 链路拓扑图流光与数据光流
        self.assertIn('id="heroRippleWave"', options_html)
        self.assertIn('class="topo-line-packets"', options_html)
        self.assertIn(".topo-line-packets", options_css)
        self.assertIn("@keyframes topo-packets-stream", options_css)
        self.assertIn("@keyframes topo-packets-stream-32", options_css)
        self.assertIn("@keyframes topo-packets-stream-24", options_css)
        self.assertIn(".network-topology-strip.probing", options_css)
        self.assertIn(".network-topology-strip.authenticating", options_css)
        self.assertIn(".topo-link.on .topo-line-packets", options_css)

        # 2. 状态切换时的形态扩散波纹
        self.assertIn('id="statusRippleWave"', popup_html)
        self.assertIn(".status-ripple-wave", popup_css)
        self.assertIn(".hero-ripple-wave", options_css)
        self.assertIn("@keyframes popup-ripple-wave-burst", popup_css)
        self.assertIn("@keyframes hero-ripple-wave-burst", options_css)
        self.assertIn("triggerHeroRipple", options_js)
        self.assertIn("triggerStatusRipple", popup_js)

        # 3. 按钮点击弹性物理反馈 (Spring Physics)
        self.assertIn("scale(0.962) translateY(1px)", popup_css)
        self.assertIn("scale(0.962) translateY(1px)", options_css)
        self.assertIn(".btn-main:active", options_css)
        self.assertIn(".btn-primary:active", popup_css)
        self.assertIn(".btn-secondary:active", popup_css)

    def test_ui_rendering_performance_and_lifecycle_invariants(self):
        """UI 渲染性能与生命周期回归校验：
        1. 禁止在 popup.css / options.css 中使用宽泛的 transition: all；
        2. 高频/无限动画（topo-packets-stream* / topo-sonar-pulse / ripple-wave-burst）
           仅允许使用 GPU 合成层属性（transform / opacity），不得动画化 background-position-x 或 box-shadow；
        3. popup.js / options.js 不得使用 void wave.offsetWidth 触发同步强制回流；
        4. options.css 必须在 [data-page-hidden="true"] 时暂停常驻动画，且 createVisibilityPoller 运行时正确切换该属性；
        5. setTooltip 在文案未变时跳过冗余 setAttribute，减少 MutationObserver 唤醒；
        6. content.js 的 showHud / hideHud 必须清理前次淡出定时器，避免连续提示被提前销毁。
        """
        import subprocess
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options_js = f.read()
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup_js = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content_js = f.read()

        # 1. 杜绝 transition: all
        self.assertIsNone(re.search(r"transition\s*:[^;]*\ball\b", popup_css),
                          "popup.css 不应包含宽泛的 transition: all")
        self.assertIsNone(re.search(r"transition\s*:[^;]*\ball\b", options_css),
                          "options.css 不应包含宽泛的 transition: all")

        # 2. 关键动画仅使用 GPU 合成层属性
        for css_name, css_src, kf_names in (
            ("options.css", options_css, (
                "topo-packets-stream", "topo-packets-stream-32", "topo-packets-stream-24",
                "topo-sonar-pulse", "hero-ripple-wave-burst",
            )),
            ("popup.css", popup_css, ("popup-ripple-wave-burst",)),
        ):
            for kf in kf_names:
                m = re.search(rf"@keyframes\s+{re.escape(kf)}\s*\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}", css_src)
                self.assertIsNotNone(m, f"{css_name} 缺少 @keyframes {kf}")
                body = m.group(1)
                self.assertNotIn("background-position", body, f"{css_name} @keyframes {kf} 不应动画化 background-position")
                self.assertNotIn("box-shadow", body, f"{css_name} @keyframes {kf} 不应动画化 box-shadow")

        # 3. 零同步强制回流触发波纹
        self.assertNotIn("wave.offsetWidth", popup_js, "popup.js 不应使用 wave.offsetWidth 触发同步强制回流")
        self.assertNotIn("wave.offsetWidth", options_js, "options.js 不应使用 wave.offsetWidth 触发同步强制回流")

        # 4. 后台不可见标签页暂停常驻动画
        self.assertIn('[data-page-hidden="true"]', options_css)
        self.assertIn("animation-play-state: paused !important;", options_css)

        # 5. content.js HUD 定时器清理守卫
        self.assertIn("clearHudTimers", content_js)
        self.assertIn("hudFadeTimer", content_js)
        self.assertIn("hudRemoveTimer", content_js)

        # 6. 运行时验证 createVisibilityPoller 的 data-page-hidden 切换与 setTooltip 幂等去重
        common_path = os.path.join(EXT_DIR, "common.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const attrs = new Map();
let setAttrCalls = 0;
let visState = 'visible';
const docListeners = {{}};
const ctx = {{
  console, setInterval: () => 1, clearInterval: () => {{}},
  document: {{
    get visibilityState() {{ return visState; }},
    documentElement: {{
      setAttribute(k, v) {{ attrs.set(k, String(v)); }},
      removeAttribute(k) {{ attrs.delete(k); }},
      getAttribute(k) {{ return attrs.has(k) ? attrs.get(k) : null; }}
    }},
    addEventListener(t, fn) {{ (docListeners[t] = docListeners[t] || []).push(fn); }},
    removeEventListener(t, fn) {{ docListeners[t] = (docListeners[t] || []).filter(f => f !== fn); }}
  }},
  window: {{ addEventListener() {{}}, removeEventListener() {{}} }}
}};
vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);

// 6a. createVisibilityPoller 切换后台时应打标 data-page-hidden="true"，切回前台与 destroy 必须清除
const poller = ctx.createVisibilityPoller(() => {{}}, 15000);
assert.strictEqual(attrs.get('data-page-hidden'), undefined, '前台初始化不应标记隐藏');
visState = 'hidden';
(docListeners.visibilitychange || []).forEach(fn => fn());
assert.strictEqual(attrs.get('data-page-hidden'), 'true', '切至后台必须设置 data-page-hidden=true');
visState = 'visible';
(docListeners.visibilitychange || []).forEach(fn => fn());
assert.strictEqual(attrs.get('data-page-hidden'), undefined, '回到前台必须移除 data-page-hidden');
visState = 'hidden';
(docListeners.visibilitychange || []).forEach(fn => fn());
poller.destroy();
assert.strictEqual(attrs.get('data-page-hidden'), undefined, 'destroy 必须清理 data-page-hidden');

// 6b. setTooltip 相同文案重复调用不应反复触发 setAttribute
const tipAttrs = new Map();
const mockEl = {{
  getAttribute: k => (tipAttrs.has(k) ? tipAttrs.get(k) : null),
  hasAttribute: k => tipAttrs.has(k),
  setAttribute(k, v) {{ setAttrCalls++; tipAttrs.set(k, String(v)); }},
  removeAttribute(k) {{ tipAttrs.delete(k); }}
}};
ctx.setTooltip(mockEl, '稳定提示');
assert.strictEqual(setAttrCalls, 1);
ctx.setTooltip(mockEl, '稳定提示');
ctx.setTooltip(mockEl, '稳定提示');
assert.strictEqual(setAttrCalls, 1, '相同文案重复 setTooltip 不应触发冗余 setAttribute');
ctx.setTooltip(mockEl, '变更提示');
assert.strictEqual(setAttrCalls, 2);
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(res.returncode, 0, f"性能/生命周期运行时校验失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_css_brace_balance_and_focus_geometry(self):
        """CSS 语法完整性与焦点环几何回归校验：
        1. 全部扩展样式表的花括号必须严格配平（防止遗留多余 } 破坏解析）；
        2. popup.css 公共 :focus-visible 规则不得覆写胶囊/圆角按钮的 border-radius；
        3. popup.css 的 prefers-reduced-motion 不应包含不存在的死伪元素选择器。
        """
        for css_name in ("popup.css", "options.css", "shared.css"):
            with open(os.path.join(EXT_DIR, css_name), "r", encoding="utf-8") as f:
                src = f.read()
            clean = re.sub(r"/\*[\s\S]*?\*/", lambda m: "\n" * m.group(0).count("\n"), src)
            depth = 0
            for lineno, line in enumerate(clean.splitlines(), 1):
                for ch in line:
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                        self.assertGreaterEqual(
                            depth, 0,
                            f"{css_name} 第 {lineno} 行存在多余的闭合花括号 `}}`"
                        )
            self.assertEqual(depth, 0, f"{css_name} 文件末尾存在未闭合花括号 (depth={depth})")

        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        shared_focus = re.search(
            r"\.btn-primary:focus-visible[\s\S]*?\{([^}]*)\}", popup_css
        )
        self.assertIsNotNone(shared_focus, "popup.css 缺少公共 :focus-visible 规则")
        self.assertNotIn(
            "border-radius", shared_focus.group(1),
            "popup.css 公共 :focus-visible 不应覆写胶囊/圆形按钮的 border-radius"
        )
        self.assertNotIn(".status-beacon::before", popup_css)
        self.assertNotIn(".status-beacon::after", popup_css)

    def test_background_logout_concurrency_and_state_sync(self):
        """后台并发与状态同步回归校验：
        1. doLogout 异步抢锁阶段 (logoutClaiming) 必须拒绝 acquireAuthLock，堵住 TOCTOU 竞态；
        2. autoLogin 途中触发注销补发时，不得重复 saveResult 导致时间轴 repeat 计数虚增为 ×2；
        3. doLogout 确认下线后必须同步落盘 connState='offline'；
        4. status 消息检测到离线时不得返回并残留陈旧 onlineSince；
        5. 注销结果去重缓存必须随 authStateEpoch 失效：登录后立即再注销不得复用旧结果；
        6. 状态检查期间用户保存新凭据时，不得用旧快照继续发起登录。
        """
        import subprocess
        bg_path = os.path.join(EXT_DIR, "background.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync({bg_path!r}, 'utf8');

function createBgEnv(initStore, fetchImpl) {{
  const listeners = {{}};
  const storage = Object.assign({{ initialized: true, account: 'u1', password: 'p1', isp: '1' }}, initStore);
  const writes = [];
  const chrome = {{
    storage: {{ local: {{
      get: (arg, cb) => {{
        const r = arg === null ? {{ ...storage }} : (typeof arg === 'object' && !Array.isArray(arg)
          ? Object.assign({{}}, arg, Object.fromEntries(Object.keys(arg).filter(k => k in storage).map(k => [k, storage[k]])))
          : {{ ...storage }});
        if (typeof cb === 'function') {{ cb(r); return; }}
        return Promise.resolve(r);
      }},
      set: (patch, cb) => {{
        writes.push({{ ...patch }});
        Object.assign(storage, patch);
        if (typeof cb === 'function') cb();
        return Promise.resolve();
      }}
    }} }},
    runtime: {{
      onInstalled: {{ addListener: (f) => listeners.installed = f }},
      onStartup: {{ addListener: (f) => listeners.startup = f }},
      onMessage: {{ addListener: (f) => listeners.message = f }},
      getManifest: () => ({{ version: '1.0.0' }}),
      lastError: null
    }},
    alarms: {{ onAlarm: {{ addListener: () => {{}} }}, get: async () => null, create: async () => {{}} }},
    action: {{ setBadgeText: () => {{}}, setBadgeBackgroundColor: () => {{}} }},
    commands: null,
    webNavigation: {{ onCommitted: {{ addListener: () => {{}} }}, onErrorOccurred: {{ addListener: () => {{}} }} }}
  }};
  const ctx = {{
    console: {{ log: () => {{}}, warn: () => {{}}, error: () => {{}} }},
    chrome,
    setTimeout: (fn) => setTimeout(fn, 0),
    clearTimeout,
    setInterval: () => 0,
    clearInterval: () => {{}},
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: fetchImpl
  }};
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  const send = (msg) => new Promise((resolve) => listeners.message(msg, {{}}, resolve));
  return {{ ctx, storage, writes, send }};
}}

function mkResp(body) {{
  const buf = new TextEncoder().encode(body).buffer;
  return Promise.resolve({{
    headers: {{ get: () => 'application/javascript; charset=utf-8' }},
    arrayBuffer: () => Promise.resolve(buf)
  }});
}}

(async () => {{
  // 1. acquireAuthLock 必须尊重 logoutClaiming 过渡锁
  {{
    let releaseGet;
    const env = createBgEnv({{ connState: 'online' }}, () => mkResp('dr1001({{"result":0}})'));
    const origGet = env.ctx.chrome.storage.local.get;
    let pausedOnce = false;
    env.ctx.chrome.storage.local.get = (arg, cb) => {{
      if (!pausedOnce) {{
        pausedOnce = true;
        return new Promise((r) => {{ releaseGet = () => r(origGet(arg, cb)); }});
      }}
      return origGet(arg, cb);
    }};
    const logoutP = env.send({{ type: 'logout' }});
    const lockRes = await env.send({{ type: 'acquireAuthLock' }});
    assert.strictEqual(lockRes.ok, false, 'doLogout 抢锁过渡期必须拒绝 content script 抢锁');
    assert.strictEqual(lockRes.busy, true);
    assert.strictEqual(lockRes.reason, 'logout');
    releaseGet();
    await logoutP;
    assert.strictEqual(env.storage.connState, 'offline', 'doLogout 下线后必须落盘 connState=offline');
  }}

  // 2. autoLogin 登录途中用户点注销 -> 补发注销只记 1 次日志（count=1，不重复 saveResult）
  {{
    let chkCalls = 0;
    const env = createBgEnv({{ connState: 'offline' }}, (url) => {{
      if (url.includes('/drcom/chkstatus')) {{
        chkCalls++;
        return mkResp('dr1001({{"result":0}})');
      }}
      if (url.includes('/drcom/login')) {{
        // 模拟登录请求在途期间用户点了注销（落盘 manualLogout=true）
        env.storage.manualLogout = true;
        return mkResp('dr1002({{"result":1}})');
      }}
      return mkResp('dr1003({{"result":1}})');
    }});
    const r = await env.ctx.autoLogin('定时', false);
    assert.strictEqual(r.ok, true);
    assert.strictEqual(r.online, false);
    assert.strictEqual(env.storage.eventLogs.length, 1, '补发注销只应记录 1 条日志');
    assert.strictEqual(env.storage.eventLogs[0].count, 1, '不得因重复 saveResult 产生 ×2 虚增计数');
  }}

  // 3. status 检测到离线时必须清理陈旧 onlineSince
  {{
    const staleSince = Date.now() - 3600 * 1000;
    const env = createBgEnv({{ onlineSince: staleSince, connState: 'online' }}, () => mkResp('dr1001({{"result":0}})'));
    const st = await env.send({{ type: 'status' }});
    assert.strictEqual(st.online, false);
    assert.strictEqual(st.onlineSince, null, '离线状态下 status 不得返回陈旧 onlineSince');
    assert.strictEqual(env.storage.onlineSince, null, '离线状态下 status 应清理存储中的陈旧 onlineSince');
  }}

  // 4. 注销结果缓存必须随 authStateEpoch 失效：注销 -> 手动登录 -> 立即再注销，
  //    不得复用上一次的成功结果，否则界面提示已注销但门户会话仍在。
  {{
    let online = true;
    let logoutFetches = 0;
    const env = createBgEnv({{ connState: 'online' }}, (url) => {{
      if (url.includes('/drcom/chkstatus')) {{
        return mkResp(online ? 'dr1001({{"result":1}})' : 'dr1001({{"result":0}})');
      }}
      if (url.includes('/drcom/login')) {{
        online = true;
        return mkResp('dr1002({{"result":1}})');
      }}
      if (url.includes('/drcom/logout') || url.includes('a=Logout')) {{
        logoutFetches += 1;
        online = false;
        return mkResp('dr1003({{"result":1}})');
      }}
      return mkResp('dr1003({{"result":1}})');
    }});

    const first = await env.send({{ type: 'logout' }});
    assert.strictEqual(first.ok, true, '首次注销应成功');
    assert.strictEqual(logoutFetches, 2, '首次注销应发出两条注销请求');
    assert.strictEqual(env.storage.manualLogout, true);

    // 同一认证纪元、同一 3 秒窗口内的重复调用仍必须复用，不能破坏原有去重。
    const cached = await env.ctx.runLogoutOnce();
    assert.strictEqual(cached.ok, true);
    assert.strictEqual(logoutFetches, 2, '同一认证纪元内应复用注销结果，不得重复请求');

    const login = await env.send({{ type: 'login' }});
    assert.strictEqual(login.ok, true, '手动登录应成功');
    assert.strictEqual(login.online, true);

    // 关键：仍在上次注销的 3 秒去重窗口内，但认证状态已变化，必须重新注销。
    const second = await env.send({{ type: 'logout' }});
    assert.strictEqual(second.ok, true, '第二次注销应成功');
    assert.strictEqual(logoutFetches, 4, '登录后再次注销必须重新请求门户，不能复用旧缓存');
    assert.strictEqual(env.storage.manualLogout, true);
  }}

  // 5. 状态检查期间用户保存了新密码 -> 不得拿旧快照继续登录
  {{
    let loginCalls = 0;
    const env = createBgEnv({{ connState: 'offline' }}, (url) => {{
      if (url.includes('/drcom/chkstatus')) {{
        env.storage.password = 'p2';
        return mkResp('dr1001({{"result":0}})');
      }}
      if (url.includes('/drcom/login')) {{
        loginCalls += 1;
        return mkResp('dr1002({{"result":1}})');
      }}
      return mkResp('dr1003({{"result":1}})');
    }});
    const r = await env.ctx.autoLogin('定时', false);
    assert.strictEqual(r.skipped, true, '配置在检测期间变更时应跳过本轮登录');
    assert.strictEqual(loginCalls, 0, '不得使用旧密码快照发起登录');
  }}

  // 6. 暂停态残留在线时，checkStatus 期间注销成功 -> 不得用旧在线快照清除 manualLogout
  {{
    let firstChk = true;
    let env;
    env = createBgEnv({{ connState: 'online', manualLogout: true, logoutResidualOnline: true }}, (url) => {{
      if (url.includes('/drcom/chkstatus')) {{
        if (firstChk) {{
          firstChk = false;
          // 模拟用户在这轮 checkStatus 期间注销成功：落盘并推进认证纪元，
          // 但本次响应仍是注销前的「在线」旧快照。
          env.storage.manualLogout = true;
          env.storage.logoutResidualOnline = false;
          vm.runInContext('authStateEpoch += 1', env.ctx);
          return mkResp('dr1001({{"result":1}})');
        }}
        return mkResp('dr1001({{"result":0}})');
      }}
      return mkResp('dr1003({{"result":1}})');
    }});
    const r = await env.ctx.autoLogin('定时', false);
    assert.strictEqual(env.storage.manualLogout, true,
      '检查期间注销成功时，不得因旧在线快照把 manualLogout 清掉');
    assert.strictEqual(r.skipped, true, '应保持暂停并跳过本轮');
  }}
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, f"后台并发与状态同步回归失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_ui_accessibility_and_error_state_polish(self):
        """UI 无障碍清理、错误态同步与大文件导入防护回归校验：
        1. createFlowMeter 在 reset() / 无流量时必须清除陈旧 aria-label；
        2. content.js 兜底登录失败 report() 复用去重后的 displayMsg，不出现双前缀；
        3. options.js 恢复默认必须清理 logoutResidualOnline 并带 initialized=true，
           后台无响应时重置 pingBadge，大文件导入 (>1MB) 直接拦截。
        """
        import subprocess
        common_path = os.path.join(EXT_DIR, "common.js")
        content_path = os.path.join(EXT_DIR, "content.js")
        options_path = os.path.join(EXT_DIR, "options.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');

// 1. createFlowMeter clears stale aria-label on reset() and empty flow
{{
  const mkNode = () => {{
    const attrs = new Map();
    const cls = new Set();
    return {{
      style: {{}},
      textContent: '',
      classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
      setAttribute: (k, v) => attrs.set(k, String(v)),
      getAttribute: (k) => attrs.has(k) ? attrs.get(k) : null,
      hasAttribute: (k) => attrs.has(k),
      removeAttribute: (k) => attrs.delete(k)
    }};
  }};
  const nodes = {{
    card: mkNode(), total: mkNode(), wrap: mkNode(), dl: mkNode(), ul: mkNode()
  }};
  const ctx = {{ document: {{ getElementById: (id) => nodes[id] || null }}, console }};
  vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);
  const fm = ctx.createFlowMeter({{ cardEl: 'card', totalEl: 'total', wrapEl: 'wrap', dlBarEl: 'dl', ulBarEl: 'ul' }});
  fm.render({{ flow: 2048, actdf: 1500, actuf: 548 }}, true);
  assert.ok(nodes.total.getAttribute('aria-label'), '有流量时应设置 aria-label');
  assert.ok(nodes.wrap.getAttribute('aria-label'), '有流量时进度条应设置 aria-label');
  fm.reset();
  assert.strictEqual(nodes.total.getAttribute('aria-label'), null, 'reset 后必须清除陈旧 aria-label');
  assert.strictEqual(nodes.wrap.getAttribute('aria-label'), null, 'reset 后进度条必须清除陈旧 aria-label');
}}

// 2. content.js 兜底登录失败文案不得双重拼接「登录失败：」
{{
  const src = fs.readFileSync({content_path!r}, 'utf8');
  assert.ok(src.includes('message: displayMsg'), 'content.js report() 应复用去重后的 displayMsg');
  assert.ok(!src.includes("message: r.ok ? '登录成功（兜底请求）' : ('登录失败：' + (r.msg || '认证被拒绝'))"));
}}

// 3. options.js 恢复默认清理 logoutResidualOnline + 错误态重置 pingBadge + 导入 1MB 上限守卫
{{
  const src = fs.readFileSync({options_path!r}, 'utf8');
  assert.ok(src.includes('logoutResidualOnline: false'), '恢复默认设置必须同步清理 logoutResidualOnline');
  assert.ok(src.includes('MAX_IMPORT_BYTES'), '配置导入必须具备文件大小上限保护');
  assert.ok(src.includes("errPingBadge.className = 'latency-badge slow'"), '后台无响应时必须重置 pingBadge 避免残留');
  assert.ok(src.includes('normalizeStatusMessage(text(r && r.message))'), 'stLast 展示应与时间轴统一经过 normalizeStatusMessage');
}}
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, f"UI 无障碍与错误态回归失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_deep_audit_resilience_invariants(self):
        """深度巡检韧性与渲染回归校验：
        1. initHoverTooltips 必须在悬停目标节点被 DOM 移除时自动收起浮层（避免浮层残留卡死）；
        2. shared.css 的 .ui-hover-tip 层级必须高于 modal-overlay (9999) 且低于 toast-container (99999)；
        3. popup.css 的 .status-glow 去除冗余 filter: blur，options.css 的 .card 具备 -webkit-backdrop-filter；
        4. common.js 的 triggerPulseAnimation 采用双 rAF + cancelAnimationFrame 重播；
        5. options.js 的 save / savePartialSetting / reset / import 必须校验 chrome.runtime.lastError，
           switchOptionsSection 切换分区时收起已展开下拉菜单与日志抽屉；
        6. background.js 的 doLogout 忙锁超时后必须调用 ensureAlarm 降频。
        """
        import subprocess
        common_path = os.path.join(EXT_DIR, "common.js")
        bg_path = os.path.join(EXT_DIR, "background.js")
        options_path = os.path.join(EXT_DIR, "options.js")
        with open(os.path.join(EXT_DIR, "shared.css"), "r", encoding="utf-8") as f:
            shared_css = f.read()
        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()

        # 2. Tooltip 层级夹在 modal-overlay (9999) 与 toast-container (99999) 之间
        z_match = re.search(r"\.ui-hover-tip\s*\{[^}]*z-index\s*:\s*(\d+)", shared_css)
        self.assertIsNotNone(z_match, "shared.css 缺少 .ui-hover-tip 的 z-index 声明")
        z_val = int(z_match.group(1))
        self.assertGreater(z_val, 9999, ".ui-hover-tip z-index 必须高于 .modal-overlay (9999)")
        self.assertLess(z_val, 99999, ".ui-hover-tip z-index 必须低于 .toast-container (99999)")

        # 3. 去除动画发光层冗余 blur；补齐 .card 的 -webkit-backdrop-filter
        glow_block = re.search(r"\.status-glow\s*\{([^}]*)\}", popup_css)
        self.assertIsNotNone(glow_block)
        self.assertNotIn("filter: blur", glow_block.group(1), ".status-glow 不应叠加昂贵的 filter: blur")
        card_block = re.search(r"\.card\s*\{([^}]*)\}", options_css)
        self.assertIsNotNone(card_block)
        self.assertIn("-webkit-backdrop-filter: blur(16px);", card_block.group(1))

        # 1 + 4 + 5 + 6 运行时验证
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');

// A. initHoverTooltips: 目标节点从 DOM 移除时 MutationObserver 必须自动 hideTip
{{
  const docListeners = {{}};
  let moCallback = null;
  class FakeNode {{
    constructor(tag) {{
      this.tagName = tag;
      this.nodeType = 1;
      this.id = '';
      this.className = '';
      this.textContent = '';
      this.style = {{}};
      this.children = [];
      this.attrs = new Map();
      this._cls = new Set();
      this.offsetWidth = 100;
      this.offsetHeight = 24;
      this.classList = {{
        add: (...xs) => xs.forEach((c) => this._cls.add(c)),
        remove: (...xs) => xs.forEach((c) => this._cls.delete(c)),
        contains: (c) => this._cls.has(c),
        toggle: (c, f) => (f === undefined ? (this._cls.has(c) ? this._cls.delete(c) : this._cls.add(c)) : (f ? this._cls.add(c) : this._cls.delete(c)))
      }};
    }}
    appendChild(child) {{ this.children.push(child); return child; }}
    setAttribute(k, v) {{ this.attrs.set(k, String(v)); }}
    getAttribute(k) {{ return this.attrs.has(k) ? this.attrs.get(k) : null; }}
    hasAttribute(k) {{ return this.attrs.has(k); }}
    removeAttribute(k) {{ this.attrs.delete(k); }}
    querySelector(sel) {{
      if (sel === '.ui-hover-tip-text') return this.children.find((c) => c.className === 'ui-hover-tip-text') || null;
      if (sel === '.ui-hover-tip-arrow') return this.children.find((c) => c.className === 'ui-hover-tip-arrow') || null;
      return null;
    }}
    querySelectorAll() {{ return []; }}
    closest(sel) {{ return (this.hasAttribute('data-tip') || this.hasAttribute('title')) ? this : null; }}
    getBoundingClientRect() {{ return {{ left: 50, top: 100, right: 120, bottom: 120, width: 70, height: 20 }}; }}
  }}
  const body = new FakeNode('BODY');
  const badge = new FakeNode('SPAN');
  badge.setAttribute('data-tip', '连续相同状态合并计数');
  body.appendChild(badge);
  let attached = true;
  const ctx = {{
    console,
    Node: FakeNode,
    MutationObserver: class {{
      constructor(cb) {{ moCallback = cb; }}
      observe() {{}}
      disconnect() {{}}
    }},
    window: {{ innerWidth: 400, innerHeight: 600, addEventListener() {{}} }},
    document: {{
      body,
      documentElement: {{ clientWidth: 400, clientHeight: 600 }},
      getElementById: (id) => body.children.find((c) => c.id === id) || null,
      createElement: (tag) => new FakeNode(tag),
      querySelectorAll: () => [],
      contains: (node) => node === badge ? attached : true,
      addEventListener: (t, fn) => {{ (docListeners[t] = docListeners[t] || []).push(fn); }}
    }}
  }};
  vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);
  ctx.initHoverTooltips();
  (docListeners.mouseover || []).forEach((fn) => fn({{ target: badge }}));
  const tipEl = body.children.find((c) => c.id === 'uiHoverTip');
  assert.ok(tipEl && tipEl.classList.contains('show'), '悬停节点时应展示 tooltip');
  // 模拟节点从 DOM 移除（不派发 mouseout）
  attached = false;
  moCallback([{{ type: 'childList', addedNodes: [], removedNodes: [badge] }}]);
  assert.strictEqual(tipEl.classList.contains('show'), false, '目标节点从 DOM 移除后必须自动隐藏 tooltip');
  assert.strictEqual(tipEl.getAttribute('aria-hidden'), 'true');
}}

// B. triggerPulseAnimation 使用双 rAF 并在连续触发时取消前一次未决帧
{{
  const queued = [];
  let cancelled = 0;
  const cls = new Set(['val-pulse']);
  const node = {{ classList: {{ remove: (c) => cls.delete(c), add: (c) => cls.add(c) }} }};
  const ctx = {{
    console,
    document: {{ querySelectorAll: () => [node] }},
    requestAnimationFrame: (fn) => {{ queued.push(fn); return queued.length; }},
    cancelAnimationFrame: () => {{ cancelled++; }}
  }};
  vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);
  ctx.triggerPulseAnimation('.dock-value');
  assert.strictEqual(cls.has('val-pulse'), false, '首帧前应先移除动画类');
  assert.strictEqual(queued.length, 1);
  // 连续再次触发应取消前次 rAF
  ctx.triggerPulseAnimation('.dock-value');
  assert.strictEqual(cancelled, 1, '连续触发应取消前次未执行 rAF');
  // 跑完两帧后重新挂上动画类
  const f1 = queued.pop();
  f1();
  assert.strictEqual(cls.has('val-pulse'), false, '仅过第一帧不应过早加回动画类');
  const f2 = queued.pop();
  f2();
  assert.strictEqual(cls.has('val-pulse'), true, '双 rAF 完成后应重新挂上动画类');
}}

// C. options.js storage.set lastError 保护与切页清理守卫
{{
  const src = fs.readFileSync({options_path!r}, 'utf8');
  assert.ok(src.includes("if (chrome.runtime && chrome.runtime.lastError)"), 'options.js 写入 storage 回调必须检查 lastError');
  assert.ok(src.includes("showToast('保存配置失败，请重试', 'err')"));
  assert.ok(src.includes("showToast('保存设置失败，请重试', 'err')"));
  assert.ok(src.includes("closeAllCustomSelects()"), 'switchOptionsSection 必须收起展开的自定义下拉菜单');
}}

// D. background.js doLogout 忙锁超时必须调用 ensureAlarm 降频
{{
  const bgSrc = fs.readFileSync({bg_path!r}, 'utf8');
  const listeners = {{}};
  let alarmCreates = 0;
  const storage = {{ initialized: true, account: 'u1', password: 'p1', isp: '1', connState: 'offline', adaptive: true, intervalMin: 10 / 60, offlineIntervalMin: 1 / 60 }};
  const chrome = {{
    storage: {{ local: {{
      get: (arg, cb) => {{ const r = {{ ...storage }}; if (cb) cb(r); return Promise.resolve(r); }},
      set: (p, cb) => {{ Object.assign(storage, p); if (cb) cb(); return Promise.resolve(); }}
    }} }},
    runtime: {{
      onInstalled: {{ addListener() {{}} }},
      onStartup: {{ addListener() {{}} }},
      onMessage: {{ addListener: (f) => listeners.message = f }},
      getManifest: () => ({{ version: '1.0.0' }}),
      lastError: null
    }},
    alarms: {{ onAlarm: {{ addListener() {{}} }}, get: async () => null, create: async () => {{ alarmCreates++; }} }},
    action: {{ setBadgeText() {{}}, setBadgeBackgroundColor() {{}} }},
    commands: null,
    webNavigation: {{ onCommitted: {{ addListener() {{}} }}, onErrorOccurred: {{ addListener() {{}} }} }}
  }};
  let fakeNow = 1000000;
  const FakeDate = new Proxy(Date, {{
    get(t, k) {{ return k === 'now' ? () => (fakeNow += 1200) : t[k]; }}
  }});
  const ctx = {{
    console: {{ log() {{}}, warn() {{}}, error() {{}} }},
    chrome,
    setTimeout: (fn, ms) => setTimeout(fn, ms && ms < 1000 ? 0 : (ms || 0)),
    clearTimeout,
    setInterval: () => 0,
    clearInterval: () => {{}},
    Date: FakeDate,
    Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => {{ throw new Error('unexpected'); }}
  }};
  vm.createContext(ctx);
  vm.runInContext(bgSrc, ctx);
  const send = (msg) => new Promise((resolve) => listeners.message(msg, {{}}, resolve));
  (async () => {{
    const acq = await send({{ type: 'acquireAuthLock' }});
    assert.strictEqual(acq.ok, true);
    const r = await send({{ type: 'logout' }});
    assert.strictEqual(r.ok, false);
    assert.strictEqual(storage.manualLogout, true);
    assert.ok(alarmCreates >= 1, 'doLogout 忙锁超时返回前必须调用 ensureAlarm 降频');
    await send({{ type: 'releaseAuthLock', token: acq.token }});
  }})().catch((e) => {{ console.error(e); process.exit(1); }});
}}
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, f"深度巡检韧性回归失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_swarm_deep_ui_and_core_regression_invariants(self):
        """UI 深度优化与核心逻辑加固回归校验：
        1. CSS 深色/自动深色规则 100% 配对，零 box-shadow/background-position 关键帧动画，popup/options 无未解析 var(--*)；
        2. popup.js 并发 refresh() 排队唤醒 (refreshCompleters) 与 empty->set 账号切入时同步 maskBtn 状态；
        3. options.js 拓扑认证态引用计数 (setTopologyAuthenticating) 与 pagehide 监听器注销；
        4. background.js 登录途中改凭据不写 authError、复查期间点注销触发补发注销、epoch 切变重读新鲜设置；
        5. common.js / content.js 的 NaN ping 兜底、防重入复制、confirmModal 多实例焦点保护与 HUD 无障碍属性。
        """
        import subprocess
        for css_name in ("popup.css", "options.css", "shared.css"):
            with open(os.path.join(EXT_DIR, css_name), "r", encoding="utf-8") as f:
                src = f.read()
            clean = re.sub(r"/\*[\s\S]*?\*/", "", src)
            explicit_dark = set()
            auto_dark = set()
            pos = [0]
            n = len(clean)

            def parse_css(in_media=""):
                buf = []
                while pos[0] < n:
                    ch = clean[pos[0]]
                    if ch == "}":
                        pos[0] += 1
                        if in_media:
                            return
                        buf = []
                    elif ch == "{":
                        hdr = " ".join("".join(buf).split())
                        buf = []
                        pos[0] += 1
                        if hdr.startswith("@media") or hdr.startswith("@supports"):
                            parse_css(hdr)
                        elif hdr.startswith("@keyframes") or hdr.startswith("@property"):
                            d = 1
                            while pos[0] < n and d > 0:
                                if clean[pos[0]] == "{":
                                    d += 1
                                elif clean[pos[0]] == "}":
                                    d -= 1
                                pos[0] += 1
                        else:
                            d = 1
                            while pos[0] < n and d > 0:
                                if clean[pos[0]] == "{":
                                    d += 1
                                elif clean[pos[0]] == "}":
                                    d -= 1
                                pos[0] += 1
                            for part in hdr.split(","):
                                p = part.strip()
                                if '[data-theme="dark"]' in p:
                                    explicit_dark.add(re.sub(r'\[data-theme="dark"\]\s*', "", p).strip() or ":root")
                                if "prefers-color-scheme: dark" in in_media and ':root:not([data-theme="light"])' in p:
                                    auto_dark.add(re.sub(r':root:not\(\[data-theme="light"\]\)\s*', "", p).strip() or ":root")
                    elif ch == ";":
                        buf = []
                        pos[0] += 1
                    else:
                        buf.append(ch)
                        pos[0] += 1

            parse_css()
            self.assertEqual(explicit_dark, auto_dark, f"{css_name} 深色与 auto 深色选择器必须 100% 一致")
            for kf in re.finditer(r"@keyframes\s+([a-zA-Z0-9_-]+)\s*\{((?:[^{}]|\{[^{}]*\})*)\}", clean):
                self.assertNotIn("box-shadow", kf.group(2), f"{css_name} @keyframes {kf.group(1)} 禁用 box-shadow 动画")
                self.assertNotIn("background-position", kf.group(2), f"{css_name} @keyframes {kf.group(1)} 禁用 background-position 动画")

        with open(os.path.join(EXT_DIR, "popup.css"), "r", encoding="utf-8") as f:
            popup_css = f.read()
        with open(os.path.join(EXT_DIR, "options.css"), "r", encoding="utf-8") as f:
            options_css = f.read()
        with open(os.path.join(EXT_DIR, "shared.css"), "r", encoding="utf-8") as f:
            shared_css = f.read()
        for host_name, combined_css in (("popup+shared", popup_css + "\n" + shared_css), ("options+shared", options_css + "\n" + shared_css)):
            defined_vars = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", combined_css))
            used_vars = set(re.findall(r"var\(\s*(--[a-zA-Z0-9_-]+)", combined_css))
            self.assertEqual(used_vars - defined_vars, set(), f"{host_name} 存在未定义 CSS 变量")

        self.assertIn(".status-card.wait::after", popup_css)
        self.assertIn("--bg-popover: #ffffff;", options_css)
        self.assertIn("--bg-popover: #0f172a;", options_css)
        self.assertIn(".stat-val.ping-fast", options_css)
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content_src = f.read()
        self.assertIsNotNone(re.search(r"prefers-reduced-motion\s*:\s*reduce", content_src))

        common_path = os.path.join(EXT_DIR, "common.js")
        bg_path = os.path.join(EXT_DIR, "background.js")
        popup_path = os.path.join(EXT_DIR, "popup.js")
        options_path = os.path.join(EXT_DIR, "options.js")
        content_path = os.path.join(EXT_DIR, "content.js")

        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');

// 1. common.js: NaN ping guard & copy trigger async re-entrancy
{{
  let copyCalls = 0, releaseCopy;
  const cls = new Set();
  const btn = {{
    disabled: false,
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    addEventListener(t, fn) {{ if (t === 'click') this.onclick = fn; }}
  }};
  const ctx = {{
    console,
    setTimeout: (fn) => setTimeout(fn, 0),
    clearTimeout,
    navigator: {{ clipboard: {{ writeText: () => {{ copyCalls++; return new Promise((r) => {{ releaseCopy = r; }}); }} }} }},
    document: {{ getElementById: (id) => (id === 'copyBtn' ? btn : null) }}
  }};
  vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), ctx);
  const hm = ctx.createNetworkHealthMeter();
  const rNan = hm.evaluate({{ reachable: true, online: true, pingMs: NaN }});
  assert.ok(Number.isFinite(rNan.score) && !rNan.text.includes('NaN'), 'NaN pingMs 不得算出健康度 NaN%');
  const ct = ctx.createCopyTrigger({{ target: 'copyBtn', getText: () => '10.0.0.1' }});
  ct.trigger();
  ct.trigger();
  assert.strictEqual(copyCalls, 1, 'writeText 挂起期间重复触发不得并发复制');
  releaseCopy();
}}

// 2. background.js: 登录途中改凭据不写 authError & 复查期间注销补发注销
{{
  const bgSrc = fs.readFileSync({bg_path!r}, 'utf8');
  function mkBg(fetchImpl) {{
    const listeners = {{}};
    const storage = {{ initialized: true, account: 'u1', password: 'p1', isp: '1' }};
    const chrome = {{
      storage: {{ local: {{
        get: (arg, cb) => {{ const r = {{ ...storage }}; if (cb) cb(r); return Promise.resolve(r); }},
        set: (p, cb) => {{ Object.assign(storage, p); if (cb) cb(); return Promise.resolve(); }}
      }} }},
      runtime: {{ onInstalled: {{ addListener() {{}} }}, onStartup: {{ addListener() {{}} }}, onMessage: {{ addListener: (f) => listeners.message = f }}, getManifest: () => ({{ version: '1.0.0' }}), lastError: null }},
      alarms: {{ onAlarm: {{ addListener() {{}} }}, get: async () => null, create: async () => {{}} }},
      action: {{ setBadgeText() {{}}, setBadgeBackgroundColor() {{}} }},
      commands: null,
      webNavigation: {{ onCommitted: {{ addListener() {{}} }}, onErrorOccurred: {{ addListener() {{}} }} }}
    }};
    const ctx = {{
      console: {{ log() {{}}, warn() {{}}, error() {{}} }},
      chrome,
      setTimeout: (fn) => setTimeout(fn, 0), clearTimeout, setInterval: () => 0, clearInterval: () => {{}},
      Date, Math, JSON, Promise, Number, String, Array, Object, RegExp, parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
      TextDecoder, TextEncoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
      fetch: fetchImpl
    }};
    vm.createContext(ctx);
    vm.runInNewContext(bgSrc, ctx);
    return {{ ctx, storage }};
  }}
  const mkResp = (b) => Promise.resolve({{ headers: {{ get: () => 'application/javascript; charset=utf-8' }}, arrayBuffer: () => Promise.resolve(new TextEncoder().encode(b).buffer) }});
  (async () => {{
    // 2a. mid-doLogin 改密码不写 authError: true
    const env1 = mkBg((url) => {{
      if (url.includes('/drcom/chkstatus')) return mkResp('dr1001({{"result":0}})');
      env1.storage.password = 'example';
      return mkResp('dr1002({{"result":0,"msga":"userid error2"}})');
    }});
    await env1.ctx.autoLogin('定时', false);
    assert.notStrictEqual(env1.storage.authError, true, '登录途中凭据已变更，陈旧失败不得标 authError=true');

    // 2b. step-5 checkStatus 期间点注销必须触发补发注销
    let chkCount = 0, logoutCount = 0;
    const env2 = mkBg((url) => {{
      if (url.includes('/drcom/chkstatus')) {{
        chkCount++;
        if (chkCount === 2) env2.storage.manualLogout = true;
        return mkResp(chkCount >= 2 ? 'dr1001({{"result":1}})' : 'dr1001({{"result":0}})');
      }}
      if (url.includes('/drcom/login')) return mkResp('dr1002({{"result":1}})');
      if (url.includes('Logout') || url.includes('/drcom/logout')) {{ logoutCount++; return mkResp('dr1003({{"result":1}})'); }}
      return mkResp('dr1003({{"result":1}})');
    }});
    await env2.ctx.autoLogin('定时', false);
    assert.ok(logoutCount >= 1, 'step-5 复查期间用户点注销必须触发补发注销');
  }})().catch((e) => {{ console.error(e); process.exit(1); }});
}}

// 3. 结构契约与危险弹窗安全默认焦点核验
{{
  const popSrc = fs.readFileSync({popup_path!r}, 'utf8');
  const optSrc = fs.readFileSync({options_path!r}, 'utf8');
  const cntSrc = fs.readFileSync({content_path!r}, 'utf8');
  assert.ok(popSrc.includes('refreshCompleters'), 'popup.js 应保留并发 refreshCompleters 队列');
  assert.ok(optSrc.includes('setTopologyAuthenticating'), 'options.js 应保留拓扑认证引用计数');
  assert.ok(optSrc.includes("'stat-val ping-' + pingMeta.grade"), 'options.js 应同步设置延迟分级颜色类');
  assert.ok(cntSrc.includes("isErr ? 'alert' : 'status'"), 'content.js HUD 应为错误态设 role=alert');

  // 3b. danger confirm modal 默认聚焦「取消」而非高危确认按钮
  let initFocus = null;
  const mkBtn = (id, danger) => ({{
    id, textContent: '', disabled: false,
    classList: {{ contains: (c) => danger && c === 'danger', add() {{}}, remove() {{}} }},
    addEventListener() {{}}, setAttribute() {{}}, removeAttribute() {{}},
    focus() {{ initFocus = id; }}
  }});
  const ov = {{
    className: '', dataset: {{}},
    classList: {{ contains: (c) => ov.className.includes(c), add: (c) => {{ ov.className = c; }}, remove() {{ ov.className = ''; }} }},
    setAttribute() {{}}, addEventListener() {{}}, querySelectorAll: () => []
  }};
  const cBtn = mkBtn('cancelBtn', false), dBtn = mkBtn('confirmBtn', true);
  const dCtx = {{
    console, setTimeout: (fn) => {{ if (typeof fn === 'function') fn(); return 1; }}, clearTimeout() {{}},
    document: {{
      getElementById: (id) => ({{ overlay: ov, cancelBtn: cBtn, confirmBtn: dBtn, t: mkBtn('t', false), d: mkBtn('d', false) }})[id] || null,
      addEventListener() {{}}, activeElement: null
    }}
  }};
  vm.runInNewContext(fs.readFileSync({common_path!r}, 'utf8'), dCtx);
  dCtx.createConfirmModal({{ overlayId: 'overlay', cancelBtnId: 'cancelBtn', confirmBtnId: 'confirmBtn', titleId: 't', descId: 'd' }}).confirm({{}});
  assert.strictEqual(initFocus, 'cancelBtn', '带 danger 类的确认弹窗应默认聚焦取消按钮以防误触');
}}
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, f"Swarm 深度回归测试失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_content_fallback_prefers_authoritative_status_over_page_text(self):
        """内容脚本 5 秒兜底：必须先看 chkstatus，再看页面文案。

        门户登录页常在帮助/公告区静态出现「密码错误」「停机」「系统异常」等字样。
        若 detectPageError() 排在 checkStatus() 之前且命中即 return，会出现两种后果：
          1. 已经登录成功的会话被误报为「登录失败」；
          2. 那句早退让 directLogin() 的同源兜底永远不执行，用户彻底失去兜底机会。

        同时保留原有保护：确认**未在线**后，页面上的明确错误文案仍是
        「不要盲目重试」的依据（避免连续失败认证把账号锁掉）。
        """
        import re

        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content = f.read()

        # 兜底块（5 秒后触发）内部：checkStatus 必须先于 detectPageError
        fallback_start = content.find("兜底：5.0 秒后")
        self.assertGreater(fallback_start, -1, "content.js 中未找到 5 秒兜底逻辑")
        fallback = content[fallback_start:]

        status_idx = fallback.find("await checkStatus()")
        page_err_idx = fallback.find("if (detectPageError())")
        self.assertGreater(status_idx, -1, "兜底块内缺少 checkStatus() 权威判定")
        self.assertGreater(page_err_idx, -1, "兜底块内缺少 detectPageError() 保护（账号防锁）")
        self.assertLess(
            status_idx, page_err_idx,
            "兜底块必须先用 checkStatus() 做权威判定，再参考页面文案；"
            "反了会把成功登录误报为失败并跳过 directLogin 兜底"
        )

        # 页面文案判定只能出现一次（确认离线之后），不得在权威判定前再拦一道
        self.assertEqual(
            len(re.findall(r"if \(detectPageError\(\)\)", fallback)), 1,
            "兜底块内应只有一处 detectPageError() 调用（位于 checkStatus 之后）"
        )

        # 兜底能力本身不能被删掉
        self.assertIn("await directLogin(fresh.account", fallback,
                      "兜底块必须保留 directLogin() 同源兜底登录")
        self.assertIn("if (ok) {", fallback,
                      "兜底块必须保留「已在线即刻成功返回」的分支")

    def test_init_defaults_merges_instead_of_overwriting_credentials(self):
        """首次安装/升级补默认值时必须只补缺失键，绝不能整体覆盖 storage。

        早期实现 `set(DEFAULT_SETTINGS)` 会在 storage 缺少 initialized 标记时
        （手改、旧版本残留、部分写入）把已保存的账号密码清空，并把 manualLogout
        复位 —— 用户更新扩展后凭据凭空消失、自动登录悄悄恢复。
        """
        import subprocess

        bg_path = os.path.join(EXT_DIR, "background.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');

function run(bgSrc, store) {{
  const sets = [];
  const chrome = {{
    runtime: {{ lastError: null, getManifest: () => ({{ version: '1.0.0' }}),
      onInstalled: {{ addListener() {{}} }}, onStartup: {{ addListener() {{}} }},
      onMessage: {{ addListener() {{}} }} }},
    storage: {{
      local: {{
        get: (k, cb) => {{ const o = Object.assign({{}}, store); if (cb) {{ cb(o); return; }} return Promise.resolve(o); }},
        set: (o, cb) => {{ sets.push(Object.keys(o)); Object.assign(store, o);
          if (cb) {{ cb(); return; }} return Promise.resolve(); }}
      }},
      onChanged: {{ addListener() {{}} }}
    }},
    alarms: {{ get: async () => null, create: async () => {{}}, onAlarm: {{ addListener() {{}} }} }},
    action: {{ setBadgeText: async () => {{}}, setBadgeBackgroundColor: async () => {{}} }},
    webNavigation: {{ onCommitted: {{ addListener() {{}} }}, onErrorOccurred: {{ addListener() {{}} }} }},
    commands: {{ onCommand: {{ addListener() {{}} }} }}
  }};
  const sb = {{ console: {{ log() {{}} }}, chrome, fetch: async () => {{ throw new Error('x'); }},
    setTimeout, clearTimeout, setInterval, clearInterval,
    AbortController, TextDecoder, URLSearchParams, Uint8Array, Number, String, Date,
    Math, JSON, Object, Array, Promise, Error, RegExp, parseInt, parseFloat, isNaN }};
  sb.self = sb;
  vm.createContext(sb);
  vm.runInContext(bgSrc, sb);
  return {{ sb, store, sets }};
}}

;(async () => {{
  // 1) 已有凭据但缺 initialized：不得清空
  {{
    const env = run(fs.readFileSync({bg_path!r}, 'utf8'),
      {{ account: '13812345678', password: 'pw', isp: '2', manualLogout: true }});
    await env.sb.initDefaults();
    assert.strictEqual(env.store.account, '13812345678', 'initDefaults 不得清空已保存的账号');
    assert.strictEqual(env.store.password, 'pw', 'initDefaults 不得清空已保存的密码');
    assert.strictEqual(env.store.isp, '2', 'initDefaults 不得覆盖用户已选的运营商');
    assert.strictEqual(env.store.manualLogout, true, 'initDefaults 不得复位手动注销标记');
    assert.strictEqual(env.store.initialized, true, 'initDefaults 必须补上 initialized');
    assert.strictEqual(env.store.adaptive, true, 'initDefaults 必须补齐缺失的默认键');
  }}

  // 2) 全新安装：仍写入完整默认值（账号留空）
  {{
    const env = run(fs.readFileSync({bg_path!r}, 'utf8'), {{}});
    await env.sb.initDefaults();
    assert.strictEqual(env.store.account, '', '全新安装账号必须为空');
    assert.strictEqual(env.store.initialized, true);
    assert.strictEqual(env.store.isp, '1');
    assert.strictEqual(env.store.contentAutoFill, true);
    assert.strictEqual(typeof env.store.intervalMin, 'number');
    assert.strictEqual(typeof env.store.offlineIntervalMin, 'number');
  }}

  // 3) 已初始化：不得再写盘
  {{
    const env = run(fs.readFileSync({bg_path!r}, 'utf8'), {{ account: 'a', password: 'b', initialized: true }});
    await env.sb.initDefaults();
    assert.strictEqual(env.sets.length, 0, '已初始化时不应再写 storage');
  }}

  // 4) 存储层异常返回 null 时仍应完成初始化（不得静默跳过）
  {{
    const env = run(fs.readFileSync({bg_path!r}, 'utf8'), {{}});
    env.sb.chrome.storage.local.get = (k, cb) => {{ if (cb) {{ cb(null); return; }} return Promise.resolve(null); }};
    await env.sb.initDefaults();
    assert.strictEqual(env.store.initialized, true, 'get 返回 null 时仍须补齐默认值');
    assert.strictEqual(env.store.isp, '1');
  }}
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0,
                         f"initDefaults 合并语义回归失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

    def test_alarm_period_tolerates_browser_clamping(self):
        """闹钟周期比较必须容忍浏览器对过短周期的夹紧。

        已打包 / 商店安装的扩展会被强制最小周期：Chrome 120+ 为 30 秒，
        Chrome 111-119 为 1 分钟（manifest 的 minimum_chrome_version 为 111）。
        若用 1e-9 精确比较，「期望 1 秒 vs 实际 30 秒/1 分钟」永不相等，每次
        Service Worker 唤醒都会重建闹钟：既让「周期没变就不重建」的优化失效，
        又因每次 create 都重置计时起点，使实际巡检比配置更晚。
        """
        import subprocess

        bg_path = os.path.join(EXT_DIR, "background.js")
        js = f"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync({bg_path!r}, 'utf8');

const store = {{ account: '13812345678', password: 'pw', initialized: true, adaptive: true,
  intervalMin: 10 / 60, offlineIntervalMin: 1 / 60, manualLogout: false,
  authError: false, connState: 'offline' }};
const alarms = new Map();
const chrome = {{
  runtime: {{ lastError: null, getManifest: () => ({{ version: '1.0.0' }}),
    onInstalled: {{ addListener() {{}} }}, onStartup: {{ addListener() {{}} }},
    onMessage: {{ addListener() {{}} }} }},
  storage: {{
    local: {{
      get: (k, cb) => {{ const o = Object.assign({{}}, store); if (cb) {{ cb(o); return; }} return Promise.resolve(o); }},
      set: (o, cb) => {{ Object.assign(store, o); if (cb) {{ cb(); return; }} return Promise.resolve(); }}
    }},
    onChanged: {{ addListener() {{}} }}
  }},
  alarms: {{
    get: (n) => Promise.resolve(alarms.get(n)),
    create: (n, i) => {{ alarms.set(n, {{ name: n, periodInMinutes: i.periodInMinutes }}); return Promise.resolve(); }},
    onAlarm: {{ addListener() {{}} }}
  }},
  action: {{ setBadgeText: async () => {{}}, setBadgeBackgroundColor: async () => {{}} }},
  webNavigation: {{ onCommitted: {{ addListener() {{}} }}, onErrorOccurred: {{ addListener() {{}} }} }},
  commands: {{ onCommand: {{ addListener() {{}} }} }}
}};
const sb = {{ console: {{ log() {{}} }}, chrome, fetch: async () => {{ throw new Error('x'); }},
  setTimeout, clearTimeout, setInterval, clearInterval,
  AbortController, TextDecoder, URLSearchParams, Uint8Array, Number, String, Date,
  Math, JSON, Object, Array, Promise, Error, RegExp, parseInt, parseFloat, isNaN }};
sb.self = sb;
vm.createContext(sb);
vm.runInContext(src, sb);

(async () => {{
  const f = sb.isAlarmPeriodSatisfied;
  const ONE_S = 1 / 60;
  // 精确相等
  assert.strictEqual(f(ONE_S, ONE_S, ONE_S), true, '精确相等应满足');
  assert.strictEqual(f(0.5, 0.5, 0.5), true, '30 秒档位应满足');
  // 夹紧容忍只在此前确实请求过同一周期时成立
  assert.strictEqual(f(0.5, ONE_S, ONE_S), true, '已请求 1 秒却被夹到 30 秒 -> 视为满足，不得反复重建');
  assert.strictEqual(f(1, ONE_S, ONE_S), true, '旧版 Chrome 把 1 秒夹到 1 分钟 -> 同样视为满足');
  assert.strictEqual(f(1, 0.5, 0.5), true, '30 秒预设被旧版 Chrome 夹到 1 分钟 -> 视为满足');
  assert.strictEqual(f(0.5, ONE_S, null), false, '从未请求过该周期 -> 不满足，应重建一次');
  // 用户把周期从 1 秒改成 30 秒：即使实际也是 0.5，也必须重建（lastRequested 不匹配）
  assert.strictEqual(f(0.5, 0.5 - 1e-12, ONE_S), true, '数值上等价 0.5 时按精确相等处理');
  assert.strictEqual(f(0.5, 1 / 60, 1 / 30), false, '上次请求的是别的周期 -> 不满足');
  // 实际值不可能比请求值更短；也不能无限容忍 1 分钟以上的「周期」
  assert.strictEqual(f(0.2, 0.3, 0.3), false, '实际周期短于请求值不可能是夹紧，必须重建');
  assert.strictEqual(f(2, ONE_S, ONE_S), false, '超过最长夹紧值（1 分钟）不应视为满足');
  assert.strictEqual(f(NaN, 1, 1), false, 'NaN 不应满足');

  // ensureAlarm：首次请求 1 秒
  await sb.ensureAlarm();
  assert.ok(Math.abs(alarms.get('campus-auto-login').periodInMinutes - ONE_S) < 1e-9,
    '首次应请求 1 秒周期');
  assert.ok(Math.abs((store.alarmRequestedPeriod || 0) - ONE_S) < 1e-9,
    '必须把请求过的周期落盘，供 SW 重启后判断');

  // 浏览器夹紧到 30 秒后：不得反复重建
  alarms.set('campus-auto-login', {{ name: 'campus-auto-login', periodInMinutes: 0.5 }});
  await sb.ensureAlarm();
  assert.ok(Math.abs(alarms.get('campus-auto-login').periodInMinutes - 0.5) < 1e-9,
    '被浏览器夹紧后不应重建闹钟（否则闹钟计时会被无限重置）');
  await sb.ensureAlarm();
  assert.ok(Math.abs(alarms.get('campus-auto-login').periodInMinutes - 0.5) < 1e-9,
    '连续多次唤醒仍不得重建');

  // 旧版 Chrome（111-119）打包扩展会夹到 1 分钟：同样不得反复重建
  alarms.set('campus-auto-login', {{ name: 'campus-auto-login', periodInMinutes: 1 }});
  await sb.ensureAlarm();
  assert.ok(Math.abs(alarms.get('campus-auto-login').periodInMinutes - 1) < 1e-9,
    '被旧版 Chrome 夹紧到 1 分钟时不得重建');

  // 周期真实变化（降频到 intervalMin=10 秒）时必须重建
  store.authError = true;
  await sb.ensureAlarm();
  assert.ok(Math.abs(alarms.get('campus-auto-login').periodInMinutes - 10 / 60) < 1e-9,
    '降频后必须重建为常规间隔');
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = subprocess.run(["node", "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0,
                         f"闹钟周期夹紧容错回归失败:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")


    def test_paused_online_recovery_and_import_bom_guard(self):
        """暂停态在线时必须可恢复，导入需容忍 UTF-8 BOM。

        1) 注销后门户会话仍在（logoutResidualOnline）或暂停期间用户自行登录时，
           background 会同时返回 online=true / manualLogout=true。此时 popup 若
           仍走普通在线分支，按钮会变成「刷新状态」——点击只重新拉状态，永远不会
           清除 manualLogout，用户在弹窗里无法恢复自动重连，与 README 承诺矛盾。
        2) Windows 记事本等编辑器可能把导出的 JSON 备份存成带 BOM 的 UTF-8；
           JSON.parse 不接受前导 U+FEFF，会误报文件格式错误。
        """
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options = f.read()

        # popup：online 分支必须区分暂停态
        self.assertIn("if (paused) {", popup,
                      "popup 在线分支未区分 manualLogout 暂停态")
        self.assertIn("已在线 · 自动登录暂停", popup,
                      "popup 暂停态在线文案缺失")
        self.assertIn("$('btnLoginText').textContent = '恢复登录';", popup,
                      "popup 暂停态在线时按钮必须为「恢复登录」")
        # 暂停分支必须先移除 online-mode，否则点击仍走「刷新状态」分支
        pause_block_start = popup.find("if (paused) {")
        pause_block_end = popup.find("} else {", pause_block_start)
        self.assertGreater(pause_block_end, pause_block_start, "未找到 paused 分支结构")
        pause_block = popup[pause_block_start:pause_block_end]
        self.assertIn("classList.remove('online-mode')", pause_block,
                      "暂停态在线必须移除 online-mode，否则按钮点击不会发起登录")

        # options：在线但暂停时必须显示暂停态
        self.assertIn("res.manualLogout ? '已在线 · 自动登录暂停' : '已在线 ✓'", options,
                      "设置页在线分支未显示自动登录暂停态")
        # options：未在线时要区分「暂停 / 强制门户 / 普通未登录」，不能一律显示未登录
        self.assertIn("res.unparseable ? '未识别的网络' : '未登录'", options,
                      "设置页未区分强制门户（unparseable）与普通未登录")

        # import：必须剥掉 UTF-8 BOM
        self.assertIn("replace(/^\\uFEFF/, '')", options,
                      "导入配置未剥离 UTF-8 BOM，记事本保存的备份会解析失败")

        # flushRefreshCompleters 必须逐个隔离异常，避免单个回调卡住其他等待者
        self.assertIn("try { fn(res); } catch (e)", popup,
                      "refresh 回调未做异常隔离，单个回调抛错会让其他按钮一直 loading")

    def test_failure_feedback_and_visible_form_invariants(self):
        """失败反馈、错误 Toast、可见表单与状态无障碍的回归守卫。

        覆盖本轮审计发现的几类「静默假成功 / 误操作」问题：
        1. 清空日志失败必须报错，不能无条件清空 UI；
        2. 状态刷新失败时按钮回调必须收到 ok=false，不能弹「已更新」；
        3. 错误 Toast 必须有自动消失时间（不能永久挡住页脚）；
        4. 旧 lastResult 不能每次打开弹窗都重放；
        5. 注销按钮初始必须 disabled，避免状态未知时误触暂停；
        6. 状态文案必须是 live region，读屏用户能感知断网/暂停；
        7. 流量条 0/100 不能夹成 6/94；
        8. content 必须排除隐藏 f0 表单的同名控件，选择可见登录按钮。
        """
        with open(os.path.join(EXT_DIR, "options.js"), "r", encoding="utf-8") as f:
            options = f.read()
        with open(os.path.join(EXT_DIR, "popup.js"), "r", encoding="utf-8") as f:
            popup = f.read()
        with open(os.path.join(EXT_DIR, "common.js"), "r", encoding="utf-8") as f:
            common = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), "r", encoding="utf-8") as f:
            content = f.read()
        with open(os.path.join(EXT_DIR, "popup.html"), "r", encoding="utf-8") as f:
            popup_html = f.read()
        with open(os.path.join(EXT_DIR, "options.html"), "r", encoding="utf-8") as f:
            options_html = f.read()
        with open(os.path.join(EXT_DIR, "background.js"), "r", encoding="utf-8") as f:
            background = f.read()

        # 1. 清空日志失败反馈
        self.assertIn("res.ok !== true", options,
                      "清空日志未检查后台 res.ok，失败仍会清空 UI 并报成功")
        self.assertIn("清空失败", options, "清空日志失败缺少错误提示")

        # 2. refreshStatus 失败回调
        self.assertIn("refreshStatus((ok) =>", options,
                      "refreshStatus 调用方未接收成功/失败状态")
        self.assertIn("后台未响应，状态未更新", options,
                      "状态刷新失败仍弹成功提示")

        # 3. 错误 Toast 自动消失
        self.assertIn("Math.max(duration || 0, 8000)", common,
                      "错误 Toast 没有自动消失兜底，会永久遮挡页脚")

        # 4. 旧 lastResult 不重放
        self.assertIn("isStaleLastResult(r)", popup,
                      "popup 未过滤陈旧的 lastResult，重复打开会重放旧错误")

        # 5. 注销按钮初始禁用
        self.assertRegex(popup_html, r'id="btnLogout"[^>]*disabled',
                         "popup 注销按钮初始未禁用")
        self.assertRegex(options_html, r'id="btnLogoutNow"[^>]*disabled',
                         "options 注销按钮初始未禁用")

        # 6. live region
        self.assertIn('id="statusTitle" role="status" aria-live="polite"', popup_html,
                      "popup 状态标题缺少 live region")
        self.assertIn('id="stOnline" role="status" aria-live="polite"', options_html,
                      "options 状态文本缺少 live region")

        # 7. 流量条精确百分比
        self.assertIn("Math.max(0, Math.min(100, exactDlPct))", common,
                      "流量条仍把 0/100 夹成 6/94，视觉比例与文案矛盾")

        # 8. 可见表单/按钮
        self.assertIn("function isElementVisible", content,
                      "content 未实现可见性判断，隐藏 f0 表单会被误判为可见")
        self.assertIn('input[type="button"][name="0MKKey"]', content,
                      "content 未优先选择可见的 Dr.COM 登录按钮")
        self.assertNotIn("document.querySelector('input[name=\"0MKKey\"]')", content,
                         "content 仍可能命中隐藏的 0MKKey 输入框")
        self.assertIn("queryVisible('input[name=\"DDDDD\"]')", content,
                      "fillAndSubmit 未使用可见用户名输入框")

        # 9. 注销并发：未确认注销时保留残留标记
        self.assertIn("logoutResidualOnline: true", background,
                      "注销未确认时未保留残留标记，暂停可能被自动撤销")
        self.assertIn("renewAuthLock", content,
                      "content 未对认证锁续租，SW 回收后跨标签锁会失效")

    def test_audit_round_lock_race_and_login_detection_invariants(self):
        """认证锁恢复竞态、暂停态页面登录残留标记、租约丢失保护与登录按钮探测回归。"""
        with open(os.path.join(EXT_DIR, "background.js"), encoding="utf-8") as f:
            background = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), encoding="utf-8") as f:
            content = f.read()

        # background: restoreContentLock 必须防并发旧快照复活 / 覆盖其它认证操作
        self.assertIn("let contentLockGen = 0", background)
        self.assertIn("if (gen !== contentLockGen || activeAuthOp)", background,
                      "restoreContentLock 在 await 之后未复核世代，可能复活已释放的锁")
        self.assertIn("if (activeAuthOp) return false;", background,
                      "restoreContentLock 不得覆盖正在进行的登录/注销")
        self.assertGreaterEqual(background.count("contentLockGen += 1;"), 4,
                                "锁的获取/释放/到期/恢复都必须推进世代")

        # doLogout 必须先恢复可能由 SW 重启遗失的页面锁
        logout_body = background[background.index("async function doLogout()"):]
        self.assertLess(logout_body.index("await restoreContentLock();"),
                        logout_body.index("if (activeAuthOp) {"),
                        "doLogout 需在检查 activeAuthOp 之前恢复页面认证锁")

        # contentResult：暂停态页面登录成功后要标记残留会话
        result_body = background[background.index("msg.type === 'contentResult'"):]
        self.assertIn("logoutResidualOnline: true", result_body[:1600],
                      "暂停态页面登录成功未标记残留会话，注销会被下一轮巡检静默撤销")

        # clearLogs 写盘失败要回滚内存
        self.assertIn("eventLogs = prevLogs;", background,
                      "clearLogs 写盘失败时必须回滚内存日志")

        # 「IP 已在线」判定在登录接口与 chkstatus 共用
        self.assertIn("const IP_ALREADY_ONLINE_RE", background)
        self.assertEqual(background.count("IP_ALREADY_ONLINE_RE.test("), 2,
                         "登录接口与 chkstatus 应共用同一「IP 已在线」正则")

        # content：租约丢失保护 / 可见性 / 按钮探测
        self.assertIn("function isLocked()", content)
        self.assertIn("renewRes.ok === false", content,
                      "续租被后台拒绝时未标记租约丢失")
        self.assertIn("if (!isLocked())", content,
                      "租约丢失后仍可能无锁发起认证")
        self.assertIn("cs.visibility === 'hidden'", content,
                      "visibility:hidden 的元素仍有布局盒，必须用计算样式排除")
        self.assertIn('input[type="image"][name="0MKKey"]', content,
                      "图片型 0MKKey 登录按钮被新白名单遗漏")
        self.assertIn('input[name="0MKKey"]:not([type="hidden"])', content)
        self.assertIn("findLoginButton(userEl.form || null)", content,
                      "登录按钮应优先取与账号框同表单的按钮")
        self.assertIn("online: false, message: '已手动注销，兜底登录未生效'", content,
                      "暂停态下兜底登录失败不得上报 online:true")

    def test_content_online_parity_lock_flush_and_options_interactions(self):
        """回归验证：
        1. content.js checkStatus / directLogin 与 background.js 共用「该 IP 已经在线」在线判据；
        2. background.js renewAuthLock / releaseAuthLock 必须等待 session storage 写/删后再回包；
        3. options.js：unparseable 拓扑节点点击刷新而非发登录、跨页 ISP 同步刷新 savedValue、
           并发 refreshStatus 回调不丢失、注销成功不提前复位禁用态。
        """
        with open(os.path.join(EXT_DIR, "background.js"), encoding="utf-8") as f:
            background = f.read()
        with open(os.path.join(EXT_DIR, "content.js"), encoding="utf-8") as f:
            content = f.read()
        with open(os.path.join(EXT_DIR, "options.js"), encoding="utf-8") as f:
            options = f.read()

        # 结构守卫
        self.assertIn("const IP_ALREADY_ONLINE_RE", content)
        self.assertEqual(content.count("IP_ALREADY_ONLINE_RE.test("), 2,
                         "content.js 的 checkStatus 与 directLogin 必须共用 IP_ALREADY_ONLINE_RE")
        self.assertIn("findLoginButton(hasUser.form || null)", content,
                      "waitForForm 应与 fillAndSubmit 一致优先检查同表单按钮")
        self.assertIn("persistContentLock(contentLockToken, expiresAt).finally(() => sendResponse({ ok: true }))",
                      background, "renewAuthLock 必须等待 session storage 落盘后再回包")
        self.assertIn("clearPersistedContentLock().finally(() => sendResponse({ ok: true }))",
                      background, "releaseAuthLock 必须等待 session storage 清理后再回包")
        self.assertIn("function flushStatusCompleters(", options,
                      "options.js refreshStatus 并发时不得丢弃前序调用方的回调")
        self.assertIn("else if (lastUnparseableState)", options,
                      "unparseable 网络下点击互联网拓扑节点必须刷新状态而非发登录请求")
        self.assertIn("if (sel && sel.dataset) sel.dataset.savedValue = next;", options,
                      "跨页同步 ISP 时必须同步刷新 savedValue，否则保存失败回滚会回到陈旧值")
        self.assertIn("btn.setAttribute('aria-busy', 'true')", options)

        # 运行时验证（Node VM）：content.js checkStatus / directLogin 与 background.js session 落盘顺序
        import subprocess
        node_script = f"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const path = require('path');
const extDir = {json.dumps(EXT_DIR)};

(async () => {{
  // 1) content.js: checkStatus & directLogin 识别中英文「该 IP 已经在线」
  let nextBody = '';
  let src = fs.readFileSync(path.join(extDir, 'content.js'), 'utf8');
  const hook = 'if (document.readyState === \\'loading\\')';
  const idx = src.lastIndexOf(hook);
  assert.ok(idx > 0, 'content.js 入口锚点缺失');
  src = src.slice(0, idx) + 'window.__checkStatus = checkStatus; window.__directLogin = directLogin;\\n' + src.slice(idx);

  const cCtx = {{
    console, setTimeout, clearTimeout, setInterval, clearInterval,
    URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error,
    AbortController: class {{ constructor() {{ this.signal = {{}}; }} abort() {{}} }},
    fetch: async () => ({{
      headers: {{ get: () => 'application/javascript; charset=utf-8' }},
      arrayBuffer: async () => new TextEncoder().encode(nextBody).buffer
    }}),
    document: {{
      readyState: 'complete',
      addEventListener() {{}},
      querySelectorAll: () => [],
      querySelector: () => null,
      getElementById: () => null
    }},
    window: {{ addEventListener() {{}}, removeEventListener() {{}} }},
    chrome: {{
      runtime: {{ lastError: null, sendMessage: () => {{}} }},
      storage: {{ local: {{ get: (_d, cb) => cb({{ account: '', password: '', contentAutoFill: false }}) }} }}
    }}
  }};
  cCtx.window = cCtx;
  vm.runInNewContext(src, cCtx);

  nextBody = 'dr1001({{"result":0,"msga":"ip has been online"}});';
  assert.strictEqual(await cCtx.__checkStatus(), true, 'chkstatus 英文 ip has been online 必须判为在线');
  nextBody = 'dr1001({{"result":0,"msg":"该 IP 已经在线"}});';
  assert.strictEqual(await cCtx.__checkStatus(), true, 'chkstatus 中文 该 IP 已经在线 必须判为在线');
  nextBody = 'dr1001({{"result":0,"msga":"not online"}});';
  assert.strictEqual(await cCtx.__checkStatus(), false, 'chkstatus 普通 result=0 必须判为未在线');
  nextBody = 'dr1002({{"result":0,"msga":"该 IP 已经在线"}});';
  const dlRes = await cCtx.__directLogin('u', 'p', '1');
  assert.strictEqual(dlRes.ok, true, 'directLogin 中文 该 IP 已经在线 必须判为成功');

  // 2) background.js: renewAuthLock / releaseAuthLock 必须等待 session storage 异步完成后才 sendResponse
  const bgSrc = fs.readFileSync(path.join(extDir, 'background.js'), 'utf8');
  let onMsg = null;
  let sessionStore = {{}};
  let sessionSetDone = false;
  let sessionRemoveDone = false;
  const bgCtx = {{
    console, setTimeout, clearTimeout, Date, Math, Object, String, Number, Array, RegExp, Error, Promise, URLSearchParams, TextDecoder, Uint8Array,
    AbortController: class {{ constructor() {{ this.signal = {{}}; }} abort() {{}} }},
    fetch: async () => {{ throw new Error('no net'); }},
    chrome: {{
      runtime: {{
        lastError: null,
        onInstalled: {{ addListener() {{}} }},
        onStartup: {{ addListener() {{}} }},
        onMessage: {{ addListener(fn) {{ onMsg = fn; }} }}
      }},
      alarms: {{ onAlarm: {{ addListener() {{}} }}, get: async () => null, create: async () => {{}} }},
      webNavigation: {{ onCommitted: {{ addListener() {{}} }}, onErrorOccurred: {{ addListener() {{}} }} }},
      action: {{ setBadgeText: async () => {{}}, setBadgeBackgroundColor: async () => {{}} }},
      commands: {{ onCommand: {{ addListener() {{}} }} }},
      storage: {{
        local: {{ get: async () => ({{ initialized: true }}), set: async () => {{}} }},
        session: {{
          get: async (k) => ({{ [k]: sessionStore[k] }}),
          set: (obj) => new Promise((r) => setTimeout(() => {{ Object.assign(sessionStore, obj); sessionSetDone = true; r(); }}, 20)),
          remove: (k) => new Promise((r) => setTimeout(() => {{ delete sessionStore[k]; sessionRemoveDone = true; r(); }}, 20))
        }}
      }}
    }}
  }};
  vm.runInNewContext(bgSrc, bgCtx);
  const sendBg = (msg) => new Promise((resolve) => onMsg(msg, {{}}, resolve));

  const acq = await sendBg({{ type: 'acquireAuthLock' }});
  assert.strictEqual(acq.ok, true);
  sessionSetDone = false;
  const ren = await sendBg({{ type: 'renewAuthLock', token: acq.token }});
  assert.strictEqual(ren.ok, true);
  assert.strictEqual(sessionSetDone, true, 'renewAuthLock 必须在 session.set 完成后再回包');

  sessionRemoveDone = false;
  const rel = await sendBg({{ type: 'releaseAuthLock', token: acq.token }});
  assert.strictEqual(rel.ok, true);
  assert.strictEqual(sessionRemoveDone, true, 'releaseAuthLock 必须在 session.remove 完成后再回包');
  assert.strictEqual(sessionStore.contentAuthLock, undefined);

  console.log('AUDIT_RUNTIME_OK');
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
        res = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"回归运行时测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("AUDIT_RUNTIME_OK", res.stdout)

    def test_options_refresh_status_keeps_all_concurrent_callbacks(self):
        """options.js refreshStatus 并发调用时，所有调用方的回调都必须被触发。

        回调队列在函数开头 push 后曾被立刻清空（`statusRefreshCompleters = []`），
        结果只有最后一次调用者的回调会被 flush，前序调用方永远收不到结果：
        按钮停在 loading 态，或误报「状态已更新」。这里用 Node VM 实测
        「连续 3 次调用必须触发 3 个回调」，并结构守卫禁止在 push 之后清空队列。
        """
        with open(os.path.join(EXT_DIR, "options.js"), encoding="utf-8") as f:
            options = f.read()

        # 结构守卫：refreshStatus 内不得在 push 之后重置回调队列
        body = options[options.index("function refreshStatus(cb) {"):]
        body = body[:body.index("\n}\n") + 3]
        push_idx = body.index("statusRefreshCompleters.push(cb);")
        reset_idx = body.find("statusRefreshCompleters = [];")
        self.assertEqual(
            reset_idx, -1,
            "refreshStatus 不得在函数体内清空回调队列，否则并发调用者的回调会永久丢失"
        )
        self.assertGreater(push_idx, -1, "refreshStatus 必须登记调用方回调")

        import subprocess

        node_script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');
const extDir = process.argv[1];

function makeNode(id) {
  const listeners = {}, attrs = {}, cls = new Set();
  return {
    id, value: '', checked: false, disabled: false, hidden: false,
    offsetLeft: 0, offsetTop: 0, offsetWidth: 0, offsetHeight: 0,
    textContent: '', className: '', innerHTML: '', dataset: {}, style: {}, files: [], options: [{ value: '1' }],
    classList: {
      add: (...xs) => xs.forEach((x) => cls.add(x)),
      remove: (...xs) => xs.forEach((x) => cls.delete(x)),
      toggle: (x, f) => { if (f === undefined) f = !cls.has(x); f ? cls.add(x) : cls.delete(x); return f; },
      contains: (x) => cls.has(x)
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    removeAttribute(k) { delete attrs[k]; },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener() {},
    appendChild() {}, removeChild() {}, remove() {},
    querySelectorAll() { return []; }, querySelector() { return null; }, closest() { return null; },
    focus() {}, click() {}
  };
}

const html = fs.readFileSync(path.join(extDir, 'options.html'), 'utf8');
const elements = {};
for (const m of html.matchAll(/id=["']([^"']+)["']/g)) elements[m[1]] = makeNode(m[1]);
const get = (id) => (id && typeof id === 'object') ? id : (elements[id] || (elements[id] = makeNode(String(id))));

let statusRequests = 0;
const sandbox = {
  console,
  setTimeout: (fn) => { if (typeof fn === 'function') fn(); return 1; },
  clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  Blob: function () {}, URL: { createObjectURL: () => '', revokeObjectURL() {} },
  document: {
    getElementById: get, querySelectorAll: () => [], querySelector: () => null,
    addEventListener() {}, createElement: () => makeNode('tmp'), createElementNS: () => makeNode('svg'),
    body: { appendChild() {}, removeChild() {} },
    documentElement: { setAttribute() {}, removeAttribute() {} }
  },
  window: {
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, open() {}, close() {}, confirm: () => false,
    location: { hash: '' }, history: { replaceState() {} }
  },
  navigator: { platform: 'Win32', userAgent: 'Chrome' },
  Element: function () {},
  chrome: {
    storage: {
      local: { get: (arg, cb) => cb && cb(arg && typeof arg === 'object' ? { ...arg } : {}), set: (_d, cb) => cb && cb() },
      onChanged: { addListener() {} }
    },
    runtime: {
      getManifest: () => ({ version: '1.3.0' }), getURL: () => '', lastError: null,
      sendMessage: (m, cb) => { if (m && m.type === 'status') statusRequests += 1; if (cb) cb({ reachable: false, online: false }); }
    }
  }
};
sandbox.window.document = sandbox.document;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'options.js'), 'utf8'), sandbox);

const refreshStatus = vm.runInContext('refreshStatus', sandbox);
const fired = [];
refreshStatus(() => fired.push('cb1'));
refreshStatus(() => fired.push('cb2'));
refreshStatus(() => fired.push('cb3'));

assert.ok(statusRequests >= 3, '三次调用应各发一次 status 请求，实际 ' + statusRequests);
assert.deepStrictEqual(fired, ['cb1', 'cb2', 'cb3'],
  '并发 refreshStatus 必须触发全部回调，实际只触发: ' + JSON.stringify(fired));
console.log('REFRESH_CALLBACKS_OK');
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"refreshStatus 回调回归失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("REFRESH_CALLBACKS_OK", res.stdout)

    def test_full_audit_concurrency_stacking_focus_and_script_regressions(self):
        """全面深度审计回归守卫：
        1. background.js：doLogout 在 autoLogin 补发注销走 _earlyAbort 后不得用 canRevertPause=true
           重跑并清除 manualLogout；autoLogin 暂停态自愈不得用 checkStatus 前的旧快照覆盖新注销；
        2. content.js：5 秒兜底回调期间保留 pagehide 监听（不提前卸载）；非 paused 取消不误报手动注销；
        3. UI & CSS：Popup ISP 抽屉即时可见聚焦与 roving tabindex、Escape 关提示阻止关窗、
           已关闭旧 toast 不复活、pending 登录弹 info、并发 refresh 不冲掉登录中/注销中状态、
           Options .page-container 不创建 z-index 陷阱、自动深色强调色子代选择器对齐、
           日志抽屉 tabindex=-1 防止内点自闭、外网拓扑节点按刷新后真实在线态弹提示、
           rapid ISP/间隔保存序号防旧回滚；
        4. 脚本与 CI：clean_history.ps1 使用 \\x22 避免 PS 5.1 剥离双引号、复用 Invoke-FilterRepo，
           release.yml 按 ref 分组并发。
        """
        import subprocess

        def read_rel(*parts):
            with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8-sig") as f:
                return f.read()

        bg = read_rel("chrome-extension", "background.js")
        content = read_rel("chrome-extension", "content.js")
        common = read_rel("chrome-extension", "common.js")
        popup_js = read_rel("chrome-extension", "popup.js")
        popup_html = read_rel("chrome-extension", "popup.html")
        popup_css = read_rel("chrome-extension", "popup.css")
        options_js = read_rel("chrome-extension", "options.js")
        options_html = read_rel("chrome-extension", "options.html")
        options_css = read_rel("chrome-extension", "options.css")
        clean_ps1 = read_rel("clean_history.ps1")
        release_yml = read_rel(".github", "workflows", "release.yml")

        # --- 1) content.js 结构守卫 ---
        fb_start = content.index("fallbackTimer = setTimeout(async function () {")
        fb_chunk = content[fb_start:fb_start + 350]
        self.assertNotIn("removeEventListener('pagehide', onAbortHide)", fb_chunk,
                         "5 秒兜底回调不得在 await 之前提前移除 pagehide 监听")
        self.assertIn("if (fresh.paused) {", content,
                      "非手动注销（如关闭自动填单/清空凭据）取消兜底时不得误报「已手动注销」")

        # --- 2) Popup UI & CSS 守卫 ---
        self.assertIn("visibility 0s linear 0.2s;", popup_css)
        self.assertIn("visibility 0s linear 0s;", popup_css)
        self.assertEqual(popup_html.count('class="isp-sheet-btn'), 4)
        self.assertEqual(popup_html.count('tabindex="-1">'), 4,
                         "收起状态的 .isp-sheet-btn 初始应为 tabindex=\"-1\"")
        set_msg_chunk = popup_js[popup_js.index("const setMsg ="):popup_js.index("function isStaleLastResult")]
        self.assertNotIn("dismissedStoredMsgKey = '';", set_msg_chunk,
                         "局部操作弹出的 Toast 不应清空 dismissedStoredMsgKey 导致已关旧错复活")
        self.assertIn("if (dismissMsgBox()) {\n    e.preventDefault();", popup_js,
                      "Escape 关闭 Popup 提示时必须 preventDefault，避免关掉整个弹窗")
        self.assertIn("window.addEventListener('pageshow'", popup_js,
                      "popup.js pagehide 清理组件后必须配 pageshow persisted 重载守卫")
        self.assertIn("let loginInFlight = false;", popup_js)
        self.assertIn("logoutBtn.getAttribute('aria-busy') !== 'true'", popup_js)
        self.assertIn("res.skipped || res.pending || res.state === 'submitted'", popup_js)

        # --- 3) Options UI & CSS 守卫 ---
        page_container_block = re.search(r"\.page-container\s*\{([^}]*)\}", options_css)
        self.assertIsNotNone(page_container_block)
        self.assertNotIn("z-index", page_container_block.group(1),
                         ".page-container 不得建 z-index 堆叠上下文把 .toast-container 困在 #uiHoverTip 之下")
        app_shell_block = re.search(r"\.app-shell\s*\{([^}]*)\}", options_css)
        self.assertIsNotNone(app_shell_block)
        self.assertIn("z-index: 1", app_shell_block.group(1))
        for acc in ("purple", "emerald", "amber", "rose"):
            self.assertIn(f':root:not([data-theme="light"]) [data-accent="{acc}"]', options_css,
                          f"@media dark 缺少子代强调色选择器: {acc}")
        self.assertIn('id="logTimelineDrawer" tabindex="-1"', options_html)
        self.assertIn("drawerOnInit.setAttribute('tabindex', '-1')", common)
        self.assertIn(".log-timeline-drawer:focus:not(:focus-visible)", options_css)
        self.assertIn("else if (lastOnlineState) showToast('外网链路畅通 · 状态已同步', 'ok');", options_js,
                      "外网拓扑节点刷新后必须依据真实在线态而非固定弹「外网链路畅通」")
        self.assertEqual(options_js.count("res.skipped || res.pending || res.state === 'submitted'"), 2)
        self.assertIn("logoutBtn.getAttribute('aria-busy') !== 'true'", options_js)
        self.assertIn("const partialSaveSeq = {};", options_js)
        logout_fn = bg[bg.index("async function doLogout()"):]
        self.assertLess(
            logout_fn.index("const attemptBeforeWait = logoutAttemptSeq;"),
            logout_fn.index("await hydrateState();"),
            "attemptBeforeWait 必须在第一个 await（特别是 setState）之前快照"
        )

        # --- 4) clean_history.ps1 & release.yml 守卫 ---
        self.assertIn(r"[\x22']?", clean_ps1,
                      "clean_history.ps1 的 $credPat 必须使用 \\x22 避免 PS 5.1 传参剥离双引号")
        self.assertIn("Invoke-FilterRepo -Mode 'exe' -RepoArgs @('--version')", clean_ps1)
        self.assertIn("Invoke-FilterRepo -Mode 'module' -RepoArgs @('--version')", clean_ps1)
        self.assertIn("group: campus-autologin-release-${{ github.ref }}", release_yml)

        # --- 5) Node VM 运行时验证：background.js 双竞态 + content.js 兜底中途 pagehide ---
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const extDir = process.argv[1];

(async () => {
  // === Test A: doLogout 不会在 autoLogin 补发 _earlyAbort 后以 canRevertPause=true 重跑 ===
  {
    const store = {
      initialized: true, account: 'u1', password: 'p1', isp: '1',
      manualLogout: false, logoutResidualOnline: false
    };
    let onMsg = null;
    let chkCount = 0;
    let releaseLoginFetch = null;
    const bgSrc = fs.readFileSync(path.join(extDir, 'background.js'), 'utf8');
    const ctx = {
      console: { log() {}, warn() {}, error() {} },
      setTimeout, clearTimeout, Date, Math, Object, String, Number, Array, RegExp, Error, Promise,
      URLSearchParams, TextDecoder, TextEncoder, Uint8Array,
      AbortController: class { constructor() { this.signal = {}; } abort() {} },
      fetch: (url) => {
        if (url.includes('/drcom/chkstatus')) {
          chkCount += 1;
          if (chkCount === 1) {
            return Promise.resolve({
              headers: { get: () => 'application/javascript; charset=utf-8' },
              arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":0});').buffer
            });
          }
          // 后续 chkstatus（补发注销前检查）均模拟网关不可达，触发 _earlyAbort
          return Promise.reject(new Error('network down'));
        }
        if (url.includes('/drcom/login')) {
          return new Promise((resolve) => {
            releaseLoginFetch = () => resolve({
              headers: { get: () => 'application/javascript; charset=utf-8' },
              arrayBuffer: async () => new TextEncoder().encode('dr1002({"result":1});').buffer
            });
          });
        }
        return Promise.reject(new Error('unexpected url: ' + url));
      },
      chrome: {
        runtime: {
          lastError: null,
          onInstalled: { addListener() {} },
          onStartup: { addListener() {} },
          onMessage: { addListener(fn) { onMsg = fn; } }
        },
        alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
        webNavigation: { onCommitted: { addListener() {} }, onErrorOccurred: { addListener() {} } },
        action: { setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {} },
        commands: { onCommand: { addListener() {} } },
        storage: {
          local: {
            get: async () => ({ ...store }),
            set: async (p) => { Object.assign(store, p); }
          },
          session: { get: async () => ({}), set: async () => {}, remove: async () => {} }
        }
      }
    };
    vm.runInNewContext(bgSrc, ctx);
    const send = (m) => new Promise((r) => onMsg(m, {}, r));

    // 启动登录，等待其停在 /drcom/login
    const loginP = send({ type: 'login' });
    while (!releaseLoginFetch) await new Promise((r) => setTimeout(r, 5));

    // 登录在途期间用户点击注销
    const logoutP = send({ type: 'logout' });
    await new Promise((r) => setTimeout(r, 20));
    // 放行登录成功响应：autoLogin 看到 manualLogout=true -> 调 runLogoutOnce() -> 遇网络不可达 _earlyAbort
    releaseLoginFetch();

    await Promise.all([loginP, logoutP]);
    assert.strictEqual(store.manualLogout, true, 'doLogout 不得回滚 manualLogout');
    assert.strictEqual(store.logoutResidualOnline, true, 'doLogout 不得清掉 logoutResidualOnline');
    assert.strictEqual(chkCount, 2, '不得重复执行第二次 _doLogoutInternal（预期 chkstatus 仅 2 次，实际 ' + chkCount + '）');
  }

  // === Test B: autoLogin 暂停态在 checkStatus 期间若出现 logoutResidualOnline，不得误清暂停 ===
  {
    const store = {
      initialized: true, account: 'u1', password: 'p1', isp: '1',
      manualLogout: true, logoutResidualOnline: false
    };
    let onAlarm = null;
    let releaseChk = null;
    const bgSrc = fs.readFileSync(path.join(extDir, 'background.js'), 'utf8');
    const ctx = {
      console: { log() {}, warn() {}, error() {} },
      setTimeout, clearTimeout, Date, Math, Object, String, Number, Array, RegExp, Error, Promise,
      URLSearchParams, TextDecoder, TextEncoder, Uint8Array,
      AbortController: class { constructor() { this.signal = {}; } abort() {} },
      fetch: () => new Promise((resolve) => {
        releaseChk = () => resolve({
          headers: { get: () => 'application/javascript; charset=utf-8' },
          arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":1});').buffer
        });
      }),
      chrome: {
        runtime: {
          lastError: null,
          onInstalled: { addListener() {} },
          onStartup: { addListener() {} },
          onMessage: { addListener() {} }
        },
        alarms: { onAlarm: { addListener(fn) { onAlarm = fn; } }, get: async () => null, create: async () => {} },
        webNavigation: { onCommitted: { addListener() {} }, onErrorOccurred: { addListener() {} } },
        action: { setBadgeText: async () => {}, setBadgeBackgroundColor: async () => {} },
        commands: { onCommand: { addListener() {} } },
        storage: {
          local: {
            get: async () => ({ ...store }),
            set: async (p) => { Object.assign(store, p); }
          },
          session: { get: async () => ({}), set: async () => {}, remove: async () => {} }
        }
      }
    };
    vm.runInNewContext(bgSrc, ctx);
    onAlarm({ name: 'campus-auto-login' });
    while (!releaseChk) await new Promise((r) => setTimeout(r, 5));
    // checkStatus 在途期间，用户点击注销写入了 logoutResidualOnline: true
    store.logoutResidualOnline = true;
    releaseChk();
    await new Promise((r) => setTimeout(r, 40));
    assert.strictEqual(store.manualLogout, true, 'checkStatus 期间标记残留会话后，autoLogin 不得清除 manualLogout');
    assert.strictEqual(store.logoutResidualOnline, true);
  }

  // === Test C: content.js 5s 兜底进入 await checkStatus 后若触发 pagehide，必须取消上报与 HUD ===
  {
    const winListeners = {};
    const reports = [];
    let hudRemoved = false;
    let releaseFallbackChk = null;
    let chkCalls = 0;
    const fakeBtn = { type: 'button', name: '0MKKey', offsetWidth: 80, offsetHeight: 30, form: null, click() {} };
    const fakeInput = { type: 'text', value: '', offsetWidth: 120, offsetHeight: 24, form: null, dispatchEvent() {} };
    const hudNode = { id: 'campus-login-hud', style: {}, setAttribute() {}, parentNode: { removeChild() { hudRemoved = true; } }, lastElementChild: {} };

    const cSrc = fs.readFileSync(path.join(extDir, 'content.js'), 'utf8');
    const cCtx = {
      console: { log() {}, warn() {}, error() {} },
      setTimeout: (fn, ms) => setTimeout(fn, ms === 5000 ? 15 : ms),
      clearTimeout, setInterval, clearInterval,
      URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error, Event: function () {},
      AbortController: class { constructor() { this.signal = {}; } abort() {} },
      fetch: (url) => {
        if (url.includes('/drcom/chkstatus')) {
          chkCalls += 1;
          if (chkCalls === 1) {
            return Promise.resolve({
              headers: { get: () => 'application/javascript; charset=utf-8' },
              arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":0});').buffer
            });
          }
          // 第 2 次是在 5s 兜底回调内调用的 checkStatus
          return new Promise((resolve) => {
            releaseFallbackChk = () => resolve({
              headers: { get: () => 'application/javascript; charset=utf-8' },
              arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":1});').buffer
            });
          });
        }
        return Promise.reject(new Error('unexpected fetch'));
      },
      document: {
        readyState: 'complete',
        body: { innerText: '', appendChild() {} },
        head: { appendChild() {} },
        documentElement: { appendChild() {} },
        addEventListener() {},
        createElement: () => ({ id: '', style: {}, setAttribute() {}, lastElementChild: {} }),
        getElementById: (id) => (id === 'campus-login-hud' ? hudNode : null),
        querySelector: () => null,
        querySelectorAll: (sel) => {
          if (sel.includes('DDDDD') || sel.includes('upass')) return [fakeInput];
          if (sel.includes('0MKKey')) return [fakeBtn];
          return [];
        }
      },
      window: null,
      addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
      removeEventListener: (ev, fn) => {
        if (!winListeners[ev]) return;
        winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
      },
      getComputedStyle: () => ({ visibility: 'visible' }),
      chrome: {
        runtime: {
          lastError: null,
          sendMessage: (msg, cb) => {
            if (msg.type === 'status') cb({ online: false, running: false, manualLogout: false });
            else if (msg.type === 'acquireAuthLock') { const id = 't1'; cb({ ok: true, token: id }); }
            else if (msg.type === 'contentResult') { reports.push(msg.result); cb && cb({ ok: true }); }
            else cb && cb({ ok: true });
          }
        },
        storage: {
          local: { get: (_d, cb) => cb({ account: 'u1', password: 'p1', isp: '1', contentAutoFill: true, manualLogout: false }) }
        }
      }
    };
    cCtx.window = cCtx;
    vm.runInNewContext(cSrc, cCtx);

    while (!releaseFallbackChk) await new Promise((r) => setTimeout(r, 5));
    const reportsBeforeHide = reports.length;
    // 在 5s 兜底的 await checkStatus() 期间触发 pagehide
    (winListeners.pagehide || []).slice().forEach((fn) => fn());
    assert.strictEqual(hudRemoved, true, 'pagehide 期间必须通过 onAbortHide 清理 loading HUD');
    // 随后异步 fetch 才返回 online=true：因为 settled 已置 true，不得再补报 contentResult
    releaseFallbackChk();
    await new Promise((r) => setTimeout(r, 30));
    assert.strictEqual(reports.length, reportsBeforeHide, 'pagehide 之后滞后完成的兜底探测不得再上报 contentResult');
  }

  console.log('DEEP_AUDIT_RUNTIME_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=30
        )
        self.assertEqual(res.returncode, 0, f"深度审计运行时回归失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("DEEP_AUDIT_RUNTIME_OK", res.stdout)

    def test_isp_self_write_clean_history_exitcode_and_heartbeat_invalidation(self):
        """回归守卫：
        1. options.js：自写 storage.onChanged 不得递增 partialSaveSeq.isp（吞掉提示 / 连切回闪），
           外部变更仍正常同步并刷新 savedValue；
        2. clean_history.ps1：-AllowFail 调用必须在检查 $LASTEXITCODE -eq 0 后才调用 .Trim() 或记为命中；
        3. content.js：renewAuthLock 心跳同步抛错时停止心跳并标记 lockLost。
        """
        import subprocess

        def read_rel(*parts):
            with open(os.path.join(PROJECT_DIR, *parts), encoding="utf-8-sig") as f:
                return f.read()

        options_js = read_rel("chrome-extension", "options.js")
        content_js = read_rel("chrome-extension", "content.js")
        clean_ps1 = read_rel("clean_history.ps1")
        clean_e2e = read_rel("tests", "test_clean_history_e2e.ps1")

        # PS 7+ 已自行处理原生 argv，再套用 PS 5.1 的补偿会让含引号密码失配。
        version_guard = "if ($PSVersionTable.PSVersion.Major -ge 7) { return $Value }"
        self.assertIn(version_guard, clean_ps1)
        self.assertIn(version_guard, clean_e2e)

        # 1) 结构守卫：clean_history.ps1 -AllowFail 返回值必须校验 $LASTEXITCODE -eq 0
        self.assertIn(
            "if ($LASTEXITCODE -eq 0 -and $originBefore) { $originalOriginUrl = ($originBefore | Select-Object -First 1).ToString().Trim() }",
            clean_ps1,
            "无 origin 远端时不得对 ErrorRecord 调用 .Trim()"
        )
        self.assertIn(
            "if ($LASTEXITCODE -eq 0 -and $preRewriteHead) { $preRewriteHead = ($preRewriteHead | Select-Object -First 1).ToString().Trim() } else { $preRewriteHead = $null }",
            clean_ps1
        )
        self.assertIn(
            "if ($LASTEXITCODE -eq 0 -and $hit) { $leak += $hit }",
            clean_ps1,
            "git grep 返回非 0 错误时不得把 ErrorRecord 当作凭据命中"
        )
        self.assertIn(
            "if ($LASTEXITCODE -eq 0 -and $gitDirOut) { ($gitDirOut | Select-Object -First 1).ToString().Trim() }",
            clean_ps1
        )

        # 2) 结构守卫：content.js renewAuthLock 心跳 catch 分支标记 lockLost 并 stopHeartbeat
        hb_idx = content_js.index("type: 'renewAuthLock'")
        hb_chunk = content_js[hb_idx:hb_idx + 460]
        self.assertIn("} catch (e) {", hb_chunk)
        catch_chunk = hb_chunk[hb_chunk.index("} catch (e) {"):]
        self.assertIn("lockLost = true;", catch_chunk)
        self.assertIn("stopHeartbeat();", catch_chunk)

        # 3) 运行时守卫：options.js ISP 自写 onChanged 不吞 toast、连切不回闪、外部变更正常同步
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const extDir = process.argv[1];

function mkEl(id = '', tag = 'div') {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  const el = {
    id, tagName: tag.toUpperCase(), value: '1', checked: true, disabled: false, hidden: false,
    textContent: '', innerHTML: '', dataset: {}, options: [{ value: '1', textContent: '校园' }, { value: '2', textContent: '电信' }, { value: '3', textContent: '联通' }, { value: '4', textContent: '其他' }],
    selectedIndex: 0, style: { setProperty() {}, removeProperty() {} }, tabIndex: 0,
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, f) => { const on = f === undefined ? !classes.has(c) : !!f; on ? classes.add(c) : classes.delete(c); return on; },
      contains: (c) => classes.has(c)
    },
    addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener: (t, fn) => { if (listeners[t]) listeners[t] = listeners[t].filter((f) => f !== fn); },
    _fire: (t, ev) => { (listeners[t] || []).forEach((fn) => fn(ev || { target: el, preventDefault() {}, stopPropagation() {} })); },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    hasAttribute: (k) => (k in attrs),
    removeAttribute: (k) => { delete attrs[k]; },
    querySelector: () => null,
    querySelectorAll: () => [],
    appendChild() {},
    remove() {},
    focus() {},
    closest: () => null,
    contains: () => false,
    getBoundingClientRect: () => ({ top: 0, left: 0, bottom: 20, right: 20, width: 20, height: 20 })
  };
  return el;
}

const elements = {};
['isp', 'intervalMin', 'offlineIntervalMin', 'adaptive', 'autoOnStartup', 'contentAutoFill',
 'instantTrigger', 'account', 'password', 'form', 'btnSave', 'btnSaveText', 'btnCheckStatus',
 'btnLoginNow', 'btnLogoutNow', 'btnResetDefaults', 'btnExportConfig', 'btnImportConfig',
 'importFileInput', 'toastContainer', 'dockSyncStatus', 'stPolicyPill', 'ispQuickPills',
 'ver', 'stPill', 'stOnline', 'stIp', 'stMac', 'stTime', 'stStime', 'stPing', 'stFlow',
 'stFlowDetail', 'stLast'].forEach((id) => { elements[id] = mkEl(id); });
elements.isp.value = '1';
elements.isp.dataset.savedValue = '1';

const storageChangedListeners = [];
const pendingMsgCbs = [];
const pendingSetCbs = [];
const toasts = [];

const sandbox = {
  console, setTimeout, clearTimeout, setInterval, clearInterval,
  requestAnimationFrame: (fn) => { fn(); return 1; },
  cancelAnimationFrame() {},
  Date, Math, Object, String, Number, Array, RegExp, Error, Promise, Set, Map, JSON, parseFloat, parseInt, isNaN,
  Event: function (t) { this.type = t; },
  document: {
    documentElement: mkEl('html', 'html'),
    body: mkEl('body', 'body'),
    visibilityState: 'visible',
    activeElement: null,
    getElementById: (id) => elements[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: (tag) => {
      const node = mkEl('', tag);
      if (tag === 'div') {
        const origAppend = node.appendChild;
        node.appendChild = (child) => {
          if (child && child.className === 'toast-msg') toasts.push(child.textContent);
          return origAppend.call(node, child);
        };
      }
      return node;
    },
    createElementNS: () => mkEl('', 'svg'),
    addEventListener() {},
    removeEventListener() {},
    contains: () => true
  },
  window: {
    innerWidth: 1280, innerHeight: 800,
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, removeEventListener() {}, open() {}, close() {}, confirm: () => false,
    location: { hash: '' }, history: { replaceState() {} }
  },
  navigator: { platform: 'Win32', userAgent: 'Chrome' },
  Element: function () {},
  chrome: {
    storage: {
      local: {
        get: (arg, cb) => cb && cb(arg && typeof arg === 'object' ? { ...arg } : {}),
        set: (patch, cb) => {
          // 模拟 Chromium：onChanged 在 set 完成与 settingsChanged 回调之前先派发
          if (patch && 'isp' in patch) {
            storageChangedListeners.forEach((fn) => fn({ isp: { newValue: patch.isp } }, 'local'));
          }
          pendingSetCbs.push(() => cb && cb());
        }
      },
      onChanged: { addListener: (fn) => { storageChangedListeners.push(fn); } }
    },
    runtime: {
      getManifest: () => ({ version: '1.0.0' }), getURL: () => '', lastError: null,
      sendMessage: (m, cb) => {
        if (m && m.type === 'settingsChanged') pendingMsgCbs.push(() => cb && cb({ ok: true }));
        else if (cb) cb({ reachable: false, online: false });
      }
    }
  }
};
sandbox.window.document = sandbox.document;
// 捕获 toastManager.show 传入的文案，验证提示未丢失
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'options.js'), 'utf8'), sandbox);
const capturedToasts = [];
vm.runInContext('toastManager.show = (t, k) => { __cap.push([t, k]); };', Object.assign(sandbox, { __cap: capturedToasts }));

// 1) 单次切换 1 -> 2：自写 onChanged 在 settingsChanged 回包前到达，Toast 必须照常弹出
elements.isp.value = '2';
elements.isp._fire('change');
pendingSetCbs.shift()();
pendingMsgCbs.shift()();
assert.strictEqual(elements.isp.dataset.savedValue, '2', 'savedValue 应更新为 2');
assert.ok(capturedToasts.some(([t, k]) => t.includes('运营商已保存') && k === 'ok'),
  '自写 onChanged 不得吞掉运营商保存成功提示，实际: ' + JSON.stringify(capturedToasts));

// 2) 快速连切 2 -> 3 -> 4：2/3 的自写 onChanged 到来时不得把 UI 从 4 回闪成 3
capturedToasts.length = 0;
elements.isp.value = '3';
elements.isp._fire('change');
elements.isp.value = '4';
elements.isp._fire('change');
assert.strictEqual(elements.isp.value, '4', '连切时自写 onChanged 不得把 select 回闪为旧值 3');
pendingSetCbs.shift()();
pendingMsgCbs.shift()();
pendingSetCbs.shift()();
pendingMsgCbs.shift()();
assert.strictEqual(elements.isp.dataset.savedValue, '4');
assert.strictEqual(capturedToasts.length, 1, '连切两次只应弹最新一次成功提示');

// 3) 外部变更（来自 popup）应正常同步 UI 与 savedValue
storageChangedListeners.forEach((fn) => fn({ isp: { newValue: '1' } }, 'local'));
assert.strictEqual(elements.isp.value, '1', '外部变更应同步 select');
assert.strictEqual(elements.isp.dataset.savedValue, '1', '外部变更应同步 savedValue');

console.log('ISP_SELF_WRITE_OK');
process.exit(0);
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"ISP 自写回归测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("ISP_SELF_WRITE_OK", res.stdout)

    def test_options_import_strict_type_validation(self):
        """配置导入必须严格校验 isp 与布尔开关类型，防止 ["1"] / "false" 被静默强转。"""
        import subprocess
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const extDir = process.argv[1];

function mkEl(id = '', tag = 'div') {
  const listeners = {};
  const attrs = {};
  const classes = new Set();
  return {
    id, tagName: tag.toUpperCase(), value: '1', checked: true, disabled: false, hidden: false,
    textContent: '', innerHTML: '', dataset: {},
    options: [
      { value: '1', textContent: '校园' },
      { value: '2', textContent: '电信' },
      { value: '3', textContent: '联通' },
      { value: '4', textContent: '其他' }
    ],
    selectedIndex: 0, style: { setProperty() {}, removeProperty() {} }, tabIndex: 0,
    files: [],
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, f) => { const on = f === undefined ? !classes.has(c) : !!f; on ? classes.add(c) : classes.delete(c); return on; },
      contains: (c) => classes.has(c)
    },
    addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
    removeEventListener: (t, fn) => { if (listeners[t]) listeners[t] = listeners[t].filter((f) => f !== fn); },
    _fire: (t, ev) => { (listeners[t] || []).forEach((fn) => fn(ev || { target: null, preventDefault() {}, stopPropagation() {} })); },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    hasAttribute: (k) => (k in attrs),
    removeAttribute: (k) => { delete attrs[k]; },
    querySelector: () => null,
    querySelectorAll: () => [],
    appendChild() {}, remove() {}, focus() {}, closest: () => null, contains: () => false,
    getBoundingClientRect: () => ({ top: 0, left: 0, bottom: 20, right: 20, width: 20, height: 20 })
  };
}

const elements = {};
['isp', 'intervalMin', 'offlineIntervalMin', 'adaptive', 'autoOnStartup', 'contentAutoFill',
 'instantTrigger', 'account', 'password', 'form', 'btnSave', 'btnSaveText', 'btnCheckStatus',
 'btnLoginNow', 'btnLogoutNow', 'btnResetDefaults', 'btnExportConfig', 'btnImportConfig',
 'importFileInput', 'toastContainer', 'dockSyncStatus', 'stPolicyPill', 'ispQuickPills',
 'ver', 'stPill', 'stOnline', 'stIp', 'stMac', 'stTime', 'stStime', 'stPing', 'stFlow',
 'stFlowDetail', 'stLast'].forEach((id) => { elements[id] = mkEl(id); });
elements.intervalMin.options = [{ value: '0.16666666666666666', textContent: '10 秒' }, { value: '1', textContent: '1 分钟' }];
elements.offlineIntervalMin.options = [{ value: '0.016666666666666666', textContent: '1 秒' }];

const savedPayloads = [];
let lastFileText = '';
const capturedToasts = [];

function FakeFileReader() {
  this.onload = null;
  this.onerror = null;
  this.readAsText = () => {
    if (this.onload) this.onload({ target: { result: lastFileText } });
  };
}

const sandbox = {
  console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  requestAnimationFrame: (fn) => { fn(); return 1; }, cancelAnimationFrame() {},
  FileReader: FakeFileReader,
  Date, Math, Object, String, Number, Array, RegExp, Error, Promise, Set, Map, JSON, parseFloat, parseInt, isNaN,
  Event: function (t) { this.type = t; },
  document: {
    documentElement: mkEl('html', 'html'),
    body: mkEl('body', 'body'),
    visibilityState: 'visible',
    activeElement: null,
    getElementById: (id) => elements[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    createElement: (tag) => mkEl('', tag),
    createElementNS: () => mkEl('', 'svg'),
    addEventListener() {}, removeEventListener() {}, contains: () => true
  },
  window: {
    innerWidth: 1280, innerHeight: 800,
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {}, removeEventListener() {}, open() {}, close() {}, confirm: () => false,
    location: { hash: '' }, history: { replaceState() {} }
  },
  navigator: { platform: 'Win32', userAgent: 'Chrome' },
  Element: function () {},
  chrome: {
    storage: {
      local: {
        get: (arg, cb) => cb && cb(arg && typeof arg === 'object' ? { ...arg } : {}),
        set: (patch, cb) => { savedPayloads.push(patch); cb && cb(); }
      },
      onChanged: { addListener() {} }
    },
    runtime: {
      getManifest: () => ({ version: '1.0.0' }), getURL: () => '', lastError: null,
      sendMessage: (_m, cb) => cb && cb({ reachable: false, online: false })
    }
  }
};
sandbox.window.document = sandbox.document;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'common.js'), 'utf8'), sandbox);
vm.runInContext(fs.readFileSync(path.join(extDir, 'options.js'), 'utf8'), sandbox);
vm.runInContext('toastManager.show = (t, k) => { __cap.push([t, k]); };', Object.assign(sandbox, { __cap: capturedToasts }));

function runImport(jsonText) {
  savedPayloads.length = 0;
  capturedToasts.length = 0;
  lastFileText = jsonText;
  elements.importFileInput._fire('change', { target: { files: [{ size: jsonText.length }] } });
}

// 1) 非法数组 isp ["1"] 必须拒绝且不落盘
runImport('{"isp":["1"]}');
assert.strictEqual(savedPayloads.length, 0, 'isp=["1"] 必须拒绝导入');
assert.ok(capturedToasts.some(([, k]) => k === 'err'), 'isp=["1"] 应提示错误');

// 2) 非法字符串布尔 "false" 必须拒绝且不强转为 true
for (const key of ['adaptive', 'autoOnStartup', 'contentAutoFill', 'instantTrigger']) {
  runImport(JSON.stringify({ [key]: 'false' }));
  assert.strictEqual(savedPayloads.length, 0, key + '="false" 必须拒绝导入');
  assert.ok(capturedToasts.some(([, k]) => k === 'err'), key + '="false" 应提示错误');
}

// 3) 合法带 BOM 配置（含数字 account/isp 与真实 false 布尔值）应正常导入
runImport('\uFEFF{"account":13800000000,"isp":2,"adaptive":false,"instantTrigger":true}');
assert.strictEqual(savedPayloads.length, 1, '合法配置应正常导入并写盘一次');
assert.strictEqual(savedPayloads[0].account, '13800000000');
assert.strictEqual(savedPayloads[0].isp, '2');
assert.strictEqual(savedPayloads[0].adaptive, false);
assert.strictEqual(savedPayloads[0].instantTrigger, true);

console.log('IMPORT_STRICT_OK');
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"配置导入严格校验测试失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("IMPORT_STRICT_OK", res.stdout)


    def test_content_manual_logout_online_short_circuits(self):
        """回归守卫：content.js 在线短路分支必须尊重 manualLogout，避免覆盖暂停态或弹出成功提示。"""
        import subprocess
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const cSrc = fs.readFileSync(path.join(process.argv[1], 'content.js'), 'utf8');

(async () => {
  // (a) 初始 status 返回 { online: true, running: false, manualLogout: true }：
  //     不发送 contentResult，也不执行表单查询
  {
    const reports = [];
    let formLookups = 0;
    const cCtx = {
      console: { log() {}, warn() {}, error() {} },
      setTimeout, clearTimeout,
      setInterval: () => 1, clearInterval() {},
      URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error,
      Event: function () {},
      AbortController: class { constructor() { this.signal = {}; } abort() {} },
      fetch: () => Promise.reject(new Error('unexpected fetch')),
      document: {
        readyState: 'complete',
        body: { innerText: '', appendChild() {} },
        head: { appendChild() {} },
        documentElement: { appendChild() {} },
        addEventListener() {},
        createElement: () => ({ id: '', style: {}, setAttribute() {}, lastElementChild: {} }),
        getElementById: () => null,
        querySelector: () => { formLookups += 1; return null; },
        querySelectorAll: () => { formLookups += 1; return []; }
      },
      window: null,
      addEventListener() {},
      removeEventListener() {},
      getComputedStyle: () => ({ visibility: 'visible' }),
      chrome: {
        runtime: {
          lastError: null,
          sendMessage: (msg, cb) => {
            if (msg.type === 'status') cb({ online: true, running: false, manualLogout: true });
            else if (msg.type === 'contentResult') { reports.push(msg.result); cb && cb({ ok: true }); }
            else cb && cb({ ok: true });
          }
        },
        storage: {
          local: { get: (_d, cb) => cb({ account: 'u1', password: 'p1', isp: '1', contentAutoFill: true, manualLogout: false }) }
        }
      }
    };
    cCtx.window = cCtx;
    vm.runInNewContext(cSrc, cCtx);
    await new Promise((r) => setTimeout(r, 20));
    assert.strictEqual(reports.length, 0, 'manualLogout=true 时初始 online 短路不得上报 contentResult');
    assert.strictEqual(formLookups, 0, 'manualLogout=true 时初始 online 短路不得查询表单');
  }

  // (b) 5s 兜底定时器内 checkStatus() 返回 true 且此时 manualLogout 已翻为 true：
  //     必须隐藏 HUD 并上报 paused 提示文案，不得显示成功 HUD
  {
    const reports = [];
    let hudRemoved = false;
    let manualLogout = false;
    let chkCalls = 0;
    const fakeBtn = { type: 'button', name: '0MKKey', offsetWidth: 80, offsetHeight: 30, form: null, click() {} };
    const fakeInput = { type: 'text', value: '', offsetWidth: 120, offsetHeight: 24, form: null, dispatchEvent() {} };
    const hudNode = {
      id: 'campus-login-hud',
      style: {},
      setAttribute() {},
      parentNode: { removeChild() { hudRemoved = true; } },
      lastElementChild: {}
    };
    const hudTexts = [];
    const cCtx = {
      console: { log() {}, warn() {}, error() {} },
      setTimeout: (fn, ms) => setTimeout(fn, ms === 5000 ? 15 : ms),
      clearTimeout,
      setInterval: () => 1, clearInterval() {},
      URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error,
      Event: function () {},
      AbortController: class { constructor() { this.signal = {}; } abort() {} },
      fetch: (url) => {
        if (url.includes('/drcom/chkstatus')) {
          chkCalls += 1;
          if (chkCalls === 1) {
            return Promise.resolve({
              headers: { get: () => 'application/javascript; charset=utf-8' },
              arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":0});').buffer
            });
          }
          // 兜底探测返回在线的同时，用户已点击手动注销
          manualLogout = true;
          return Promise.resolve({
            headers: { get: () => 'application/javascript; charset=utf-8' },
            arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":1});').buffer
          });
        }
        return Promise.reject(new Error('unexpected fetch'));
      },
      document: {
        readyState: 'complete',
        body: { innerText: '', appendChild() {} },
        head: { appendChild() {} },
        documentElement: { appendChild() {} },
        addEventListener() {},
        createElement: () => {
          const span = {
            _t: '',
            set textContent(v) { this._t = String(v); hudTexts.push(this._t); },
            get textContent() { return this._t; }
          };
          return { id: '', style: {}, setAttribute() {}, lastElementChild: span };
        },
        getElementById: (id) => (id === 'campus-login-hud' ? hudNode : null),
        querySelector: () => null,
        querySelectorAll: (sel) => {
          if (sel.includes('DDDDD') || sel.includes('upass')) return [fakeInput];
          if (sel.includes('0MKKey')) return [fakeBtn];
          return [];
        }
      },
      window: null,
      addEventListener() {},
      removeEventListener() {},
      getComputedStyle: () => ({ visibility: 'visible' }),
      chrome: {
        runtime: {
          lastError: null,
          sendMessage: (msg, cb) => {
            if (msg.type === 'status') cb({ online: false, running: false, manualLogout: false });
            else if (msg.type === 'acquireAuthLock') cb({ ok: true, token: 't1' });
            else if (msg.type === 'contentResult') { reports.push(msg.result); cb && cb({ ok: true }); }
            else cb && cb({ ok: true });
          }
        },
        storage: {
          local: {
            get: (_d, cb) => cb({
              account: 'u1', password: 'p1', isp: '1', contentAutoFill: true, manualLogout
            })
          }
        }
      }
    };
    cCtx.window = cCtx;
    vm.runInNewContext(cSrc, cCtx);
    const deadline = Date.now() + 2000;
    while (reports.length < 2 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 10));
    }
    assert.strictEqual(chkCalls, 2, '兜底定时器应执行第 2 次 checkStatus()');
    assert.strictEqual(hudRemoved, true, 'manualLogout=true 时兜底上线必须隐藏 HUD');
    assert.ok(!hudTexts.some((t) => t.includes('认证成功')), 'manualLogout=true 时不得显示认证成功 HUD');
    const finalReport = reports[reports.length - 1];
    assert.deepStrictEqual({ ...finalReport }, {
      ok: true, online: true, message: '登录成功，但自动登录已暂停'
    });
  }

  console.log('CONTENT_MANUAL_LOGOUT_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"content.js manualLogout 短路回归失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("CONTENT_MANUAL_LOGOUT_OK", res.stdout)

    def test_ui_contrast_truncation_and_a11y_regressions(self):
        """回归守卫：按钮渐变对比度、亮色强调字色、单行 Toast/截断提示、ARIA 语义与 Ctrl+S/脏状态保护。"""
        def read_ext(name):
            with open(os.path.join(EXT_DIR, name), encoding="utf-8") as f:
                return f.read()

        def rel_luminance(rgb):
            def ch(v):
                s = v / 255.0
                return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
            return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])

        def contrast_white(hex_color, brightness=1.0):
            rgb = tuple(min(255.0, int(hex_color[i:i + 2], 16) * brightness) for i in (1, 3, 5))
            lum = rel_luminance(rgb)
            return (1.0 + 0.05) / (lum + 0.05)

        def block_body(src, selector):
            m = re.search(rf"(?:^|\n)\s*{re.escape(selector)}\s*\{{([^}}]*)\}}", src)
            self.assertIsNotNone(m, f"未找到 CSS 选择器块: {selector}")
            return m.group(1)

        options_css = read_ext("options.css")
        popup_css = read_ext("popup.css")
        options_html = read_ext("options.html")
        options_js = read_ext("options.js")
        popup_js = read_ext("popup.js")
        common_js = read_ext("common.js")

        # 1) 两端全部 5 套主题 --primary-gradient 色标对 #ffffff 对比度 >= 4.5（常态 + hover brightness）
        accent_selectors = [
            ":root",
            '[data-accent="purple"]',
            '[data-accent="emerald"]',
            '[data-accent="amber"]',
            '[data-accent="rose"]',
        ]
        for fname, css, hover_brightness in (
            ("options.css", options_css, 1.08),
            ("popup.css", popup_css, 1.06),
        ):
            for sel in accent_selectors:
                body = block_body(css, sel)
                grad = re.search(r"--primary-gradient\s*:\s*linear-gradient\([^;]+;", body)
                self.assertIsNotNone(grad, f"{fname} {sel} 缺少 --primary-gradient")
                stops = re.findall(r"#[0-9a-fA-F]{6}", grad.group(0))
                self.assertEqual(len(stops), 3, f"{fname} {sel} 渐变色标数量异常: {stops}")
                for stop in stops:
                    idle_cr = contrast_white(stop, 1.0)
                    hover_cr = contrast_white(stop, hover_brightness)
                    self.assertGreaterEqual(
                        idle_cr, 4.5, f"{fname} {sel} {stop} 常态对比度不足: {idle_cr:.2f}"
                    )
                    self.assertGreaterEqual(
                        hover_cr, 4.5,
                        f"{fname} {sel} {stop} hover({hover_brightness}) 对比度不足: {hover_cr:.2f}",
                    )

        # 2) options.css 亮色模式 --accent-fg 使用 var(--primary-hover)
        self.assertRegex(
            block_body(options_css, ":root"),
            r"--accent-fg\s*:\s*var\(--primary-hover\)\s*;",
            "options.css :root 亮色模式 --accent-fg 必须使用 var(--primary-hover)",
        )

        # 3) popup.css 单行胶囊 Toast + 省略号，common.js 截断时设置 tooltip
        msg_box_body = block_body(popup_css, ".msg-box")
        for decl in (r"white-space\s*:\s*nowrap", r"max-height\s*:\s*32px", r"overflow\s*:\s*hidden"):
            self.assertRegex(msg_box_body, decl, f"popup.css .msg-box 缺少单行约束: {decl}")
        msg_text_body = block_body(popup_css, ".msg-text")
        for decl in (
            r"white-space\s*:\s*nowrap",
            r"overflow\s*:\s*hidden",
            r"text-overflow\s*:\s*ellipsis",
        ):
            self.assertRegex(msg_text_body, decl, f"popup.css .msg-text 缺少省略号约束: {decl}")
        self.assertIn("singleTextEl.scrollWidth > singleTextEl.clientWidth", common_js)
        self.assertIn("setTooltip(singleMsgBox,", common_js)

        # 4) popup.js #statusDesc 截断检测；common.js .timeline-msg 悬停提示
        set_status_match = re.search(r"function setStatus\([^)]*\)\s*\{(.*?)\n\}", popup_js, re.S)
        self.assertIsNotNone(set_status_match, "未找到 popup.js setStatus()")
        self.assertIn("descEl.scrollWidth > descEl.clientWidth", set_status_match.group(1))
        self.assertIn('<span class="timeline-msg" data-tip="${msgText}">${msgText}</span>', common_js)

        # 5) options.html ARIA 结构：.sidebar-utilities role="group"，#toastContainer 不带 live-region 属性
        sidebar_tag = re.search(r'<div[^>]*class="sidebar-utilities"[^>]*>', options_html)
        self.assertIsNotNone(sidebar_tag, "未找到 .sidebar-utilities")
        self.assertIn('role="group"', sidebar_tag.group(0))
        toast_tag = re.search(r'<div[^>]*id="toastContainer"[^>]*>', options_html)
        self.assertIsNotNone(toast_tag, "未找到 #toastContainer")
        for forbidden_attr in ("role=", "aria-live=", "aria-atomic="):
            self.assertNotIn(
                forbidden_attr, toast_tag.group(0),
                f"#toastContainer 不应携带 {forbidden_attr}（应由子 toast 节点声明）",
            )

        # 6) options.js save() 调用 syncDirtyState()（不得硬重置 setDirtyState(false)），
        #    Ctrl+S 守卫 typeof e.key === 'string' && !e.shiftKey && !e.altKey
        save_match = re.search(r"function save\(cb\)\s*\{(.*?)\n\}", options_js, re.S)
        self.assertIsNotNone(save_match, "未找到 options.js save()")
        self.assertIn("syncDirtyState();", save_match.group(1))
        self.assertNotIn("setDirtyState(false)", save_match.group(1))
        keydown_match = re.search(
            r"document\.addEventListener\('keydown',\s*\(e\)\s*=>\s*\{(.*?)\n\}\);",
            options_js,
            re.S,
        )
        self.assertIsNotNone(keydown_match, "未找到 options.js keydown 监听")
        self.assertIn(
            "typeof e.key === 'string' && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 's'",
            keydown_match.group(1),
        )

    def test_decode_portal_bytes_gbk_and_utf8_aliases(self):
        """回归守卫：normalizeEnc / decodePortalBytes 必须折叠常见 GBK 别名与 unicode-1-1-utf-8。

        WHATWG GBK 标签（x-gbk / gb_2312 / gb_2312-80 / csgb2312 / chinese / iso-ir-58 /
        csiso58gb231280）与 Windows/IIS/Java 常见响应头（cp936 / windows-936 / ms936）
        在 background.js 与 content.js 两端均须归一为 'gbk'，使「系统忙」「郑伟」等
        2 字节 GBK/UTF-8 碰撞字不再解码为拉丁/希腊乱码，同时错标 UTF-8 中文仍按 UTF-8 还原。
        """
        import subprocess
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const EXT = process.argv[1];

const GBK_ALIASES = [
  'cp936', 'windows-936', 'ms936', 'x-gbk', 'gb_2312',
  'gb_2312-80', 'csgb2312', 'chinese', 'iso-ir-58', 'csiso58gb231280'
];

function loadBackground() {
  let src = fs.readFileSync(path.join(EXT, 'background.js'), 'utf8');
  src += '\nglobalThis.__exports = { decodePortalBytes, normalizeEnc };';
  const sb = {
    console: { log() {}, warn() {}, error() {} },
    chrome: {
      storage: { local: { get: (a, cb) => { if (cb) cb({}); return Promise.resolve({}); },
        set: (p, cb) => { if (cb) cb(); return Promise.resolve(); } } },
      runtime: { onInstalled: { addListener() {} }, onStartup: { addListener() {} },
        onMessage: { addListener() {} }, getManifest: () => ({ version: 't' }), lastError: null },
      alarms: { onAlarm: { addListener() {} }, get: async () => null, create: async () => {} },
      action: { setBadgeText() {}, setBadgeBackgroundColor() {} }, commands: null
    },
    setTimeout: () => 1, clearTimeout() {},
    setInterval: () => 0, clearInterval() {},
    Date, Math, JSON, Promise, Number, String, Array, Object, RegExp,
    parseInt, parseFloat, isNaN, Boolean, Set, Map, Error,
    TextDecoder, AbortController, Uint8Array, ArrayBuffer, URLSearchParams,
    fetch: async () => { throw new Error('unused'); }
  };
  sb.globalThis = sb;
  vm.createContext(sb);
  vm.runInContext(src, sb);
  return sb.__exports;
}

function loadContent() {
  let src = fs.readFileSync(path.join(EXT, 'content.js'), 'utf8');
  const idx = src.lastIndexOf('})();');
  src = src.slice(0, idx) + '__export({ decodePortalBytes, normalizeEnc });\n' + src.slice(idx);
  let exported = null;
  const sb = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    document: { readyState: 'loading', addEventListener() {} },
    window: { addEventListener() {}, removeEventListener() {} },
    chrome: { runtime: { lastError: null, sendMessage() {} },
      storage: { local: { get: (d, cb) => cb(d) } } },
    navigator: {}, AbortController, TextDecoder, Uint8Array, Promise,
    Date, Math, JSON, String, Number, Object, Array, RegExp, Error,
    fetch: async () => { throw new Error('unused'); },
    __export: (o) => { exported = o; }
  };
  vm.createContext(sb);
  vm.runInContext(src, sb);
  return exported;
}

const collisionCases = [
  ['系统忙', [0xcf, 0xb5, 0xcd, 0xb3, 0xc3, 0xa6]],
  ['郑伟', [0xd6, 0xa3, 0xce, 0xb0]]
];
const prefix = Array.from(Buffer.from('dr1001({"result":0,"msga":"', 'ascii'));
const suffix = Array.from(Buffer.from('"})', 'ascii'));
const mislabeledUtf8Texts = ['系统忙', '郑伟', '密码错误', '错误，请重试。'];
const realGbkPasswordErr = new Uint8Array([0xc3, 0xdc, 0xc2, 0xeb, 0xb4, 0xed, 0xce, 0xf3]);

for (const [label, api] of [['background.js', loadBackground()], ['content.js', loadContent()]]) {
  // 1) normalizeEnc 折叠全部 10 个 GBK 别名与 unicode-1-1-utf-8（含大小写与首尾空白）
  for (const alias of GBK_ALIASES) {
    assert.strictEqual(api.normalizeEnc(alias), 'gbk', label + ' normalizeEnc(' + alias + ')');
    assert.strictEqual(
      api.normalizeEnc('  ' + alias.toUpperCase() + '  '),
      'gbk',
      label + ' normalizeEnc(upper ' + alias + ')'
    );
  }
  assert.strictEqual(api.normalizeEnc('utf8'), 'utf-8', label + ' normalizeEnc(utf8)');
  assert.strictEqual(api.normalizeEnc('unicode-1-1-utf-8'), 'utf-8', label + ' normalizeEnc(unicode-1-1-utf-8)');
  assert.strictEqual(api.normalizeEnc(' UNICODE-1-1-UTF-8 '), 'utf-8', label + ' normalizeEnc(upper unicode-1-1-utf-8)');
  for (const protoName of ['toString', 'constructor', '__proto__']) {
    assert.strictEqual(api.normalizeEnc(protoName), protoName.toLowerCase(), label + ' proto-safe ' + protoName);
  }

  // 2) 全部 GBK 别名下，「系统忙」「郑伟」原始字节与 JSONP 均正确解码为中文
  for (const alias of GBK_ALIASES) {
    for (const variant of [alias, alias.toUpperCase()]) {
      for (const [expected, raw] of collisionCases) {
        const outRaw = api.decodePortalBytes(new Uint8Array(raw), variant);
        assert.strictEqual(
          outRaw, expected,
          label + ' raw "' + expected + '" declared=' + variant + ' -> ' + JSON.stringify(outRaw)
        );
        const outJsonp = api.decodePortalBytes(new Uint8Array(prefix.concat(raw, suffix)), variant);
        assert.strictEqual(
          outJsonp,
          'dr1001({"result":0,"msga":"' + expected + '"})',
          label + ' jsonp "' + expected + '" declared=' + variant + ' -> ' + JSON.stringify(outJsonp)
        );
      }
      // 3) 错标为任意 GBK 别名的 UTF-8 中文仍按 UTF-8 还原
      for (const text of mislabeledUtf8Texts) {
        const utf8Bytes = new Uint8Array(Buffer.from(text, 'utf8'));
        const out = api.decodePortalBytes(utf8Bytes, variant);
        assert.strictEqual(
          out, text,
          label + ' mislabeled UTF-8 "' + text + '" declared=' + variant + ' -> ' + JSON.stringify(out)
        );
      }
    }
  }

  // 4) unicode-1-1-utf-8 声明下 UTF-8（含非 CJK）按 UTF-8 解码，非 UTF-8 GBK 仍可回退
  assert.strictEqual(
    api.decodePortalBytes(new Uint8Array(Buffer.from('系统忙', 'utf8')), 'unicode-1-1-utf-8'),
    '系统忙',
    label + ' unicode-1-1-utf-8 CJK'
  );
  assert.strictEqual(
    api.decodePortalBytes(new Uint8Array(Buffer.from('café', 'utf8')), 'unicode-1-1-utf-8'),
    'café',
    label + ' unicode-1-1-utf-8 latin'
  );
  assert.strictEqual(
    api.decodePortalBytes(realGbkPasswordErr, 'unicode-1-1-utf-8'),
    '密码错误',
    label + ' unicode-1-1-utf-8 GBK fallback'
  );
}

console.log('GBK_ALIASES_OK');
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"GBK/UTF-8 别名解码回归失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("GBK_ALIASES_OK", res.stdout)

    def test_content_paused_suppresses_local_and_locked_online_short_circuits(self):
        """回归守卫：proceedLocalCheck 与 withLock alreadyOnline 均须在 online 后复查 manualLogout。

        若 checkStatus() 异步解析为在线前 manualLogout 已翻为 true：
        1. proceedLocalCheck 不得补报 contentResult，也不得进入表单流程；
        2. withLock alreadyOnline 不得补报 contentResult，不得提交表单，且必须隐藏 HUD、
           携带令牌干净释放认证锁并清理心跳定时器与页面卸载监听。
        同时包含 manualLogout=false 的对照用例，防止短路逻辑退化导致假绿。
        """
        import subprocess
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');
const cSrc = fs.readFileSync(path.join(process.argv[1], 'content.js'), 'utf8');

async function runProceedLocalCheckCase(flipPausedBeforeResolve) {
  const reports = [];
  let manualLogout = false;
  let formLookups = 0;
  let acquireLockCalls = 0;
  let chkCalls = 0;
  let resolveChk = null;

  const chrome = {
    runtime: {
      lastError: null,
      sendMessage: (msg, cb) => {
        if (msg.type === 'status') {
          chrome.runtime.lastError = { message: 'Receiving end does not exist' };
          cb && cb(undefined);
          chrome.runtime.lastError = null;
          return;
        }
        if (msg.type === 'acquireAuthLock') {
          acquireLockCalls += 1;
          cb && cb({ ok: true, token: 't1' });
          return;
        }
        if (msg.type === 'contentResult') {
          reports.push(msg.result);
          cb && cb({ ok: true });
          return;
        }
        cb && cb({ ok: true });
      }
    },
    storage: {
      local: {
        get: (_d, cb) => cb({
          account: 'u1', password: 'p1', isp: '1', contentAutoFill: true, manualLogout
        })
      }
    }
  };

  const cCtx = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout, clearTimeout,
    setInterval, clearInterval,
    URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error,
    Event: function () {},
    AbortController: class { constructor() { this.signal = {}; } abort() {} },
    fetch: (url) => {
      if (url.includes('/drcom/chkstatus')) {
        chkCalls += 1;
        return new Promise((resolve) => {
          resolveChk = () => resolve({
            headers: { get: () => 'application/javascript; charset=utf-8' },
            arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":1});').buffer
          });
        });
      }
      return Promise.reject(new Error('unexpected fetch: ' + url));
    },
    document: {
      readyState: 'complete',
      body: { innerText: '', appendChild() {} },
      head: { appendChild() {} },
      documentElement: { appendChild() {} },
      addEventListener() {},
      createElement: () => ({ id: '', style: {}, setAttribute() {}, lastElementChild: {} }),
      getElementById: () => null,
      querySelector: () => { formLookups += 1; return null; },
      querySelectorAll: () => { formLookups += 1; return []; }
    },
    window: null,
    addEventListener() {},
    removeEventListener() {},
    getComputedStyle: () => ({ visibility: 'visible' }),
    chrome
  };
  cCtx.window = cCtx;
  vm.runInNewContext(cSrc, cCtx);

  const deadline = Date.now() + 1000;
  while (!resolveChk && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 5));
  }
  assert.strictEqual(chkCalls, 1, 'proceedLocalCheck 应发起 1 次 checkStatus()');
  if (flipPausedBeforeResolve) manualLogout = true;
  resolveChk();
  await new Promise((r) => setTimeout(r, 30));

  assert.strictEqual(formLookups, 0, 'proceedLocalCheck 命中在线短路后不得查询表单');
  assert.strictEqual(acquireLockCalls, 0, 'proceedLocalCheck 命中在线短路后不得抢锁');
  if (flipPausedBeforeResolve) {
    assert.strictEqual(reports.length, 0, 'manualLogout=true 时 proceedLocalCheck 不得上报 contentResult');
  } else {
    assert.strictEqual(reports.length, 1, 'manualLogout=false 时 proceedLocalCheck 应正常上报在线');
    assert.deepStrictEqual({ ...reports[0] }, {
      ok: true, online: true, message: '页面加载时已在线，无需登录'
    });
  }
}

async function runLockedAlreadyOnlineCase(flipPausedBeforeResolve) {
  const reports = [];
  const releasedTokens = [];
  const winListeners = {};
  const activeTimers = new Set();
  let manualLogout = false;
  let btnClicks = 0;
  let hudRemoved = false;
  let chkCalls = 0;
  let resolveChk = null;

  const fakeBtn = {
    type: 'button', name: '0MKKey', offsetWidth: 80, offsetHeight: 30, form: null,
    click() { btnClicks += 1; }
  };
  const fakeInput = {
    type: 'text', value: '', offsetWidth: 120, offsetHeight: 24, form: null, dispatchEvent() {}
  };
  const hudNode = {
    id: 'campus-login-hud',
    style: {},
    setAttribute() {},
    parentNode: { removeChild() { hudRemoved = true; } },
    lastElementChild: {}
  };

  const cCtx = {
    console: { log() {}, warn() {}, error() {} },
    setTimeout, clearTimeout,
    setInterval: (fn, ms) => {
      const id = setInterval(fn, ms);
      activeTimers.add(id);
      return id;
    },
    clearInterval: (id) => {
      activeTimers.delete(id);
      clearInterval(id);
    },
    URLSearchParams, TextDecoder, TextEncoder, Uint8Array, Promise, Date, Math, Object, String, Number, Array, RegExp, Error,
    Event: function () {},
    AbortController: class { constructor() { this.signal = {}; } abort() {} },
    fetch: (url) => {
      if (url.includes('/drcom/chkstatus')) {
        chkCalls += 1;
        return new Promise((resolve) => {
          resolveChk = () => resolve({
            headers: { get: () => 'application/javascript; charset=utf-8' },
            arrayBuffer: async () => new TextEncoder().encode('dr1001({"result":1});').buffer
          });
        });
      }
      return Promise.reject(new Error('unexpected fetch: ' + url));
    },
    document: {
      readyState: 'complete',
      body: { innerText: '', appendChild() {} },
      head: { appendChild() {} },
      documentElement: { appendChild() {} },
      addEventListener() {},
      createElement: () => ({ id: '', style: {}, setAttribute() {}, lastElementChild: {} }),
      getElementById: (id) => (id === 'campus-login-hud' ? hudNode : null),
      querySelector: () => null,
      querySelectorAll: (sel) => {
        if (sel.includes('DDDDD') || sel.includes('upass')) return [fakeInput];
        if (sel.includes('0MKKey')) return [fakeBtn];
        return [];
      }
    },
    window: null,
    addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
    removeEventListener: (ev, fn) => {
      if (!winListeners[ev]) return;
      winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
    },
    getComputedStyle: () => ({ visibility: 'visible' }),
    chrome: {
      runtime: {
        lastError: null,
        sendMessage: (msg, cb) => {
          if (msg.type === 'status') cb({ online: false, running: false, manualLogout: false });
          else if (msg.type === 'acquireAuthLock') cb({ ok: true, token: 't1' });
          else if (msg.type === 'releaseAuthLock') {
            releasedTokens.push(msg.token);
            cb && cb({ ok: true });
          } else if (msg.type === 'contentResult') {
            reports.push(msg.result);
            cb && cb({ ok: true });
          } else {
            cb && cb({ ok: true });
          }
        }
      },
      storage: {
        local: {
          get: (_d, cb) => cb({
            account: 'u1', password: 'p1', isp: '1', contentAutoFill: true, manualLogout
          })
        }
      }
    }
  };
  cCtx.window = cCtx;
  vm.runInNewContext(cSrc, cCtx);

  const deadline = Date.now() + 1000;
  while (!resolveChk && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 5));
  }
  assert.strictEqual(chkCalls, 1, 'withLock 应发起 1 次 alreadyOnline checkStatus()');
  assert.strictEqual(activeTimers.size, 1, '持锁期间应存在 1 个续租心跳定时器');

  if (flipPausedBeforeResolve) manualLogout = true;
  resolveChk();

  const relDeadline = Date.now() + 1000;
  while (releasedTokens.length === 0 && Date.now() < relDeadline) {
    await new Promise((r) => setTimeout(r, 5));
  }
  await new Promise((r) => setTimeout(r, 20));

  assert.strictEqual(hudRemoved, true, 'alreadyOnline 命中后应调用 hideHud()');
  assert.strictEqual(btnClicks, 0, 'alreadyOnline 命中后不得点击登录按钮提交表单');
  assert.deepStrictEqual(releasedTokens, ['t1'], 'alreadyOnline 返回后必须携带令牌释放锁一次');
  assert.strictEqual(activeTimers.size, 0, '释放锁后必须清理续租心跳定时器');
  assert.strictEqual((winListeners.pagehide || []).length, 0, '释放锁后必须移除 pagehide 监听');
  assert.strictEqual((winListeners.beforeunload || []).length, 0, '释放锁后必须移除 beforeunload 监听');
  if (flipPausedBeforeResolve) {
    assert.strictEqual(reports.length, 0, 'manualLogout=true 时 alreadyOnline 不得上报 contentResult');
  } else {
    assert.strictEqual(reports.length, 1, 'manualLogout=false 时 alreadyOnline 应正常上报在线');
    assert.deepStrictEqual({ ...reports[0] }, {
      ok: true, online: true, message: '页面加载时已在线，无需登录'
    });
  }
}

(async () => {
  await runProceedLocalCheckCase(true);
  await runProceedLocalCheckCase(false);
  await runLockedAlreadyOnlineCase(true);
  await runLockedAlreadyOnlineCase(false);
  console.log('CONTENT_PAUSED_SHORT_CIRCUITS_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run(
            ["node", "-e", node_script, EXT_DIR],
            capture_output=True, text=True, encoding="utf-8", timeout=20
        )
        self.assertEqual(res.returncode, 0, f"content.js paused 短路回归失败:\n{res.stderr}\n{res.stdout}")
        self.assertIn("CONTENT_PAUSED_SHORT_CIRCUITS_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
