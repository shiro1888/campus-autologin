/**
 * 校园网自动登录 — Service Worker (MV3)
 *
 * 协议说明（逆向自 172.30.100.2 Dr.COM / 哆点 ePortal）：
 *   状态：GET /drcom/chkstatus?callback=dr1001&v=<rand>&lang=zh&jsVersion=4.1.3
 *   登录：GET /drcom/login?callback=dr1002&DDDDD=<账号>&upass=<密码>&...
 * 全部为 JSONP，返回形如 dr1001({...}); 需先剥壳再 JSON.parse。
 */

'use strict';

// ---------------------------------------------------------------------------
// 常量
// ---------------------------------------------------------------------------

const PORTAL_HOST = '172.30.100.2';
const PORTAL_ORIGIN = 'http://' + PORTAL_HOST;
const URL_CHKSTATUS = PORTAL_ORIGIN + '/drcom/chkstatus';
const URL_LOGIN = PORTAL_ORIGIN + '/drcom/login';
const JS_VERSION = '4.1.3';

const ALARM_NAME = 'campus-auto-login';
// 内容脚本认证锁的持久化键（chrome.storage.session）。SW 可被回收，仅靠模块变量
// + setTimeout 无法跨回收保持互斥；session storage 可跨 SW 重启（浏览器重启清空）。
const CONTENT_LOCK_KEY = 'contentAuthLock';
const DEFAULT_INTERVAL_MIN = 10 / 60;   // 默认 10 秒（自适应在线巡检，掉线自动切至 1 秒抢修）
// 下限 1 秒。注意：Chrome 官方文档说 alarms 最快 30 秒，但那只对「已打包/商店安装」
// 的扩展生效；开发者模式加载的未打包扩展不受此限制，实测 1 秒可正常触发。
const MIN_INTERVAL_MIN = 1 / 60;
const MAX_INTERVAL_MIN = 60;
// 已打包 / 商店安装的扩展会被浏览器强制的最小闹钟周期：
//   Chrome 120+    -> 30 秒
//   Chrome 111-119 -> 1 分钟（manifest 的 minimum_chrome_version 是 111）
// 未打包扩展不受此限，但一旦被夹紧，周期比较必须能识别出来，否则每次唤醒都会重建
// 闹钟（create 会重置计时起点，其他事件频繁唤醒时可能让巡检被无限推迟）。
// 这里取所有受支持浏览器可能出现的最长夹紧值（1 分钟），配合 requested /
// lastRequested 一起判定，见 isAlarmPeriodSatisfied。
const MAX_CLAMPED_PERIOD_MIN = 1;

// 门户探测失败时的退避参数：前 BACKOFF_GRACE_ATTEMPTS 次仍按掉线间隔快速重试
// （校园网瞬断一般几秒到几十秒），之后指数退避并封顶 BACKOFF_MAX_MIN，
// 避免人不在校园网内（在家 / 热点）时变成每秒一次的无意义空转。
const BACKOFF_MAX_MIN = 1;
const BACKOFF_GRACE_ATTEMPTS = 10;

// 瞬时触发的节流窗口：短时间内的连续导航失败只触发一次
const INSTANT_THROTTLE_MS = 15000;
// autoLogin 因并发被跳过时的重试窗口。断网时导航失败是洪水式事件，
// 若「跳过就完全归还 15 秒窗口」，会形成「跳过→立刻重试→再跳过」的无限循环，
// 每个事件都调一次 autoLogin（实测 30 个事件调用 30 次）。改为只缩短到
// 1 秒：真正需要抢修的那次最多等 1 秒（而非 15 秒），洪水又被限到每秒 1 次。
const INSTANT_RETRY_AFTER_SKIP_MS = 1000;

// 只有「网络层」错误才可能意味着校园网断了。白名单之外的（如 net::ERR_ABORTED
// —— 用户按 ESC 中断加载）一律忽略，否则随便一个打不开的页面都会白唤醒一次门户请求。
const INSTANT_ERROR_WHITELIST = [
  'net::ERR_INTERNET_DISCONNECTED',
  'net::ERR_NAME_NOT_RESOLVED',
  'net::ERR_NAME_RESOLUTION_FAILED',
  'net::ERR_ADDRESS_UNREACHABLE',
  'net::ERR_CONNECTION_TIMED_OUT',
  'net::ERR_CONNECTION_RESET',
  'net::ERR_CONNECTION_REFUSED',
  'net::ERR_CONNECTION_CLOSED',
  'net::ERR_CONNECTION_FAILED',
  'net::ERR_CONNECTION_ABORTED',
  'net::ERR_NETWORK_CHANGED',
  'net::ERR_NETWORK_ACCESS_DENIED',
  'net::ERR_PROXY_CONNECTION_FAILED',
  'net::ERR_TIMED_OUT',
  'net::ERR_EMPTY_RESPONSE'
];

const NET_TIMEOUT_MS = 8000;

// 首次运行默认值。账号密码留空 —— 绝不写入任何真实凭据，由用户到设置页填写。
const DEFAULT_SETTINGS = {
  account: '',
  password: '',
  isp: '1',
  intervalMin: DEFAULT_INTERVAL_MIN,   // 在线时的检查间隔
  offlineIntervalMin: 1 / 60,          // 掉线后的检查间隔（默认 1 秒）
  adaptive: true,                      // 自适应：在线慢、掉线快
  autoOnStartup: true,
  contentAutoFill: true,
  instantTrigger: true,
  manualLogout: false,                 // 用户手动注销后置真：暂停一切自动登录
  unreachableStreak: 0,                // 连续探测失败次数（用于指数退避）
  authError: false,                    // 上次登录因凭据类错误失败（重试无意义，降频）
  initialized: true
};

// 失败原因 -> 友好中文提示
const ERROR_MAP = {
  'userid error1': '账号不存在，请检查账号是否填写正确',
  'userid error2': '密码错误，请检查密码',
  'userid error3': '账号被锁定，请联系网络中心',
  'userid error4': '账号已欠费或已停机',
  'userid error5': '账号状态异常，请联系网络中心',
  'userid error6': '该账号已在别处登录',
  'userid error0': '账号或密码错误',
  'password error': '密码错误，请检查密码',
  'error1': '账号不存在',
  'error2': '密码错误',
  'error3': '账号或密码错误',
  // 以下三条是「重试也没用」的凭据类错误，必须显式识别，
  // 否则同一错误码在扩展里会退化成每秒重试（每天上万次注定失败的认证请求）。
  'out of service': '账号已停机，请充值后使用',
  'supplicant version too low': '客户端版本过低',
  'ip has been online': '该 IP 已经在线，无需重复登录',
  'auth error': '认证失败',
  '本时段禁止使用': '当前时段禁止使用校园网（夜间断网/宵禁时段）',
  '禁止使用': '当前时段禁止使用校园网（夜间断网/宵禁时段）',
  '禁止上网': '当前时段禁止上网'
};

// 门户对「该 IP 会话已存在」的两种回应（英文原文 / 中文）。登录接口与 chkstatus 共用同一判定，
// 避免两处正则分叉导致其中一处把权威的在线证据当成失败并每秒重试。
const IP_ALREADY_ONLINE_RE = /(?:ip\s*has\s*been\s*online|该\s*IP\s*已经在线)/i;

// 连接状态机的全部取值（用于校验从 storage 恢复的值是否合法）
const CONN_STATES = ['unknown', 'online', 'offline', 'unreachable', 'unparseable'];

// 并发保护：防止定时器与手动点击同时发起登录，并互斥串行化
let running = false;
let activeAuthOp = null; // 'login' | 'logout' | 'content' | null
let logoutClaiming = false;    // doLogout 异步抢锁前过渡期，防止 autoLogin TOCTOU 抢跑
let authStateEpoch = 0;        // 注销/重置/状态重置纪元，防止陈旧 status 写回 onlineSince
let stateGen = 0;              // eventLogs / 状态落盘代数，防止 settingsChanged 用旧快照覆盖新日志
let contentLockTimer = null;
let contentLockToken = null;   // 内容脚本认证锁的持有令牌，释放时须校验
let contentLockGen = 0;        // 锁世代：获取 / 释放 / 到期都会推进，防止并发 restore 用旧快照复活已释放的锁

/**
 * 持久化内容脚本认证锁到 chrome.storage.session。
 *
 * MV3 的 SW 空闲约 30 秒会被回收，模块变量与 setTimeout 一起消失；若只靠内存，
 * SW 回收后另一个标签可以立刻抢锁，而旧标签可能还在提交认证，导致并发认证把
 * 刚建立的会话顶掉。session storage 跨 SW 重启保留（浏览器重启才清空），
 * 配合 wall-clock expiresAt 可在新 SW 实例中恢复互斥。
 */
function persistContentLock(token, expiresAt) {
  const session = chrome.storage && chrome.storage.session;
  if (!session || typeof session.set !== 'function') return Promise.resolve();
  try {
    return Promise.resolve(session.set({ [CONTENT_LOCK_KEY]: { token: token, expiresAt: expiresAt } }))
      .catch(() => {});
  } catch (e) {
    return Promise.resolve();
  }
}

function clearPersistedContentLock() {
  const session = chrome.storage && chrome.storage.session;
  if (!session || typeof session.remove !== 'function') return Promise.resolve();
  try {
    return Promise.resolve(session.remove(CONTENT_LOCK_KEY)).catch(() => {});
  } catch (e) {
    return Promise.resolve();
  }
}

/** 安排租期到期释放；ttlMs 为剩余毫秒（可为 0） */
function scheduleContentLockRelease(token, ttlMs) {
  if (contentLockTimer) clearTimeout(contentLockTimer);
  contentLockTimer = setTimeout(() => {
    if (activeAuthOp === 'content' && contentLockToken === token) {
      contentLockGen += 1;
      activeAuthOp = null;
      running = false;
      contentLockToken = null;
      contentLockTimer = null;
      void clearPersistedContentLock();
    }
  }, Math.max(0, ttlMs));
}

/** 从 session storage 恢复尚未过期的内容脚本锁到内存（SW 冷启动后调用） */
async function restoreContentLock() {
  if (activeAuthOp === 'content' && contentLockToken) return true;
  // 内存里已有其它认证操作（登录 / 注销）在持锁：绝不能被恢复出来的内容锁覆盖。
  if (activeAuthOp) return false;
  const session = chrome.storage && chrome.storage.session;
  if (!session || typeof session.get !== 'function') return false;
  const gen = contentLockGen;
  try {
    const data = await session.get(CONTENT_LOCK_KEY);
    // await 期间锁可能已被获取 / 释放 / 到期，或有别的操作接管了认证通道：
    // 此时读到的是旧快照，一律作废，以当前内存状态为准。
    if (gen !== contentLockGen || activeAuthOp) {
      return activeAuthOp === 'content' && !!contentLockToken;
    }
    const lock = data && data[CONTENT_LOCK_KEY];
    if (!lock || !lock.token || !Number.isFinite(Number(lock.expiresAt))) {
      if (lock) await clearPersistedContentLock();
      return false;
    }
    const remaining = Number(lock.expiresAt) - Date.now();
    if (remaining <= 0) {
      await clearPersistedContentLock();
      return false;
    }
    contentLockGen += 1;
    activeAuthOp = 'content';
    running = true;
    contentLockToken = lock.token;
    scheduleContentLockRelease(lock.token, remaining);
    return true;
  } catch (e) {
    return false;
  }
}

// 连接状态机与退避计数（详见 updateConnState 注释）
let connState = 'unknown';
let unreachableStreak = 0;
// 本地记录的本次会话连通起始毫秒时间戳（自愈与准确统计当前在线时长）
let onlineSince = null;

// 已落盘的 streak 值，用于避免重复写入 storage
let lastPersistedStreak = -1;

// 当前闹钟周期（分钟），用于判断是否需要重建定时器
let lastAlarmPeriod = null;
// 上次真正向浏览器请求过的闹钟周期（分钟）。用于区分「浏览器把 <30 秒周期夹紧」
// 与「用户主动改了周期」—— 两者在浏览器回报的实际周期上可能完全一样。
// 落盘到 storage.alarmRequestedPeriod，SW 重启后由 hydrateState 恢复。
let lastRequestedAlarmPeriod = null;
// 浏览器夹紧周期只在打包发布后出现，提示一次即可（避免每次唤醒都刷日志）
let clampWarned = false;

// 运行态恢复的共享 Promise（见 hydrateState）。缓存 Promise 而非布尔标志，
// 是为了让并发调用者等待同一次恢复完成：布尔标志在 await 之前就被置位，
// 第二个调用者会误以为恢复已完成，拿到仍是空的 eventLogs / pingHistory。
let hydrationPromise = null;

// ---------------------------------------------------------------------------
// 小工具
// ---------------------------------------------------------------------------

/** 生成随机数，用于 v 参数破缓存 */
function rand() {
  return String(Math.floor(Math.random() * 9000000) + 1000000);
}

/** 当前时间的可读字符串 */
function nowText() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return (
    d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' +
    p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds())
  );
}

/** 从网关原始响应中提取有效在线秒数 (优先 actt，回退 oltime；过滤 4294967295 哨兵值) */
function parseGatewayDurationSec(raw) {
  if (!raw) return 0;
  for (const k of ['actt', 'oltime']) {
    const n = parseInt(raw[k], 10);
    if (Number.isFinite(n) && n > 0 && n < 90 * 86400) return n;
  }
  return 0;
}

/**
 * 推算本次会话的开始时间戳。
 *
 * 优先用网关给出的活跃秒数（actt / oltime），其次用门户的 stime，
 * 两者都不可用时才退回「此刻」。
 *
 * stime 的有效性判定不能要求「必须和今天是同一天」：校园网允许跨夜在线，
 * 23:50 上线、00:10 查看是完全正常的会话，旧实现用「日期字符串必须相等」
 * 的比较会把它判为过期残留，
 * 把 onlineSince 重置成 Date.now() —— 会话时长归零，且该值会落盘、
 * 整个会话期间不再重算（if (!onlineSince) 保护），UI 因此一直显示 0。
 *
 * 这里与 common.js 的 resolveSessionDuration 对齐，改用「16 小时」阈值：
 * 只要 stime 有效、不是未来时间、且距今不超过 16 小时就采信，
 * 跨夜会话正常显示，几天前的残留日期仍会被挡掉。
 */
function deriveOnlineSince(raw) {
  const gwSec = parseGatewayDurationSec(raw);
  if (gwSec > 0) return Date.now() - gwSec * 1000;
  const now = Date.now();
  const MAX_STIME_AGE_MS = 16 * 3600 * 1000;
  if (raw && raw.stime) {
    const ms = new Date(String(raw.stime).replace(/-/g, '/')).getTime();
    if (Number.isFinite(ms) && ms <= now && (now - ms) <= MAX_STIME_AGE_MS) return ms;
  }
  return now;
}

/** 账号脱敏（日志与调试安全防窥） */
function maskAccount(acc) {
  if (!acc || typeof acc !== 'string') return '';
  const t = acc.trim();
  if (t.length <= 4) return '****';
  if (t.length <= 7) return t.slice(0, 2) + '****' + t.slice(-2);
  return t.slice(0, 3) + '****' + t.slice(-4);
}

/** 从 JSONP 文本中提取 JSON 对象并解析；仅接受完整 JSONP 包装格式，拒绝内嵌 HTML 脚本片段 */
function parseJsonp(text) {
  if (!text) return null;
  if (typeof text !== 'string') text = String(text);
  const trimmed = text.trim();
  if (!trimmed || trimmed.charAt(0) === '<') return null;
  const m = trimmed.match(/^(?:[a-zA-Z_$][\w$.]*\s*)?\(\s*(\{[\s\S]*\})\s*\)\s*;?\s*$/);
  if (!m) return null;
  try {
    return JSON.parse(m[1]);
  } catch (e) {
    return null;
  }
}

/**
 * 校验响应确实是门户的 JSONP，而不是被强制门户拦截后返回的 HTML。
 * 不通过则抛异常，由调用方转成 unparseable 状态。
 */
function validateContentType(text) {
  const t = String(text || '').trim();
  if (!t) throw new Error('门户返回空内容');
  const head = t.slice(0, 200).toLowerCase();
  if (head.startsWith('<!doctype') || head.startsWith('<html') || head.indexOf('<head') !== -1 ||
      head.indexOf('<body') !== -1 || head.indexOf('<?xml') !== -1) {
    throw new Error('门户返回 HTML 页面而非认证数据');
  }
  return true;
}

const DECODER_CACHE = {};
/**
 * 取（并缓存）TextDecoder 实例。
 *
 * 用 `key in DECODER_CACHE` 而非 `!DECODER_CACHE[key]` 判断是否已缓存：
 * 构造失败时写入的是 null，用真值判断会把它当成「未缓存」而每次调用都重新
 * 尝试构造（无效编码会被反复 new + try/catch），既浪费也掩盖了缓存意图。
 */
function getDecoder(enc, fatal) {
  const key = `${enc}-${!!fatal}`;
  if (key in DECODER_CACHE) return DECODER_CACHE[key];
  if (typeof TextDecoder === 'undefined') return null;
  try {
    DECODER_CACHE[key] = new TextDecoder(enc, { fatal: !!fatal });
  } catch (e) {
    DECODER_CACHE[key] = null;
  }
  return DECODER_CACHE[key];
}

/** 归一化编码名：统一小写并折叠常见 UTF-8 / GBK 别名 */
function normalizeEnc(enc) {
  const e = String(enc || '').toLowerCase().trim();
  switch (e) {
    case 'utf8':
    case 'unicode-1-1-utf-8':
      return 'utf-8';
    case 'cp936':
    case 'windows-936':
    case 'ms936':
    case 'x-gbk':
    case 'gb_2312':
    case 'gb_2312-80':
    case 'csgb2312':
    case 'chinese':
    case 'iso-ir-58':
    case 'csiso58gb231280':
      return 'gbk';
    default:
      return e;
  }
}

/**
 * 解码门户响应字节，返回文本。
 *
 * 为什么不能只信响应头声明：门户 / 网关 / 透明代理都可能把 UTF-8 内容错标成
 * `charset=gbk`。而 GBK 几乎不会解码失败（任意字节序列都能「成功」解出字符），
 * 于是错标时会静默产出「鐧诲綍鎴愬姛」这类乱码 —— 既不抛错，`fatal:true` 也拦不住。
 * 后果是门户返回的中文错误提示（msga）变成乱码，按中文关键字匹配的判定
 * （宵禁、密码错误等）随之失效。
 *
 * 判定依据（结构化，不依赖乱码启发式）：GBK 双字节区（首字节 0x81-0xFE、
 * 次字节 0x40-0xFE）与 UTF-8 双字节区（首字节 0xC2-0xDF、次字节 0x80-0xBF）
 * 存在一定交集（约 18% 常用字如「系统忙」「郑伟」会碰撞到 U+0080..U+07FF），
 * 但真实 GBK 中文很难碰撞到 UTF-8 的 3 字节中日韩/全角区；反之 UTF-8 中文
 * 被当作 GBK 总能解出乱码。故：字节为合法 UTF-8 且含非 ASCII 时，若声明并非
 * GBK 系（gbk/gb2312/gb18030），或解出文本含中日韩/全角字符，则优先按 UTF-8；
 * 否则走「声明优先」的回退链。
 *
 * @param {Uint8Array} bytes 原始字节
 * @param {string} declaredCharset 响应头声明的 charset（可为空）
 */
function decodePortalBytes(bytes, declaredCharset) {
  const declared = normalizeEnc(declaredCharset);
  const hasNonAscii = bytes.some((b) => b > 0x7f);

  // 1) 结构校验：是否为合法 UTF-8（fatal 遇到非法序列立即抛错）
  let utf8Text = null;
  if (hasNonAscii) {
    const dec = getDecoder('utf-8', true);
    if (dec) {
      try {
        utf8Text = dec.decode(bytes);
      } catch (e) {
        utf8Text = null;   // 不是合法 UTF-8：说明多半是真正的 GBK 字节
      }
    }
  }

  // 2) 合法 UTF-8 + 含非 ASCII：仅在非 GBK 系声明，或解出结果含中日韩/全角字符时
  //    优先按 UTF-8 解，覆盖「声明缺失」与「中文错标 gbk」场景，同时避免把
  //    「系统忙」「郑伟」等恰好合法的 2 字节 GBK 误判成 UTF-8 拉丁/希腊字符。
  const isGbkDeclared = declared === 'gbk' || declared === 'gb2312' || declared === 'gb18030';
  if (utf8Text !== null && (!isGbkDeclared || /[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]/.test(utf8Text))) {
    return utf8Text;
  }

  // 3) 其余情况遵循声明，再按 gbk -> gb18030 -> utf-8 回退
  const candidates = [];
  const pushEnc = (enc) => {
    const k = normalizeEnc(enc);
    if (k && candidates.indexOf(k) === -1) candidates.push(k);
  };
  if (declared) pushEnc(declared);
  pushEnc('gbk');
  pushEnc('gb18030');
  pushEnc('utf-8');

  for (const enc of candidates) {
    try {
      const dec = getDecoder(enc, true);
      if (dec) return dec.decode(bytes);
    } catch (e) {
      // 该编码不可用，或字节序列在它下面非法 -> 换下一个
    }
  }
  const fallback = getDecoder('utf-8', false);
  return fallback ? fallback.decode(bytes) : new TextDecoder().decode(bytes);
}

/**
 * 带超时的 fetch，返回文本。
 *
 * 为什么不能直接用 resp.text()：它**一律按 UTF-8** 解码、忽略响应头声明 ——
 * 门户实测声明 `charset=gbk`（chkstatus 为 application/javascript; charset=gbk），
 * 中文（如 msga 错误原因）会变成 U+FFFD 乱码，按中文关键字匹配的判定随之失效；
 * result/flow 等 ASCII 字段虽不受影响，但既然拿到了原始字节就应按正确编码解出。
 *
 * 解码也不能只信声明本身（网关/代理可能把 UTF-8 错标成 gbk，GBK 几乎不会解码
 * 失败、错标时静默产出乱码），统一收敛到 decodePortalBytes：先按字节结构判定
 * 是否合法 UTF-8，再以声明优先的回退链解出。
 */
async function fetchText(url) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), NET_TIMEOUT_MS);
  try {
    const resp = await fetch(url, {
      method: 'GET',
      cache: 'no-store',
      credentials: 'omit',
      signal: ctrl.signal
    });
    const buf = await resp.arrayBuffer();
    const ct = String(resp.headers && resp.headers.get ? (resp.headers.get('content-type') || '') : '');
    const m = /charset\s*=\s*["']?([\w-]+)["']?/i.exec(ct);
    // 解码细节见 decodePortalBytes：不能只信声明的 charset（GBK 几乎不会解码失败，
    // 错标时会静默产出乱码）；先用「是否为合法 UTF-8」做结构化判定。
    return decodePortalBytes(new Uint8Array(buf), m ? m[1] : '');
  } finally {
    clearTimeout(timer);
  }
}

/** 读取设置（带默认值兜底） */
async function getSettings() {
  let stored = {};
  try {
    stored = await chrome.storage.local.get(null);
  } catch (e) {
    stored = {};
  }
  if (!stored || typeof stored !== 'object') stored = {};
  const parsedOnlineSince = stored.onlineSince != null ? Number(stored.onlineSince) : NaN;
  const parsedAlarmRequestedPeriod = stored.alarmRequestedPeriod != null
    ? Number(stored.alarmRequestedPeriod)
    : NaN;
  const s = {
    account: typeof stored.account === 'string' && stored.account ? stored.account : DEFAULT_SETTINGS.account,
    password: typeof stored.password === 'string' && stored.password ? stored.password : DEFAULT_SETTINGS.password,
    // isp 只接受 1-4：storage 可能被手改、旧版本残留或恶意导入注入任意字符串。
    // content.js 早期版本曾把它拼进 CSS 选择器（现已改为线性匹配），但后台同样
    // 应做归一化，避免非法 R3 参数被直接发给门户、造成防御纵深不一致。
    isp: (stored.isp && /^[1-4]$/.test(String(stored.isp))) ? String(stored.isp) : DEFAULT_SETTINGS.isp,
    intervalMin: clampInterval(stored.intervalMin),
    offlineIntervalMin: clampInterval(
      stored.offlineIntervalMin === undefined ? DEFAULT_SETTINGS.offlineIntervalMin : stored.offlineIntervalMin),
    adaptive: stored.adaptive === undefined ? DEFAULT_SETTINGS.adaptive : !!stored.adaptive,
    autoOnStartup: stored.autoOnStartup === undefined ? DEFAULT_SETTINGS.autoOnStartup : !!stored.autoOnStartup,
    contentAutoFill: stored.contentAutoFill === undefined ? DEFAULT_SETTINGS.contentAutoFill : !!stored.contentAutoFill,
    instantTrigger: stored.instantTrigger === undefined ? DEFAULT_SETTINGS.instantTrigger : !!stored.instantTrigger,
    // 用户手动注销后为 true：暂停一切自动登录，直到用户重新点「立即登录」
    manualLogout: stored.manualLogout === undefined ? DEFAULT_SETTINGS.manualLogout : !!stored.manualLogout,
    // 注销发出后若门户仍返回在线，标记为「注销后残留会话」，防止下一轮巡检误判为用户自行重登而解除暂停
    logoutResidualOnline: !!stored.logoutResidualOnline,
    // 上次登录因凭据类错误（密码错/账号不存在等）失败 -> 降频重试，不再每秒打门户
    authError: stored.authError === undefined ? DEFAULT_SETTINGS.authError : !!stored.authError,
    // 连续探测失败次数，用于指数退避（区分「不在校园网内」与「确认掉线」）
    unreachableStreak: Math.max(0, parseInt(stored.unreachableStreak, 10) || 0),
    // 上次的连接状态，便于 SW 重启后退避不归零
    connState: CONN_STATES.indexOf(stored.connState) !== -1 ? stored.connState : 'unknown',
    initialized: !!stored.initialized,
    onlineSince: Number.isFinite(parsedOnlineSince) && parsedOnlineSince > 0 ? parsedOnlineSince : null,
    // 上次真正请求过的闹钟周期，用于区分「浏览器夹紧」与「用户改了周期」
    alarmRequestedPeriod: Number.isFinite(parsedAlarmRequestedPeriod) && parsedAlarmRequestedPeriod > 0
      ? parsedAlarmRequestedPeriod
      : null,
    pingHistory: Array.isArray(stored.pingHistory) ? stored.pingHistory : [],
    // 只保留对象条目：storage 可能被手改 / 旧版本残留 / 其他扩展写入 null 等垃圾元素。
    // 这里不过滤的话，垃圾会被原样写回磁盘，且 UI 消费端（时间线 / 诊断报告）
    // 直接读取条目字段时会抛 TypeError。
    eventLogs: Array.isArray(stored.eventLogs)
      ? stored.eventLogs.filter((e) => e && typeof e === 'object' && !Array.isArray(e))
      : []
  };
  return s;
}

/** 写入运行态字段（manualLogout / unreachableStreak / connState / onlineSince） */
async function setState(patch) {
  try {
    await chrome.storage.local.set(patch);
    return true;
  } catch (e) {
    // 返回 false 让关键路径（如清空日志）能够如实告知失败，而不是假装成功。
    return false;
  }
}

/**
 * 从 storage 恢复运行态。MV3 的 Service Worker 随时会被回收，模块级变量
 * （connState / unreachableStreak / onlineSince）每次唤醒都归零；不恢复的话退避计数会被不断
 * 清零、闹钟退回基础间隔，指数退避就形同虚设。只在首次唤醒时恢复一次。
 */
function hydrateState() {
  if (hydrationPromise) return hydrationPromise;
  hydrationPromise = (async () => {
    try {
      const s = await getSettings();
      if (connState === 'unknown') connState = s.connState;
      unreachableStreak = Math.max(unreachableStreak, s.unreachableStreak);
      lastPersistedStreak = s.unreachableStreak;
      if (s.onlineSince) onlineSince = s.onlineSince;
      // 恢复「上次请求过的闹钟周期」：SW 重启后模块变量归零，若不恢复，
      // 冷启动会误判「周期变了」而重建闹钟（夹紧场景下等于每次唤醒都重建）。
      if (lastRequestedAlarmPeriod === null && s.alarmRequestedPeriod !== null) {
        lastRequestedAlarmPeriod = s.alarmRequestedPeriod;
      }
      if (Array.isArray(s.pingHistory) && s.pingHistory.length && !pingHistory.length) {
        s.pingHistory.slice(-MAX_PING_HISTORY).forEach((v) => {
          if (typeof v === 'number' && Number.isFinite(v)) pingHistory.push(v);
        });
      }
      if (Array.isArray(s.eventLogs) && s.eventLogs.length && !eventLogs.length) {
        eventLogs = s.eventLogs.slice(0, MAX_EVENT_LOGS);
      }
    } catch (e) {
      // 忽略，按默认值继续
    }
  })();
  return hydrationPromise;
}

function clampInterval(v) {
  // 用 parseFloat 以支持 0.5 分钟（30 秒）
  let n = parseFloat(v);
  if (!Number.isFinite(n)) n = DEFAULT_INTERVAL_MIN;
  if (n < MIN_INTERVAL_MIN) n = MIN_INTERVAL_MIN;
  if (n > MAX_INTERVAL_MIN) n = MAX_INTERVAL_MIN;
  return n;
}

/** 把分钟数显示成人话：1/60 -> "1 秒"，0.5 -> "30 秒"，1 -> "1 分钟" */
function formatInterval(min) {
  if (min < 1) return Math.round(min * 60) + ' 秒';
  const cleanMin = Number.isInteger(min) ? min : Number(min.toFixed(2));
  return cleanMin + ' 分钟';
}

function safeBadgeCall(p) {
  if (p && typeof p.catch === 'function') {
    p.catch(() => {});
  }
}

/** 更新浏览器工具栏图标角标 (Action Badge) */
function updateActionBadge(online, text) {
  try {
    if (!chrome.action || !chrome.action.setBadgeText) return;
    if (text !== undefined) {
      safeBadgeCall(chrome.action.setBadgeText({ text: text }));
      if (chrome.action.setBadgeBackgroundColor) {
        safeBadgeCall(chrome.action.setBadgeBackgroundColor({ color: '#3b82f6' }));
      }
      return;
    }
    if (online) {
      safeBadgeCall(chrome.action.setBadgeText({ text: '' }));
    } else {
      safeBadgeCall(chrome.action.setBadgeText({ text: '!' }));
      if (chrome.action.setBadgeBackgroundColor) {
        safeBadgeCall(chrome.action.setBadgeBackgroundColor({ color: '#ef4444' }));
      }
    }
  } catch (e) {
    // 忽略异常
  }
}

const MAX_EVENT_LOGS = 15;
let eventLogs = [];
// eventLogs / lastResult / pingHistory 的写入必须串行：否则 settingsChanged 或
// clearLogs 可能在 saveResult 的 set 尚未落盘时读到旧快照，把刚写入/清空的
// 日志覆盖回去（低概率，只影响诊断时间轴，但会让日志看起来"复活"）。
let logWriteChain = Promise.resolve();

function enqueueLogWrite(task) {
  const run = logWriteChain.then(task, task);
  logWriteChain = run.catch(() => {});
  return run;
}

/** 把结果写入 storage（popup / options 直接读这里，并维护去重事件时间轴日志） */
async function saveResult(result, trigger) {
  // 所有写日志的入口统一先恢复运行态。MV3 的 SW 随时被回收，冷启动后第一个消息
  // 若直接是 logout / contentResult（在 onStartup、status 之前到达），模块级
  // eventLogs 仍是空数组，直接 set 会把磁盘上的历史日志整段覆盖成 1 条。
  await hydrateState();
  try {
    await enqueueLogWrite(async () => {
      stateGen += 1;
      const safeResult = result && typeof result === 'object'
        ? Object.assign({}, result, result.message !== undefined ? { message: redactCredentials(result.message) } : {})
        : result;
      if (safeResult && safeResult.message) {
        const entry = {
          time: safeResult.time || nowText(),
          message: safeResult.message,
          ok: !!safeResult.ok,
          online: !!safeResult.online,
          pending: !!(safeResult.pending || safeResult.state === 'submitted'),
          from: String(trigger || safeResult.from || '后台巡检'),
          count: 1
        };
        const head = eventLogs[0];
        if (head && head.message === entry.message && head.ok === entry.ok && head.online === entry.online && !!head.pending === !!entry.pending) {
          head.time = entry.time;
          head.from = entry.from;
          head.count = (Number(head.count) || 1) + 1;
        } else {
          eventLogs.unshift(entry);
          if (eventLogs.length > MAX_EVENT_LOGS) {
            eventLogs = eventLogs.slice(0, MAX_EVENT_LOGS);
          }
        }
      }
      // 心跳历史与结果同批落盘：掉线时 1 秒巡检节奏下，若 recordPingHistory 每次
      // 单独 setState，会多出约每秒 1 次写盘；合并后不增加额外 I/O。
      await chrome.storage.local.set({
        lastResult: safeResult,
        eventLogs: eventLogs,
        pingHistory: getPingHistory()
      });
      updateActionBadge(safeResult && safeResult.online);
    });
  } catch (e) {
    // 忽略
  }
}

function ok(message, online) {
  return { ok: true, online: !!online, message: redactCredentials(message), time: nowText() };
}

//
// 凭证脱敏：异常消息是外部/引擎产出的自由文本，可能意外带回完整请求 URL。
// 登录请求本身是 GET + 查询参数（upass=<密码>），一旦 URL 出现在 message 里，
// 密码就会随 lastResult / eventLogs 写进 storage，并渲染到弹窗、事件时间轴
// 与「复制诊断报告」中 —— 这是最难察觉的一类泄漏（不报错、界面看起来正常）。
//
// 实测 Chrome 的网络错误消息通常只是 "Failed to fetch"，规范也未规定其内容
// （浏览器相关），所以这不是已确认的泄漏路径；但 e.message 属于不可控外部输入，
// 在把它写进用户可见结果前做一次确定性擦除，是成本极低、无副作用的纵深防御。
//
const URL_CREDENTIAL_RE = /((?:DDDDD|upass|password|passwd|pwd|account)=)([^&\s"']*)/gi;

/**
 * 擦除文本中的账号/密码查询参数值。用于任何将要落盘或展示的外部文本。
 * @param {*} text 任意值（非字符串会被 String 化，null/undefined 返回 ''）
 * @returns {string} 已擦除敏感值的文本
 */
function redactCredentials(text) {
  if (text === null || text === undefined) return '';
  return String(text).replace(URL_CREDENTIAL_RE, (m, p1) => p1 + '***');
}

function fail(message, online) {
  return { ok: false, online: !!online, message: redactCredentials(message), time: nowText() };
}

// ---------------------------------------------------------------------------
// 门户交互
// ---------------------------------------------------------------------------

/**
 * 查询在线状态。
 * reachable=false 门户连不上；unparseable=true 通了但拿不到门户数据
 * ——典型场景是酒店 / 机场的强制门户把任意请求都拦成自家登录页，
 * 这种情况重试再多次也不会成功，必须走退避而非 1 秒高频重试。
 */
const MAX_PING_HISTORY = 12;
const pingHistory = [];

function recordPingHistory(ms) {
  if (typeof ms === 'number' && Number.isFinite(ms)) {
    pingHistory.push(ms);
    if (pingHistory.length > MAX_PING_HISTORY) {
      pingHistory.shift();
    }
    // 只更新内存。落盘由 saveResult() 随巡检结果同批完成（见其 set 调用），
    // status 消息则通过 checkStatus() 的返回值直接把历史带给 popup / options。
    // 这样避免了每次探测单独写一次 storage。
  }
}

function getPingHistory() {
  return pingHistory.slice();
}

async function checkStatus() {
  // 探测会写入心跳历史，必须先恢复运行态，否则冷启动首条消息（如 logout）会让
  // pingHistory 先被塞进一条新值，hydrateState 的 !pingHistory.length 判断失效，
  // 磁盘上的历史心跳就被跳过恢复、随后又被写回覆盖。
  await hydrateState();
  const url = URL_CHKSTATUS + '?callback=dr1001&v=' + rand() + '&lang=zh&jsVersion=' + JS_VERSION;
  const t0 = Date.now();
  let text;
  try {
    text = await fetchText(url);
  } catch (e) {
    recordPingHistory(-1);
    return { reachable: false, online: false, raw: null, pingMs: -1, pingHistory: getPingHistory(), message: '网络连接失败，请检查 Wi-Fi 或网线' };
  }
  const pingMs = Date.now() - t0;
  recordPingHistory(pingMs);

  let bad = null;
  try {
    validateContentType(text);   // HTML 响应说明这压根不是门户接口
  } catch (e) {
    bad = '门户返回的是网页而非认证数据（可能处于酒店/机场等强制登录网络）';
  }
  const data = bad ? null : parseJsonp(text);
  if (!data) {
    return {
      reachable: true, online: false, unparseable: true, raw: null, pingMs, pingHistory: getPingHistory(),
      message: bad || '门户返回数据无法解析（可能认证页已变更）'
    };
  }
  // 「该 IP 已经在线」是门户对 chkstatus 的一种正常回应（部分 AC 在会话已建立时
  // 返回 result=0 + msga，而不是 result=1）。它是权威的在线证据，必须识别，
  // 否则登录接口返回该提示后，二次验证会把它改判成失败并每秒重试。
  const statusReason = [data.msga, data.msg]
    .filter((v) => v != null && String(v).trim() !== '')
    .join(' ');
  const online = Number(data.result) === 1 ||
    IP_ALREADY_ONLINE_RE.test(statusReason);
  return { reachable: true, online: online, raw: data, pingMs: pingMs, pingHistory: getPingHistory(),
           message: online ? '当前已在线' : '当前未登录' };
}

/** 把门户返回的失败原因翻译成中文 */
function friendlyError(data) {
  const raw = [];
  if (data && data.msga) raw.push(String(data.msga));
  if (data && data.msg) raw.push(String(data.msg));
  const joined = raw.join(' ').trim();
  const key = joined.toLowerCase();
  if (key) {
    // 宵禁 / 夜间断网判断。
    // 注意：这里**不需要**乱码签名（U+02B1 / U+03BD 等）分支 —— 那曾是
    // decodePortalBytes 之前的临时兜底，用于识别被容错 UTF-8 误解码的 GBK 文案。
    // 现在解码按「字节是否为合法 UTF-8」结构化判定，多字中文短语都能精确还原
    // （实测 gbk/gb2312/无声明/utf-8 四种声明下均正确），乱码已不可能到达此处；
    // 反过来，保留签名匹配会误伤本就含有这些字符的正常文案。
    if (
      key.indexOf('本时段禁止使用') !== -1 ||
      key.indexOf('禁止使用') !== -1 ||
      key.indexOf('时段') !== -1 ||
      key.indexOf('禁止上网') !== -1
    ) {
      return '当前时段禁止使用校园网（夜间断网/宵禁时段）';
    }
    for (const k of Object.keys(ERROR_MAP)) {
      if (key.indexOf(k) !== -1) return ERROR_MAP[k];
    }
  }
  return joined ? '登录失败：' + joined : '登录失败：账号或密码错误';
}

/**
 * 判断登录失败是否属于「重试也没用」的凭据类错误（密码错、账号不存在、被锁、欠费等）。
 * 这类错误按 1 秒间隔无限重试毫无意义 —— 每天会产生上万次注定失败的认证请求，
 * 门户侧还可能触发「该账号已在别处登录」等副作用。
 * 命中即停止重试，改由常规间隔等待用户改好凭据。
 */
function isPermanentAuthError(msg) {
  const m = String(msg || '');
  // 'password error' / 'out of service' / 'supplicant version too low' 都是门户的原始
  // ascii 原因（见 ERROR_MAP），不含中文关键词也不含 errorN 形式，必须显式列出 ——
  // 漏掉会让这些「重试无用」的错误退化成每秒重试（停机状态下每天上万次无效认证）。
  // 「禁止使用」/「时段」代表校园网夜间断网/宵禁策略，重试无用，必须降频。
  // （此处原有 \u02b1...\u03bd 乱码签名匹配，随 decodePortalBytes 的结构化解码一并移除：
  //  多字中文短语已不会被误解码，该分支不可达。）
  return /密码|账号不存在|账号格式|被锁定|锁定|欠费|停机|已在别处|禁止使用|禁止上网|时段|password error|userid error|out of service|supplicant version too low/i.test(m) ||
    /error[1-6]/i.test(m);
}

/** 执行登录，返回统一结果对象。返回值的 permanent=true 表示凭据类错误、不应再高频重试。 */
async function doLogin(settings) {
  const acct = String(settings.account || '').trim();
  const pwd = String(settings.password || '');

  if (!acct) return fail('未填写账号，请先在设置页填写', false);
  if (!pwd) return fail('未填写密码，请先在设置页填写', false);

  const url =
    URL_LOGIN + '?callback=dr1002' +
    '&DDDDD=' + encodeURIComponent(acct) +
    '&upass=' + encodeURIComponent(pwd) +
    '&0MKKey=123456' +
    '&R1=0' +
    '&R2=' +
    '&R3=' + encodeURIComponent(settings.isp || '1') +
    '&R6=0' +
    '&para=00' +
    '&v6ip=' +
    '&terminal_type=1' +
    '&lang=zh-cn' +
    '&jsVersion=' + JS_VERSION;

  let text;
  try {
    text = await fetchText(url);
  } catch (e) {
    return fail('网络连接失败，请检查 Wi-Fi 或网线', false);
  }

  const data = parseJsonp(text);
  if (!data) {
    // 非结构化响应：只认明确的成功标记（纯文本 "ok"、Dr.COMWebLoginID_3 成功结果页、
    // "认证成功" 字样）。
    // 绝不能退回宽松的 /ok/ 子串匹配 —— 错误页里的 "network"/"token" 都含 "ok"，
    // 宽松匹配会把任意失败页误判成登录成功，且这一假成功还可能被二次验证坐实。
    // 成功标记必须先于 validateContentType 检查：成功结果页本身就是 HTML。
    const t = String(text || '');
    if (/^\s*ok[\s;]*$/i.test(t) || t.indexOf('Dr.COMWebLoginID_3') !== -1 || t.indexOf('认证成功') !== -1) {
      return ok('登录成功', true);
    }
    // 剩余内容若形似 HTML，多为强制门户 / 运营商错误页，明确按失败处理
    try {
      validateContentType(text);
    } catch (e) {
      return fail('门户返回的是网页而非认证数据（可能处于强制登录网络）', false);
    }
    return fail('门户返回数据无法解析（可能认证页已变更）', false);
  }

  const code = String(data.result);
  if (code === '1' || code.toLowerCase() === 'ok') {
    return ok('登录成功', true);
  }
  const portalReason = [data.msga, data.msg]
    .filter((v) => v != null && String(v).trim() !== '')
    .join(' ')
    .trim();
  // 「该 IP 已经在线」不是错误：门户在说这个 IP 的会话是好的（常见于多设备/重复提交）。
  // 若当成失败，就会每秒重试一个「本来就成功」的请求。
  // 更不能计入 authError 降频 —— 用户凭据没问题。
  if (IP_ALREADY_ONLINE_RE.test(portalReason)) {
    return ok('该 IP 已经在线，无需重复登录', true);
  }
  // 判定「凭据类错误」必须只看**门户自己给出的原因**，不能看我们拼出来的提示文案。
  // 原因：friendlyError 在门户没给 msga/msg 时会兜底成「登录失败：账号或密码错误」，
  // 其中的「密码」二字会命中 isPermanentAuthError —— 于是把「门户没说明原因」
  // 误判为「密码错误」，抢修间隔被从 1 秒降到 10 秒，核心的秒级重连承诺失效。
  // 门户沉默时原因未知（可能是 AC 过载等瞬时故障），此时必须保持 1 秒快速重试。
  const msg = friendlyError(data);
  const r = fail(msg, false);
  r.permanent = !!portalReason && isPermanentAuthError(portalReason);   // 仅门户明说才算凭据类错误
  return r;
}

/**
 * 注销下线。
 * 先从 chkstatus 取出 wlan_user_ip / mac / ac_ip，再请求注销接口。
 *
 * 重要：注销成功后必须置上 manualLogout 抑制标志。否则下一次后台巡检
 * （掉线间隔默认 1 秒）会立刻把用户重新认证上网，「注销」形同虚设。
 */
// 注销去重：doLogout() 与 autoLogin 里「登录在途时用户点了注销」的补发路径
// 可能同时触发注销。若各发一条完整序列，会重复请求门户。
// 统一由此执行器去重：在途复用同一 Promise；刚完成的结果仅在 3 秒窗口内、
// 且 authStateEpoch 未变化时复用（登录/注销/重置会让旧结果立即失效）。
let logoutInFlight = null;
let doLogoutInFlight = null;
let lastLogoutResult = null;
let lastLogoutAttemptResult = null;
let logoutAttemptSeq = 0;
let lastLogoutAt = 0;
// 注销结果只在「认证状态未变化」的短窗口内可复用。注销/手动登录/设置重置
// 都会推进 authStateEpoch；若只按时间窗复用，用户注销→3 秒内重新登录→再注销
// 会拿到上一次的旧结果，界面提示成功但实际没有发出任何注销请求。
let lastLogoutEpoch = null;
const LOGOUT_DEDUP_MS = 3000;

/** 是否存在可复用的注销结果（时间窗 + 认证状态纪元都必须匹配） */
function hasReusableLogoutResult() {
  return !!lastLogoutResult &&
    lastLogoutEpoch === authStateEpoch &&
    Date.now() - lastLogoutAt < LOGOUT_DEDUP_MS;
}

function runLogoutOnce(opts) {
  if (logoutInFlight) return logoutInFlight;
  if (hasReusableLogoutResult()) {
    return Promise.resolve(lastLogoutResult);
  }
  logoutAttemptSeq += 1;
  logoutInFlight = _doLogoutInternal(opts).then((res) => {
    lastLogoutAttemptResult = res;
    if (!res || !res._earlyAbort) {
      lastLogoutResult = res;
      lastLogoutAt = Date.now();
      lastLogoutEpoch = authStateEpoch;
    }
    return res;
  }).finally(() => {
    logoutInFlight = null;
  });
  return logoutInFlight;
}

async function doLogout() {
  // 已有注销在途（多为 autoLogin 因 manualLogout 补发的那一次）：直接复用结果，
  // 不再发第二条序列，也不回滚 manualLogout。
  if (logoutInFlight) {
    return logoutInFlight;
  }
  if (doLogoutInFlight) {
    return doLogoutInFlight;
  }

  logoutClaiming = true;
  doLogoutInFlight = (async () => {
    // 必须在第一个 await（特别是 setState({ manualLogout: true })）之前快照注销序号：
    // 否则在 await setState 期间，在途的 autoLogin 就可能读到 manualLogout=true 并立刻
    // 调起 runLogoutOnce() 推进 logoutAttemptSeq，导致后续快照失真、重复执行注销。
    const attemptBeforeWait = logoutAttemptSeq;
    await hydrateState();
    // SW 冷启动后内存里没有 activeAuthOp，但 session storage 里可能还有页面标签持有的认证锁：
    // 必须先恢复，否则下面的「让出等待 / 占用者」分支全被跳过，会与页面登录并发。
    await restoreContentLock();
    const prevSettings = await getSettings();
    const prevManualLogout = !!prevSettings.manualLogout;

    // 用户明确注销：第一时间落盘 manualLogout=true，令在途的 autoLogin 主动让出
    authStateEpoch += 1;
    await setState({ manualLogout: true, unreachableStreak: 0 });
    unreachableStreak = 0;
    lastPersistedStreak = 0;

    // 若当前有登录认证在进行中，等待登录检测到 manualLogout 后主动让出退出（最多等待 3 秒）
    if (activeAuthOp) {
      const t0 = Date.now();
      while (activeAuthOp && activeAuthOp !== 'logout' && Date.now() - t0 < 3000) {
        await new Promise((r) => setTimeout(r, 50));
      }
    }

    // 等待期间 autoLogin 已经按 manualLogout 补发过一次注销（即使刚结束且 activeAuthOp 已释放，
    // 或因网络不可达走了 _earlyAbort 未写入缓存）：直接复用该次结果，绝不能再用
    // canRevertPause=true 重跑一遍把 manualLogout / logoutResidualOnline 回滚掉。
    if (logoutAttemptSeq !== attemptBeforeWait) {
      if (logoutInFlight) return logoutInFlight;
      if (lastLogoutAttemptResult) return lastLogoutAttemptResult;
    }

    if (activeAuthOp && activeAuthOp !== 'logout') {
      // 竞态下 autoLogin 可能已补发注销（还没等到锁释放）：此时绝不能回滚暂停标志，
      // 否则 UI 说「注销已跳过」、门户实际已注销，下一轮巡检又会把人静默登回。
      if (logoutInFlight) return logoutInFlight;
      if (hasReusableLogoutResult()) {
        return lastLogoutResult;
      }
      // 还没真正发出注销请求：会话可能仍在线（尤其占用者是 content 页面认证，
      // 它可能在 3 秒等待期后成功提交）。标记残留会话，避免下一轮巡检看到
      // paused + online + 无残留标记就误判为「用户自行重登」而静默恢复守护。
      await setState({ manualLogout: true, logoutResidualOnline: true });
      // 已落盘 manualLogout=true，立即把闹钟降回常规间隔（尤其当占用者是 content 时它不会调用 ensureAlarm）
      await ensureAlarm();
      return fail(`当前正在进行${activeAuthOp === 'content' ? '页面认证' : '网络操作'}，已暂停自动登录；该操作结束后不会自动重连`, false);
    }

    activeAuthOp = 'logout';
    running = true;
    try {
      return await runLogoutOnce({ canRevertPause: !prevManualLogout });
    } finally {
      activeAuthOp = null;
      running = false;
    }
  })().finally(() => {
    logoutClaiming = false;
    doLogoutInFlight = null;
  });

  return doLogoutInFlight;
}

async function _doLogoutInternal(opts) {
  const canRevertPause = !!(opts && opts.canRevertPause);
  const st = await checkStatus();
  if (!st.reachable) {
    if (canRevertPause) {
      authStateEpoch += 1;
      await setState({ manualLogout: false, logoutResidualOnline: false });
    } else {
      // 已处于暂停态且尚未发出注销请求：会话可能仍在线，先按「残留」处理，
      // 等下一次明确看到 offline 再清除，避免并发认证成功后被自动解除暂停。
      await setState({ manualLogout: true, logoutResidualOnline: true });
    }
    await updateConnState(st);
    const res = fail('网络连接失败，请检查 Wi-Fi 或网线', false);
    Object.defineProperty(res, '_earlyAbort', { value: true, enumerable: false });
    await saveResult(res, '手动注销');
    await applyCadence();
    return res;
  }
  if (st.unparseable) {
    // 门户返回的是 HTML 而非认证数据（如酒店/机场强制门户）：尚未发送注销请求，
    // 回滚此次抢先写入的暂停标记并同步连接状态与退避定时。
    if (canRevertPause) {
      authStateEpoch += 1;
      await setState({ manualLogout: false, logoutResidualOnline: false });
    } else {
      await setState({ manualLogout: true, logoutResidualOnline: true });
    }
    await updateConnState(st);
    const res = fail('门户返回的不是认证数据，无法执行注销（可能处于强制登录网络）', false);
    res.state = 'unknown';
    Object.defineProperty(res, '_earlyAbort', { value: true, enumerable: false });
    await saveResult(res, '手动注销');
    await applyCadence();
    return res;
  }
  const raw = st.raw || {};
  const ip = String([raw.v4ip, raw.ss5].find((v) => v && v !== '0.0.0.0') || '');
  const mac = String(raw.ss1 || '000000000000');
  const ac_ip = String(raw.ss6 || '');

  const p1 = new URLSearchParams({
    callback: 'dr' + (Math.floor(Math.random() * 9000) + 1000),
    v: rand(),
    lang: 'zh',
    login_method: '0',
    user_account: 'drcom',
    user_password: '123',
    ac_logout: '0',
    register_mode: '1',
    wlan_user_ip: ip,
    wlan_user_ipv6: '',
    wlan_vlan_id: '1',
    wlan_user_mac: mac,
    wlan_ac_ip: ac_ip,
    wlan_ac_name: '',
    jsVersion: JS_VERSION
  });

  // 用户明确发起注销：必须在向网关发请求前立即落盘 manualLogout=true，
  // 避免注销过程中（网络请求 + 600ms 延迟）后台定时器触发 autoLogin 看到掉线后把人静默登回。
  authStateEpoch += 1;
  await setState({ manualLogout: true, unreachableStreak: 0 });
  unreachableStreak = 0;
  lastPersistedStreak = 0;

  try {
    await fetchText(PORTAL_ORIGIN + '/drcom/logout?' + p1.toString());
  } catch (e) {}

  try {
    await fetchText(PORTAL_ORIGIN + ':801/eportal/?c=ACSetting&a=Logout&ver=1.0&url=drappal&' + p1.toString());
  } catch (e) {}

  await new Promise((r) => setTimeout(r, 600));
  const stAfter = await checkStatus();

  if (!stAfter.reachable) {
    // 网关不可达，无法确认是否下线（C11：区分确认离线与无法确认）
    onlineSince = null;
    authStateEpoch += 1;
    connState = 'unreachable';
    unreachableStreak = 0;
    lastPersistedStreak = 0;
    // 已发出注销但无法确认结果：保留「残留会话」标记，直到明确看到 offline，
    // 否则若会话其实还在线，下一轮巡检会误判为自行重登并解除暂停。
    await setState({ manualLogout: true, logoutResidualOnline: true, connState: 'unreachable', unreachableStreak: 0, onlineSince: null });
    const res = fail('注销请求已提交，但当前网关不可达，无法确认是否成功下线', false);
    res.state = 'unknown';
    await saveResult(res, '手动注销');
    await ensureAlarm();
    console.log('[logout] 网关不可达，无法确认注销结果');
    return res;
  }

  if (stAfter.unparseable) {
    // 门户返回非认证数据：online 恒为 false，但这不是「已下线」，不能据此报成功。
    onlineSince = null;
    authStateEpoch += 1;
    connState = 'unparseable';
    unreachableStreak = 0;
    lastPersistedStreak = 0;
    await setState({ manualLogout: true, logoutResidualOnline: true, connState: 'unparseable', unreachableStreak: 0, onlineSince: null });
    const res = fail('注销请求已提交，但无法确认是否成功下线（门户返回非认证数据）', false);
    res.state = 'unknown';
    await saveResult(res, '手动注销');
    await ensureAlarm();
    console.log('[logout] 门户返回非认证数据，无法确认注销结果');
    return res;
  }

  if (!stAfter.online) {
    // 注销成功 -> 置上抑制标志，暂停自动登录，并清空本地在线会话计时
    onlineSince = null;
    authStateEpoch += 1;
    unreachableStreak = 0;
    lastPersistedStreak = 0;
    connState = 'offline';
    await setState({ manualLogout: true, logoutResidualOnline: false, connState: 'offline', unreachableStreak: 0, onlineSince: null });
    const res = ok('已注销下线（自动登录已暂停，点「立即登录」可恢复）', false);
    await saveResult(res, '手动注销');
    // 需先落盘 manualLogout=true，ensureAlarm 才会按暂停态选空闲间隔
    await ensureAlarm();
    console.log('[logout] 已注销，自动登录暂停中');
    return res;
  }

  const res = fail('注销请求已提交，但会话仍在（可能需到门户页面手动注销）', true);
  // 会话仍在有两种可能：(a) 门户不支持自助注销；(b) 并发登录正在途中，稍后会完成。
  // 置 logoutResidualOnline=true 防止下一轮巡检看到该残留会话在线就误判为用户手动重连并解除暂停。
  unreachableStreak = 0;
  lastPersistedStreak = 0;
  await setState({ manualLogout: true, logoutResidualOnline: true, unreachableStreak: 0 });
  console.log('[logout] 会话未清除，保持注销暂停并标记残留会话以避免自动撤销暂停');
  await updateConnState(stAfter);
  await saveResult(res, '手动注销');
  await applyCadence();
  return res;
}


/**
 * 连接状态机。区分多种「不通」的原因是避免无意义高频重试的关键：
 *   unknown     尚未检测过
 *   online      门户可达且已认证
 *   offline     门户可达但未认证      -> 真·掉线，按 offlineIntervalMin 快速重连
 *   unreachable 门户根本连不上        -> 多半不在校园网内，指数退避
 *   unparseable 通但返回的不是门户数据 -> 强制门户 / 认证页变更，重试无意义，退避
 */
function backoffPeriod(settings) {
  // 宽限期内保持快速重连；超出后才指数退避（2x、4x…），封顶 BACKOFF_MAX_MIN
  const base = clampInterval(settings.offlineIntervalMin);
  const over = unreachableStreak - BACKOFF_GRACE_ATTEMPTS;
  if (over <= 0) return base;
  return clampInterval(Math.min(base * Math.pow(2, Math.min(over, 10)), BACKOFF_MAX_MIN));
}

/**
 * 按当前连接状态调整轮询节奏，并在节奏变化时打一条日志。
 * （ensureAlarm 内部已做「周期没变就不重建」，这里只负责记录变化。）
 */
async function applyCadence() {
  const prev = lastAlarmPeriod;
  await ensureAlarm();
  if (prev !== lastAlarmPeriod) {
    console.log('[cadence] 状态=' + connState +
      (unreachableStreak ? '（连续探测失败 ' + unreachableStreak + ' 次）' : '') +
      '，检查间隔切到 ' + formatInterval(lastAlarmPeriod));
  }
}

/** 根据一次状态检查结果更新连接状态机与退避计数，并持久化。 */
async function updateConnState(st) {
  const before = connState;
  if (!st.reachable) {
    unreachableStreak += 1;
    connState = 'unreachable';
  } else if (st.unparseable) {
    // HTTP 通了但拿不到门户数据（强制门户拦截 / 认证页改版）：不是「掉线」，重试也不会成功
    unreachableStreak += 1;
    connState = 'unparseable';
  } else {
    unreachableStreak = 0;   // 能正常拿到门户数据 -> 确认在校园网内
    connState = st.online ? 'online' : 'offline';
  }

  // 会话在线时间管理：掉线/不可达时清零，连通在线时初始化
  let patchOnlineSince = false;
  if (!st.reachable || st.unparseable || !st.online) {
    if (onlineSince !== null) {
      onlineSince = null;
      patchOnlineSince = true;
    }
  } else if (st.online) {
    if (!onlineSince) {
      onlineSince = deriveOnlineSince(st.raw);
      patchOnlineSince = true;
    }
  }

  // 只要计数变了就要落盘（含 unparseable）。此处若只判断状态是否翻转，
  // 那么一旦进入 unparseable，后续每次 +1 都只留在内存里；
  // SW 被回收后 streak 回退到旧值，退避会重新从低档开始 —— 强制门户下又变回每秒空转。
  if (before !== connState || unreachableStreak !== lastPersistedStreak || patchOnlineSince) {
    if (patchOnlineSince) authStateEpoch += 1;
    lastPersistedStreak = unreachableStreak;
    const patch = { connState: connState, unreachableStreak: unreachableStreak };
    if (patchOnlineSince) patch.onlineSince = onlineSince;
    await setState(patch);
  }
  return connState;
}

/**
 * 主流程：先查状态，未在线则登录，登录后再验证。
 * 永远不抛异常。
 *
 * @param {string} trigger 触发来源（仅用于日志/展示）
 * @param {boolean} [manual] 是否为用户主动点击「立即登录」。手动登录会解除注销抑制。
 */
async function autoLogin(trigger, manual) {
  const tag = trigger ? '[' + trigger + '] ' : '';
  // SW 冷启动后模块变量归零：先从 session storage 恢复可能仍在租期内的内容脚本锁，
  // 否则会误判为空闲并和仍在提交认证的标签并发。
  await restoreContentLock();
  if (running || activeAuthOp || logoutClaiming) {
    return { ok: false, online: false, skipped: true, message: '正在处理认证中，已跳过本次请求', time: nowText() };
  }
  activeAuthOp = 'login';
  running = true;
  try {
    await hydrateState();
    const settings = await getSettings();

    // 0) 用户主动点「立即登录」/ 按快捷键 -> 解除注销暂停
    let paused = settings.manualLogout;
    if (manual && paused) {
      authStateEpoch += 1;
      await setState({ manualLogout: false, logoutResidualOnline: false, unreachableStreak: 0 });
      unreachableStreak = 0;
      lastPersistedStreak = 0;
      paused = false;
      console.log(tag + '用户手动登录，已解除注销暂停');
    }
    // 手动登录时（无论是否暂停）：重置退避计数，让本次从 0 开始获得完整的宽限期。
    // 否则用户从长时间不可达状态手动点登录，仍会卡在 60 秒退避，体验极差。
    if (manual && !paused && unreachableStreak > 0) {
      unreachableStreak = 0;
      lastPersistedStreak = 0;
      await setState({ unreachableStreak: 0 });
      console.log(tag + '用户手动登录，已重置退避计数');
    }
    // 用户手动点了登录，说明可能刚改过账号密码 —— 清掉凭据类错误标记，
    // 让这一次重新按正常节奏去试（否则会被 authError 降频挡住，白点一下）。
    if (manual && settings.authError) {
      await setState({ authError: false });
      settings.authError = false;
      console.log(tag + '用户手动登录，已清除凭据错误标记');
    }

    // 1) 未配置账号密码时不空转：否则新装插件（凭据默认为空）会每秒请求门户
    if (!String(settings.account || '').trim() || !String(settings.password || '')) {
      const r = fail('尚未配置账号密码，请点击插件图标 → 设置', false);
      await saveResult(r, trigger);
      console.log(tag + '未配置账号密码，跳过（等待用户在设置页填写）');
      await ensureAlarm();
      return r;
    }

    // 2) 状态检查（每次巡检只查一次，暂停态的判定也复用这次结果）
    // 记录检查前的认证纪元：若探测期间注销成功/登录成功，authStateEpoch 会推进，
    // 此时的 st 已是旧世界快照，不能据此清除 manualLogout。
    const epochBeforeCheck = authStateEpoch;
    const st = await checkStatus();

    // 3) 注销暂停判定。若暂停中却探测到「已在线」，且并非注销后原会话残留，
    //    说明用户自己打开门户网页登了回来，此时才自动恢复守护。
    //    若已知门户仍挂着上次注销未清掉的残留会话（logoutResidualOnline），则必须保持暂停，
    //    等门户真正下线一次（清掉残留标记）后，再恢复「自行重登自愈」逻辑。
    if (paused && !(st.reachable && st.online)) {
      if (settings.logoutResidualOnline && st.reachable && !st.unparseable && !st.online) {
        await setState({ logoutResidualOnline: false });
      }
      await updateConnState(st);
      console.log(tag + '处于手动注销暂停中，跳过');
      await ensureAlarm();   // 暂停态由 ensureAlarm 内部识别，会降为常规间隔
      return { ok: true, online: false, skipped: true, paused: true,
               message: '已手动注销，自动登录已暂停', time: nowText() };
    }
    if (paused) {
      // checkStatus 最长耗时 8 秒；期间用户可能刚点过注销（logoutClaiming=true
      // 或已落盘 logoutResidualOnline=true），也不能让探测前的旧 settings 误清暂停态。
      // epoch 变化说明探测期间发生过注销/登录等认证状态切换：此时 st.online 可能是
      // 注销前的旧快照，若照常走「用户自行重登」自愈会把刚完成的注销悄悄撤销。
      const latestPaused = await getSettings();
      if (logoutClaiming || authStateEpoch !== epochBeforeCheck || latestPaused.logoutResidualOnline) {
        await updateConnState(st);
        console.log(tag + '注销暂停中（检测到注销前残留会话仍在线，保持暂停）');
        await ensureAlarm();
        return { ok: true, online: true, skipped: true, paused: true,
                 message: '已手动注销（当前会话仍在，自动登录已暂停）', time: nowText() };
      }
      if (latestPaused.manualLogout) {
        authStateEpoch += 1;
        unreachableStreak = 0;
        lastPersistedStreak = 0;
        await setState({ manualLogout: false, logoutResidualOnline: false, unreachableStreak: 0 });
        console.log(tag + '检测到已在线（用户可能自行登录），自动恢复守护');
      }
    }

    await updateConnState(st);

    // 3.5) 已在线说明凭据是可用的（或用户自行登录了）-> 清掉陈旧的「凭据类错误」标记。
    //   不清的后果：标记会一直留到下一次真掉线，把那次抢修从 1 秒拖到 10 秒
    //   （之后由 doLogin 结果自愈，所以只是**一次性**延迟，但白等 10 秒没必要）。
    //   与上面第 3 步「陈旧 manualLogout 自愈」是同一思路。
    if (st.reachable && st.online && settings.authError) {
      await setState({ authError: false });
      settings.authError = false;
      console.log(tag + '已在线，清除陈旧的凭据错误标记');
    }

    // 不可登录的三种情况（互斥）：已在线 / 拿不到门户数据 / 门户连不上
    if (st.online || st.unparseable || !st.reachable) {
      const r = st.online ? ok('已在线，无需登录', true) : fail(st.message, false);
      await saveResult(r, trigger);
      console.log(tag + (st.online ? '已在线，跳过登录'
        : (st.unparseable ? '门户返回非认证数据' : '网络连接失败') + '（连续第 ' + unreachableStreak + ' 次）'));
      await applyCadence();
      return r;
    }

    // 4) 登录（门户可达但未认证 -> 真·掉线，保持快速重连）
    // 在发起登录前重新读一次设置：
    //   1. 用户可能在检测期间点了注销 —— 用户意图优先，主动中止让出；
    //   2. 用户也可能刚保存了新账号/密码/运营商 —— 不能拿本轮开始时捕获的
    //      旧快照继续认证，否则会再打一次旧密码，甚至把刚清掉的 authError 置回。
    const latestSettings = await getSettings();
    if (latestSettings.manualLogout) {
      console.log(tag + '检测到用户已请求注销，主动中止本次自动登录');
      return { ok: true, online: false, skipped: true, paused: true,
               message: '已手动注销，自动登录已取消', time: nowText() };
    }
    if (latestSettings.account !== settings.account ||
        latestSettings.password !== settings.password ||
        latestSettings.isp !== settings.isp) {
      const r = ok('登录配置已更新，已取消本次旧凭据认证，等待下一轮巡检', false);
      r.skipped = true;
      console.log(tag + '检测到登录配置已变更，取消使用旧凭据认证');
      await saveResult(r, trigger);
      await applyCadence();
      return r;
    }

    console.log(tag + '未在线，开始登录：' + maskAccount(settings.account));
    updateActionBadge(false, '...');
    await applyCadence();
    let r = await doLogin(settings);

    // 4.5) 登录在途期间用户点了「注销」-> 用户意图优先，补发一次注销；
    //      或者用户保存了新账号/密码/运营商 -> 不得拿旧凭据的失败结果置回 authError。
    //   能走到这里说明本次进入时并未处于暂停态（否则第 3 步已早退），
    //   所以此刻 manualLogout 为真，必然是这段时间里用户按了注销。
    //   若不处理：本次登录会把用户刚注销掉的会话重新认证回来，
    //   界面显示「已手动注销·已暂停」，而门户实际 online=true —— 用户以为断网了，
    //   其实还在计费上网，且插件自认为暂停、不会再纠正。
    const afterLoginSettings = await getSettings();
    if (afterLoginSettings.manualLogout) {
      console.log(tag + '登录期间用户已注销，补发注销以尊重用户意图');
      // runLogoutOnce() 内部每条返回路径均已调用 saveResult(res, '手动注销')，
      // 此处不重复写盘，避免同一注销事件产生双写与时间轴 ×2 虚增计数。
      return await runLogoutOnce();
    }
    if (!r.ok && (
      afterLoginSettings.account !== settings.account ||
      afterLoginSettings.password !== settings.password ||
      afterLoginSettings.isp !== settings.isp
    )) {
      const skippedRes = ok('登录配置已更新，已忽略旧凭据失败结果，等待下一轮巡检', false);
      skippedRes.skipped = true;
      console.log(tag + '登录期间检测到配置已变更，忽略旧凭据失败结果且不置 authError');
      await saveResult(skippedRes, trigger);
      await applyCadence();
      return skippedRes;
    }

    // 5) 登录后二次验证（四态：确认在线 / 返回非认证数据 / 确认未在线 / 不可达待确认）
    if (r.ok) {
      const st2 = await checkStatus();
      // 二次验证（最长 8 秒）期间用户可能点击了「注销」：若不复查 manualLogout，
      // doLogout 超时返回后本轮登录仍会写回 onlineSince 与「登录成功」，且不置
      // logoutResidualOnline，下一轮巡检会误判为自行重登而静默解除注销暂停。
      if ((await getSettings()).manualLogout) {
        console.log(tag + '登录二次验证期间用户已注销，补发注销以尊重用户意图');
        return await runLogoutOnce();
      }
      await updateConnState(st2);
      if (st2.reachable && st2.online) {
        authStateEpoch += 1;
        r = ok('登录成功，已确认在线', true);
      } else if (st2.reachable && st2.unparseable) {
        r = ok('登录请求已提交，复查返回非认证数据，待下一轮巡检确认', false);
        r.pending = true;
      } else if (st2.reachable) {
        // 注意：这里**不能**判为凭据类错误。门户已接受认证（result:1），
        // 只是内核生效有延迟 —— 这属于「真掉线」场景，必须保持 1 秒快速重试。
        // 若在此置 permanent，会把正常的秒级抢修降成 10 秒，破坏核心能力。
        r = fail('登录请求已提交，但状态仍未在线（可能密码错误或账号被占用）', false);
      } else {
        // 门户已接受认证，但复查时突然不可达（网络抖动 / 网关重启）：
        // 此刻什么都没确认到 —— 不能报「已确认在线」，也不能改判失败。
        // 按已提交处理，online 置 false（不隐藏离线角标），交给下一轮巡检裁决。
        // 标 pending：这是「待确认」而非成功，避免面板渲染成绿色成功提示。
        r = ok('登录请求已提交，网络波动，待下一轮巡检确认', false);
        r.pending = true;
      }
    }

    // 6) 记录/清除「凭据类错误」标记，决定后续是按秒重试还是降频等待。
    //    成功或非凭据类失败（如网络抖动）都要清掉，避免一直卡在低频。
    const nextAuthError = !r.ok && !!r.permanent;
    if (nextAuthError !== settings.authError) {
      await setState({ authError: nextAuthError });
      console.log(tag + (nextAuthError
        ? '凭据类错误，已降为常规间隔重试（请检查账号密码与运营商）'
        : '已恢复正常重试节奏'));
    }

    await saveResult(r, trigger);
    console.log(tag + r.message);
    await applyCadence();
    return r;
  } catch (e) {
    // 兜底：任何未预期错误都不能让 Service Worker 挂掉
    const r = fail('发生未知错误：' + (e && e.message ? e.message : String(e)), false);
    try {
      await saveResult(r, trigger);
    } catch (e2) {
      // 忽略
    }
    return r;
  } finally {
    activeAuthOp = null;
    running = false;
  }
}

// ---------------------------------------------------------------------------
// 闹钟与生命周期
// ---------------------------------------------------------------------------

/**
 * 判断现有闹钟周期是否已满足期望值。
 *
 * 不能直接用 1e-9 精确比较。浏览器会把过短周期夹紧：
 *   Chrome 120+     夹到 30 秒
 *   Chrome 111–119  夹到 1 分钟
 * （仅对已打包 / 商店安装的扩展生效；开发者模式加载的未打包扩展不受限。）
 * 一旦被夹紧，「期望 1 秒 vs 实际 1 分钟」永远不相等 —— 每次 Service Worker
 * 唤醒都会重建一次闹钟：既让「周期没变就不重建」的优化静默失效，更严重的是
 * 每次 create 都会重置计时起点，若有其他事件频繁唤醒 SW，闹钟会被无限推迟、
 * 永远不触发。
 *
 * 难点：「期望 1 秒、实际 30 秒/1 分钟」既可能是浏览器夹紧，也可能是用户把周期
 * 改成了 30 秒/1 分钟 —— 只看两个数字无法区分。因此额外记录「上次真正请求过的
 * 周期」（lastRequestedAlarmPeriod，跨 SW 重启持久化）：
 *   - 实际值 ≈ 期望值                              -> 满足
 *   - 已为同一周期请求过，实际值在 [期望值, 1 分钟] -> 满足（浏览器不肯更快，别反复重建）
 *   - 其余（含用户改了周期）                       -> 不满足，重建
 *
 * @param {number} actual 浏览器当前报告的实际周期（分钟），无闹钟时传 null
 * @param {number} requested 本次期望的周期（分钟）
 * @param {number|null} lastRequested 上次真正请求过的周期（分钟）
 */
function isAlarmPeriodSatisfied(actual, requested, lastRequested) {
  if (!Number.isFinite(actual) || !Number.isFinite(requested)) return false;
  const near = (a, b) => Math.abs(a - b) <= Math.max(1e-6, Math.abs(b) * 1e-3);
  if (near(actual, requested)) return true;
  // 夹紧只可能把周期变长，且不会超过 1 分钟；同时必须确认此前确实为这个周期请求过。
  // 不校验「实际值 >= 请求值」的话，用户把周期改大时会被误判为夹紧而不重建。
  return requested < MAX_CLAMPED_PERIOD_MIN &&
    Number.isFinite(lastRequested) &&
    near(lastRequested, requested) &&
    actual >= requested - 1e-9 &&
    actual <= MAX_CLAMPED_PERIOD_MIN + 1e-6;
}

/**
 * 按当前状态创建/更新定时闹钟。
 *
 * 间隔选择：
 *   用户已手动注销          -> intervalMin        空闲巡检（不做登录尝试）
 *   凭据类错误（密码错等）  -> 常规间隔            重试无意义，降频等待用户改配置
 *   在线 / 未知            -> intervalMin        常规巡检
 *   门户可达但未认证        -> offlineIntervalMin 真·掉线，快速抢修
 *   连不上 / 拿不到门户数据 -> 指数退避            不在校园网内，避免每秒空转
 */
async function ensureAlarm() {
  try {
    await hydrateState();
    const settings = await getSettings();
    // 未填写账号密码时，即便状态是 offline 也不该按 1 秒空转 ——
    // autoLogin 第一步就会因缺凭据早退，此时应退回常规间隔，避免每秒空唤醒。
    const hasCredentials = !!(String(settings.account || '').trim() && String(settings.password || ''));
    let period;
    // 暂停态从设置里读，而不是靠调用方传参。
    // 否则任何一个调用方（如 settingsChanged 处理器）忘了传，暂停期间就会被
    // 按 connState==='offline' 设成「掉线间隔 1 秒」，浏览器又回到每秒空唤醒。
    if (settings.manualLogout) {
      period = clampInterval(settings.intervalMin);   // 空闲巡检
    } else if (!hasCredentials) {
      period = clampInterval(settings.intervalMin);   // 未填写凭据：不按掉线/退避空转
    } else if (!settings.adaptive) {
      period = clampInterval(settings.intervalMin);   // 关闭自适应：统一常规间隔
    } else if (connState === 'unreachable' || connState === 'unparseable') {
      // 离开校园网后即使此前触发过凭据错误，也应进入指数退避，避免按 intervalMin 持续空唤醒
      period = backoffPeriod(settings);
    } else if (settings.authError) {
      // 密码错 / 账号不存在等：按 1 秒重试一万次也不会成功，
      // 反而每天打出上万次无效认证。降到常规间隔，等用户改好凭据再说。
      period = clampInterval(settings.intervalMin);
    } else if (connState === 'offline') {
      period = clampInterval(settings.offlineIntervalMin);
    } else {
      period = clampInterval(settings.intervalMin);
    }

    const existing = await chrome.alarms.get(ALARM_NAME);
    // 周期没变就不重建，避免每次唤醒都重置计时器。
    // 比较必须容忍浏览器对过短周期的夹紧（30 秒 / 1 分钟），否则会每次唤醒都重建
    // （见 isAlarmPeriodSatisfied）。
    if (existing && isAlarmPeriodSatisfied(existing.periodInMinutes, period, lastRequestedAlarmPeriod)) {
      // 夹紧只在打包发布后出现，且会让「1 秒抢修」退化为 30 秒 / 1 分钟；每个 SW 生命周期提示一次即可。
      if (!clampWarned && period < MAX_CLAMPED_PERIOD_MIN &&
          Math.abs((existing.periodInMinutes || 0) - period) > 1e-9) {
        clampWarned = true;
        console.log('[alarm] 浏览器已把巡检周期夹紧到 ' +
          formatInterval(existing.periodInMinutes) + '（打包扩展的最小周期限制；未打包扩展不受此限）');
      }
      lastAlarmPeriod = period;
      return;
    }
    // create 对同名闹钟本身就是原子替换语义（官方文档明确），无需先 clear
    await chrome.alarms.create(ALARM_NAME, { delayInMinutes: period, periodInMinutes: period });
    lastAlarmPeriod = period;
    // 记录「真正请求过的周期」并落盘：SW 重启后仍能据此区分「浏览器夹紧」与「用户改了周期」，
    // 否则冷启动会误判成「周期变了」而重建一次。
    if (lastRequestedAlarmPeriod !== period) {
      lastRequestedAlarmPeriod = period;
      await setState({ alarmRequestedPeriod: period });
    }
    console.log('[alarm] 已设置每 ' + formatInterval(period) + ' 检查一次');
  } catch (e) {
    console.log('[alarm] 创建失败：' + (e && e.message ? e.message : String(e)));
  }
}

/**
 * 首次安装 / 升级时补齐默认设置。
 *
 * 关键：只补齐**缺失**的键，绝不用整份 DEFAULT_SETTINGS 覆盖现有 storage。
 * 早期实现直接 `set(DEFAULT_SETTINGS)`，一旦 storage 里没有 initialized 标记
 * （用户手改、旧版本残留、或某次写入只落了部分键），就会把已保存的账号密码
 * 整段清空，并把 manualLogout / authError 等运行态一并复位 —— 表现为用户
 * 更新扩展后账号凭空消失，且自动登录在用户「已手动注销」的状态下悄悄恢复。
 * 账号密码仍默认为空，不写入任何真实凭据。
 */
async function initDefaults() {
  try {
    // get(null) 正常返回对象；仍做兜底，避免存储层异常返回 null 时直接跳过初始化。
    const stored = (await chrome.storage.local.get(null)) || {};
    if (stored.initialized) return;
    const patch = {};
    for (const k of Object.keys(DEFAULT_SETTINGS)) {
      if (stored[k] === undefined) patch[k] = DEFAULT_SETTINGS[k];
    }
    patch.initialized = true;
    await chrome.storage.local.set(patch);
    console.log('[init] 已补齐首次运行缺失的默认设置（账号密码留空，请在设置页填写）');
  } catch (e) {
    // 忽略
  }
}

/**
 * 网页加载失败时立刻登录（最快的触发方式）：断线时浏览器会把任意 http 请求
 * 重定向到门户或直接报错，监听这两种情况即可无需等定时器。
 *
 * onErrorOccurred 是全局事件，任何页面的任何导航失败都会触发它，包括用户按 ESC
 * 中断加载（net::ERR_ABORTED）。故须用错误白名单 + 节流过滤，否则随便一个打不开
 * 的页面都会白唤醒一次门户请求。
 */
function setupInstantTriggers() {
  if (!chrome.webNavigation) return;

  let lastInstantAt = 0;        // 上次「提交瞬时触发」的时间戳，用于节流（提交即占用）
  let instantInFlight = false;  // 一次瞬时触发已提交、尚未结算（防止在途期间重复提交）

  /** 距上次成功触发不足 INSTANT_THROTTLE_MS 则返回 true（纯判定，不占用窗口） */
  function isThrottled() {
    return Date.now() - lastInstantAt < INSTANT_THROTTLE_MS;
  }

  /**
   * 统一入口：检查开关 -> 节流 -> 在途去重 -> 发起登录。
   *
   * 节流窗口在「提交时」就占用，因为断网时导航失败是洪水式事件；若等到
   * autoLogin 结算后再占用，同一批事件会在 await 期间全部通过判定、并发涌入。
   * 但若这一轮因后台已有认证在跑（running / activeAuthOp）被跳过，15 秒的完整
   * 窗口会把真正需要抢修的那次挡在外面 —— 故此时把窗口缩短为
   * INSTANT_RETRY_AFTER_SKIP_MS（1 秒）再放行：既能尽快重试，又把洪水限制在
   * 每秒 1 次。手动注销暂停（paused）是确定性跳过，保留完整窗口避免空转。
   *
   * @param {string} label 日志用的触发来源
   * @param {function(): boolean} [pre] 额外前置条件（同步判定），返回 false 则放弃
   */
  function trigger(label, pre) {
    // 同步快速过滤：非白名单错误（如 net::ERR_ABORTED）与节流窗口内事件
    // 直接早退，避免高频导航事件反复穿透到 chrome.storage.local.get IPC。
    if (pre && !pre()) return;
    if (isThrottled() || instantInFlight) return;
    try {
      chrome.storage.local.get({ instantTrigger: true }, (s) => {
        if (chrome.runtime.lastError || !s || s.instantTrigger === false) return;
        if (isThrottled() || instantInFlight) return;
        instantInFlight = true;
        // 提交即占用窗口：挡住同一批洪水事件，避免它们在 await 期间并发涌入
        lastInstantAt = Date.now();
        console.log('[instant] ' + label);
        // 放进 Promise 链再调用，让 autoLogin 的同步抛错也走统一的 .catch
        // 复位路径（外层 storage 回调虽然也有 try/catch，但不应依赖它来维护
        // 这个状态标志）。同时保证 .then 里读到的返回值一定是已解析的结果。
        Promise.resolve().then(() => autoLogin(label))
          .then((r) => {
            instantInFlight = false;
            // 被并发跳过且非用户主动注销：把窗口回拨为「只剩 1 秒」，
            // 让断网能在结算后再等 1 秒就重试（而非干等 15 秒），同时把同一批
            // 洪水事件限在每秒 1 次。以 Date.now()（结算时刻）为基准回拨，
            // 因此 autoLogin 本身耗时多久都不影响剩余等待时间。
            if (r && r.skipped && !r.paused) {
              lastInstantAt = Date.now() - (INSTANT_THROTTLE_MS - INSTANT_RETRY_AFTER_SKIP_MS);
            }
          })
          .catch(() => { instantInFlight = false; });
      });
    } catch (e) {
      instantInFlight = false;
    }
  }

  // 1) 主框架导航被重定向到门户 -> 说明掉线了
  chrome.webNavigation.onCommitted.addListener((d) => {
    if (d.frameId !== 0) return;
    trigger('掉线跳转');
  }, { url: [{ hostEquals: PORTAL_HOST }] });

  // 2) 导航失败 -> 也可能是掉线。只认网络层错误，用户主动中断等一律忽略。
  chrome.webNavigation.onErrorOccurred.addListener((d) => {
    if (d.frameId !== 0) return;
    trigger('导航失败(' + d.error + ')', () => {
      const e = String(d.error || '');
      return !!e && INSTANT_ERROR_WHITELIST.some((code) => e.indexOf(code) !== -1);
    });
  });
}

chrome.runtime.onInstalled.addListener(() => {
  // 异步流程统一 catch，避免未处理的 Promise 拒绝
  initDefaults()
    .then(hydrateState)
    .then(() => ensureAlarm())
    .then(() => autoLogin('安装'))
    .catch((e) => console.log('[onInstalled] ' + (e && e.message ? e.message : String(e))));
});

// 瞬时触发器必须在顶层注册：MV3 的 service worker 会休眠，
// 每次唤醒都会重新执行本文件，依赖事件驱动才能被唤醒。
setupInstantTriggers();

chrome.runtime.onStartup.addListener(() => {
  hydrateState()
    .then(getSettings)
    .then((s) => {
      if (!s.autoOnStartup) {
        console.log('[startup] 未开启开机自动登录');
        return null;
      }
      // 用户上次是手动注销状态 -> 开机不要擅自把人登回去
      if (s.manualLogout) {
        console.log('[startup] 处于手动注销状态，跳过自动登录');
        return null;
      }
      return autoLogin('启动');
    })
    .catch((e) => console.log('[onStartup] ' + (e && e.message ? e.message : String(e))));
  ensureAlarm().catch(() => {});
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === ALARM_NAME) {
    autoLogin('定时').catch(() => {});
  }
});

// popup / options 发来的指令
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (msg.type === 'login') {
    // manual=true：用户主动点「立即登录」，解除注销暂停
    autoLogin('手动', true)
      .then((r) => sendResponse(r))
      .catch((e) => sendResponse(fail('发生未知错误：' + (e && e.message ? e.message : String(e)), false)));
    return true; // 异步响应
  }

  if (msg.type === 'logout') {
    doLogout()
      .then((r) => sendResponse(r))
      .catch((e) => sendResponse(fail('注销异常：' + (e && e.message ? e.message : String(e)), false)));
    return true;
  }


  if (msg.type === 'status') {
    // 附带 manualLogout, running 与 onlineSince 状态，让 popup 与内容脚本一次拿全，避免并发竞态
    const reqEpoch = authStateEpoch;
    hydrateState()
      .then(() => restoreContentLock())
      .then(() => Promise.all([checkStatus(), getSettings()]))
      .then(async ([st, initialSettings]) => {
        // 探测期间若发生过认证状态切换（登录/注销/重置），重读设置以避免返回陈旧 manualLogout
        const s = reqEpoch !== authStateEpoch ? await getSettings() : initialSettings;
        let curOnlineSince = onlineSince || s.onlineSince || null;
        if (reqEpoch !== authStateEpoch || s.manualLogout) {
          if (!st.online || s.manualLogout) curOnlineSince = null;
        } else if (!st.online) {
          curOnlineSince = null;
          if (onlineSince !== null || s.onlineSince) {
            onlineSince = null;
            await setState({ onlineSince: null });
          }
        } else if (!curOnlineSince) {
          curOnlineSince = deriveOnlineSince(st.raw);
          onlineSince = curOnlineSince;
          await setState({ onlineSince: curOnlineSince });
        }
        sendResponse(Object.assign({}, st, {
          manualLogout: !!s.manualLogout,
          running: !!running,
          onlineSince: curOnlineSince
        }));
      })
      .catch(() => sendResponse({
        reachable: false,
        online: false,
        manualLogout: false,
        running: false,
        onlineSince: null,
        message: '网络连接失败，请检查 Wi-Fi 或网线'
      }));
    return true;
  }

  if (msg.type === 'settingsChanged') {
    // 重新从 storage 同步运行态（connState / unreachableStreak / onlineSince）。
    // 「恢复默认设置」会把 connState/unreachableStreak 清回 unknown/0，但后台 SW 的
    // 内存副本仍是旧值；只重建闹钟不会让退避计数归零，导致恢复默认后仍在退避。
    let genBefore = stateGen;
    hydrateState()
      // 等待所有已排队的日志写入落盘，避免用旧快照覆盖 saveResult 刚写入的条目。
      .then(() => logWriteChain)
      .then(() => {
        genBefore = stateGen;
        return getSettings();
      })
      .then((s) => {
        authStateEpoch += 1;
        connState = s.connState;
        unreachableStreak = s.unreachableStreak;
        lastPersistedStreak = s.unreachableStreak;
        onlineSince = s.onlineSince || null;
        if (genBefore === stateGen && Array.isArray(s.eventLogs)) {
          eventLogs = s.eventLogs.slice(0, MAX_EVENT_LOGS);
        }
        return ensureAlarm();
      })
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === 'clearLogs') {
    // 必须与 saveResult 一样先恢复运行态：冷启动时模块级 eventLogs 为空，
    // 若并发的 status / checkStatus 在本条 set 落盘之前触发 hydrateState，
    // 其 !eventLogs.length 条件会把磁盘上的旧日志重新灌回内存，随后又被
    // 下一次 saveResult 写回 —— 清空操作被静默撤销。
    // 与 saveResult 共用同一条写入队列：清空必须排在所有在途日志写入之后，
    // 否则刚清空的日志可能被一条尚未落盘的旧结果重新写回。
    hydrateState()
      .then(() => enqueueLogWrite(async () => {
        stateGen += 1;
        // 写盘失败时必须回滚内存：否则界面提示「清空失败」，内存却已空，
        // 下一次 saveResult 会把空数组写盘，日志在用户不知情时被清掉。
        const prevLogs = eventLogs;
        eventLogs = [];
        const ok = await setState({ eventLogs: [] });
        if (!ok) {
          eventLogs = prevLogs;
          throw new Error('storage write failed');
        }
      }))
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === 'acquireAuthLock') {
    // 先恢复 session storage 中可能存在的锁（SW 冷启动场景），再判断是否繁忙。
    restoreContentLock().then(() => {
      if (activeAuthOp || running || logoutClaiming) {
        sendResponse({ ok: false, busy: true, reason: activeAuthOp || (logoutClaiming ? 'logout' : 'running') });
        return;
      }
      contentLockGen += 1;
      activeAuthOp = 'content';
      running = true;
      // 为每次获取颁发唯一令牌，释放时必须携带，防止第一个标签结束后误释放第二个标签的锁。
      const token = 'lock-' + Date.now() + '-' + Math.random().toString(36).slice(2);
      contentLockToken = token;
      // 租期需覆盖完整内容脚本流程：拿到锁后的最坏链路是
      // 复查 chkstatus 8s + 5s 表单兜底等待 + 复查 chkstatus 8s + directLogin 8s ≈ 29s，
      // 此前租期 30s 只剩 1 秒余量，门户响应偏慢时租约会中途到期、锁被清掉，
      // 另一个门户标签就能抢锁并发认证（正是本锁要防的事）。放宽到 40s 留足余量，
      // 又不至于在孤儿标签（中途被关闭）时过久阻塞后台自动重连。
      // 内容脚本每 10s 发 renewAuthLock 续租，抵消 SW 回收导致的定时器丢失。
      const expiresAt = Date.now() + 40000;
      scheduleContentLockRelease(token, 40000);
      // 先落 session storage 再回包：若 SW 在回包后立刻被回收，另一标签仍能读到锁。
      persistContentLock(token, expiresAt).finally(() => sendResponse({ ok: true, token: token }));
    });
    return true;
  }

  if (msg.type === 'renewAuthLock') {
    restoreContentLock().then(() => {
      if (activeAuthOp === 'content' && msg.token && msg.token === contentLockToken) {
        const expiresAt = Date.now() + 40000;
        scheduleContentLockRelease(contentLockToken, 40000);
        // 与 acquireAuthLock 一致：先落 session storage 再回包，避免 SW 立即休眠丢弃续租写入。
        persistContentLock(contentLockToken, expiresAt).finally(() => sendResponse({ ok: true }));
      } else {
        sendResponse({ ok: false });
      }
    });
    return true;
  }

  if (msg.type === 'releaseAuthLock') {
    restoreContentLock().then(() => {
      // 只有持有当前令牌的一方才能释放；无令牌的旧版消息一律忽略，
      // 避免扩展 reload 后残留的旧标签页误清新实例的锁。
      if (activeAuthOp === 'content' && msg.token && msg.token === contentLockToken) {
        contentLockGen += 1;
        activeAuthOp = null;
        running = false;
        contentLockToken = null;
        if (contentLockTimer) {
          clearTimeout(contentLockTimer);
          contentLockTimer = null;   // 一并清引用，避免留下已失效的句柄
        }
        // 等 session storage 清理完成后再回包，避免 SW 在回包后即刻回收导致旧锁残留。
        clearPersistedContentLock().finally(() => sendResponse({ ok: true }));
        return;
      }
      sendResponse({ ok: true });
    });
    return true;
  }

  // 内容脚本上报的填写/登录结果，仅记录，不重复登录
  if (msg.type === 'contentResult') {
    const r = msg.result || {};
    // 页面认证成功会改变真实会话状态；推进 authStateEpoch 使注销结果缓存立即失效。
    // 否则「注销成功 → 3 秒内页面 directLogin 又把会话拉回在线 → 再点注销」可能
    // 复用旧的成功结果而不发请求，界面显示已注销但实际仍在线。
    if (r.ok || r.online) authStateEpoch += 1;
    // 暂停（手动注销）期间页面登录又把会话拉回在线：标记残留会话，
    // 否则下一轮巡检看到「暂停 + 在线 + 无残留标记」会误判为用户自行重登，静默撤销注销。
    const markResidual = r.online
      ? getSettings()
          .then((s) => (s && s.manualLogout ? setState({ logoutResidualOnline: true }) : null))
          .catch(() => {})
      : Promise.resolve();
    markResidual
      .then(() => saveResult({
        ok: !!r.ok,
        state: r.state || (r.ok ? 'success' : (r.online ? 'success' : 'fail')),
        online: !!r.online,
        message: String(r.message || '页面自动填写完成'),
        time: nowText(),
        from: '页面脚本'
      }))
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  return false;
});

// ---------------------------------------------------------------------------
// 快捷键快速登录监听 (Alt+Shift+L)
// ---------------------------------------------------------------------------
if (chrome.commands && chrome.commands.onCommand) {
  chrome.commands.onCommand.addListener((command) => {
    if (command === 'quick-login') {
      console.log('[command] 快捷键触发登录');
      // manual=true：这是用户主动按键，与点「立即登录」等价，应解除注销暂停。
      // 否则用户注销后按快捷键毫无反应，会以为快捷键坏了。
      autoLogin('快捷键', true).catch(() => {});
    }
  });
}
