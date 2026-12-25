/**
 * 校园网自动登录 — 弹出面板脚本 (组件化重构版)
 */
'use strict';

/** 组件实例：动态在线计时器 */
const durationTicker = createTicker((text) => {
  $('onlineDuration').textContent = text;
});

/** 组件实例：实时心跳延迟波形图 */
const renderPingSparkline = createSparkline('popPingSparkline', 7);

/** 组件实例：上下行双向流量计量条 */
const popupFlowMeter = createFlowMeter({
  cardEl: 'flowDockItem',
  totalEl: 'popFlow',
  subTagEl: 'popFlowSub',
  wrapEl: 'flowBarWrap',
  dlBarEl: 'flowBarDl',
  ulBarEl: 'flowBarUl'
});

let lastPopupOnlineState = null;
let statusRippleRaf = 0;
let hasInitialRender = false;

/** 触发 Popup Hero 状态卡网络认证成功的形态扩散波纹（双 rAF 零同步回流重播） */
function triggerStatusRipple() {
  const wave = $('statusRippleWave');
  if (!wave) return;
  if (!wave.dataset.rippleCleanupBound && typeof wave.addEventListener === 'function') {
    wave.dataset.rippleCleanupBound = '1';
    wave.addEventListener('animationend', () => wave.classList.remove('burst'));
  }
  if (statusRippleRaf && typeof cancelAnimationFrame === 'function') {
    cancelAnimationFrame(statusRippleRaf);
    statusRippleRaf = 0;
  }
  wave.classList.remove('burst');
  if (typeof requestAnimationFrame === 'function') {
    statusRippleRaf = requestAnimationFrame(() => {
      statusRippleRaf = requestAnimationFrame(() => {
        statusRippleRaf = 0;
        wave.classList.add('burst');
      });
    });
  } else {
    wave.classList.add('burst');
  }
}

/** 设置状态卡片 UI */
function setStatus(title, desc, cls, pillText) {
  const card = $('statusCard');
  if (card) {
    const nextCardCls = cls ? `card status-card ${cls}` : 'card status-card';
    if (card.className !== nextCardCls) card.className = nextCardCls;
  }

  const av = $('avatarBeacon');
  if (av) {
    const nextAvCls = cls === 'on'
      ? 'avatar-beacon on'
      : (cls === 'wait' ? 'avatar-beacon wait' : (cls === 'off' ? 'avatar-beacon off' : 'avatar-beacon'));
    if (av.className !== nextAvCls) av.className = nextAvCls;
  }

  const statePill = $('statusStatePill');
  if (statePill) {
    const resolvedPill = pillText || (cls === 'on'
      ? '已认证 ✓'
      : (cls === 'wait' ? '待认证' : (cls === 'off' ? '离线' : '检测中')));
    if (statePill.textContent !== resolvedPill) statePill.textContent = resolvedPill;
  }

  const titleEl = $('statusTitle');
  const descEl = $('statusDesc');

  if (titleEl && titleEl.textContent !== title) titleEl.textContent = title;
  if (descEl) {
    const cleanDesc = desc || '';
    if (descEl.textContent !== cleanDesc) descEl.textContent = cleanDesc;
    descEl.style.display = cleanDesc ? 'block' : 'none';
    const isTruncated = !!cleanDesc &&
      typeof descEl.scrollWidth === 'number' &&
      typeof descEl.clientWidth === 'number' &&
      descEl.clientWidth > 0 &&
      descEl.scrollWidth > descEl.clientWidth;
    setTooltip(descEl, (isTruncated || cleanDesc.length > 20) ? cleanDesc : '');
  }
}

/** 组件实例：悬浮毛玻璃胶囊通知 (Component: createToastManager) */
const popupToast = createToastManager({
  boxId: 'msgBox',
  textId: 'msg',
  iconId: 'msgIcon'
});
let refreshSeq = 0;
let refreshCompleters = [];
let loginInFlight = false;
let spinTimer = null;
let deferredRefreshTimer = null;
let ispFocusOutTimer = null;
let userToastExpiresAt = 0;
let lastStoredMsgKey = '';
let dismissedStoredMsgKey = '';

const setMsg = (text, kind, autoDismissMs = 3200, isStoredReplay = false) => {
  if (!isStoredReplay) {
    userToastExpiresAt = text
      ? Date.now() + (kind === 'err' ? 12000 : (autoDismissMs || 3200))
      : 0;
  }
  popupToast.show(text, kind, autoDismissMs);
};

/**
 * 判断 storage.lastResult 是否已经过时。
 *
 * lastResult 是后台「最近一次结果」，可能来自几小时前甚至几天前。弹窗每次打开
 * 都会读取它并重放 Toast；若不加时间窗，用户会反复看到同一条陈旧错误
 * （且错误 Toast 会占用底部浮层）。这里只允许最近 5 分钟内的结果重放。
 * 时间格式为后台 nowText() 产出的 "YYYY-MM-DD HH:mm:ss"；旧版本可能只有
 * "HH:mm:ss" 或非法值，这类无法判断年龄的结果一律不重放，宁可少提示。
 */
function isStaleLastResult(r) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/
    .exec(String((r && r.time) || ''));
  if (!m) return true;
  const t = new Date(
    Number(m[1]), Number(m[2]) - 1, Number(m[3]),
    Number(m[4]), Number(m[5]), Number(m[6])
  ).getTime();
  if (!Number.isFinite(t)) return true;
  return Date.now() - t > 5 * 60 * 1000;
}

function dismissMsgBox() {
  const box = $('msgBox');
  if (!box || !box.classList.contains('show')) return false;
  if (lastStoredMsgKey) {
    dismissedStoredMsgKey = lastStoredMsgKey;
  }
  userToastExpiresAt = 0;
  popupToast.dismiss(box);
  return true;
}

let currentIp = '';
let currentAccount = '';

/** 自习室防窥遮罩管理组件 (Component: createPrivacyMaskManager) */
const privacyMask = createPrivacyMaskManager({
  toggleBtnId: 'btnToggleMask',
  iconId: 'maskIcon',
  onUpdate: () => updateAccountDisplay(),
  onNotify: (msg) => setMsg(msg, 'info', 1600)
});

function updateAccountDisplay() {
  const accEl = $('account');
  const maskBtn = $('btnToggleMask');
  const copyBtn = $('btnCopyAccount');
  if (!accEl) return;

  if (!currentAccount) {
    accEl.textContent = '未设置账号';
    accEl.classList.remove('masked');
    accEl.classList.add('unset');
    setTooltip(accEl, '尚未设置认证账号，点击前往「控制中心」填写');
    accEl.setAttribute('aria-label', '尚未设置认证账号，点击前往控制中心填写');
    if (maskBtn) {
      maskBtn.classList.remove('active');
      maskBtn.disabled = true;
      maskBtn.setAttribute('aria-pressed', 'false');
      setTooltip(maskBtn, '未设置账号，无需防窥');
      maskBtn.setAttribute('aria-label', '未设置账号，无需防窥');
    }
    if (copyBtn) {
      copyBtn.disabled = true;
      setTooltip(copyBtn, '未设置账号，无法复制');
      copyBtn.setAttribute('aria-label', '未设置账号，无法复制');
    }
    return;
  }

  const masked = privacyMask.isMasked();
  if (maskBtn) {
    maskBtn.disabled = false;
    maskBtn.classList.toggle('active', masked);
    maskBtn.setAttribute('aria-pressed', masked ? 'true' : 'false');
    const maskTip = masked
      ? '当前：自习室防窥（点击显示明文）'
      : '当前：明文显示（点击开启自习室防窥）';
    setTooltip(maskBtn, maskTip);
    maskBtn.setAttribute('aria-label', maskTip);
  }
  if (copyBtn) {
    copyBtn.disabled = false;
    setTooltip(copyBtn, '点击复制账号');
    copyBtn.setAttribute('aria-label', '点击复制账号');
  }
  accEl.classList.remove('unset');

  if (masked) {
    const maskedText = maskAccount(currentAccount);
    accEl.textContent = maskedText;
    accEl.classList.add('masked');
    setTooltip(accEl, '自习室防窥模式（点击切换明文显示）');
    accEl.setAttribute('aria-label', `认证账号 ${maskedText}，已开启防窥遮罩，点击显示明文`);
  } else {
    accEl.textContent = currentAccount;
    accEl.classList.remove('masked');
    setTooltip(accEl, `点击开启自习室防窥: ${currentAccount}`);
    accEl.setAttribute('aria-label', `认证账号 ${currentAccount}，点击开启防窥遮罩`);
  }
}

function setLocalIp(ip) {
  currentIp = ip || '';
  const ipEl = $('localIp');
  if (ipEl) ipEl.textContent = currentIp || '未连接';
  const chip = $('ipChip');
  if (chip) {
    chip.classList.toggle('is-empty', !currentIp);
    setTooltip(chip, currentIp ? `点击复制本机 IP (${currentIp})` : '当前未获取到本机 IP');
    chip.setAttribute('aria-label', currentIp ? `本机 IP ${currentIp}，点击复制` : '本机 IP 未连接');
  }
}

/** 同步运营商徽章与内嵌直选面板高亮状态 */
function syncIspDisplay(ispCode) {
  const meta = getIspMeta(ispCode);
  const ispEl = $('accountIsp');
  if (ispEl) {
    ispEl.textContent = meta.short;
    setTooltip(ispEl, `认证运营商: ${meta.full} (点击直选切换)`);
  }
  const sheet = $('ispQuickSheet');
  if (sheet) {
    const isOpen = sheet.classList.contains('open');
    sheet.querySelectorAll('.isp-sheet-btn').forEach((btn) => {
      const active = btn.getAttribute('data-isp') === meta.code;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-checked', active ? 'true' : 'false');
      btn.tabIndex = (isOpen && active) ? 0 : -1;
    });
  }
}

/** 一次性初始化版本徽章 */
function initVersionBadge() {
  const verEl = $('ver');
  if (!verEl) return;
  try {
    const ver = chrome.runtime?.getManifest?.()?.version;
    verEl.textContent = 'v' + (ver || '1.0.0');
  } catch (e) {
    if (!verEl.textContent) verEl.textContent = 'v1.0.0';
  }
}

/** 排空并通知所有等待本次刷新结果的回调（防止并发 refresh 覆盖导致按钮卡死） */
function flushRefreshCompleters(res) {
  if (!refreshCompleters.length) return;
  const list = refreshCompleters;
  refreshCompleters = [];
  // 逐个隔离异常：某个页面的 onComplete（例如按钮已被移除）抛错时，
  // 不能让后面的等待者永远收不到回调、按钮一直停在 loading 态。
  list.forEach((fn) => {
    try { fn(res); } catch (e) { /* 忽略单个回调异常 */ }
  });
}

/** 刷新面板状态 */
function refresh(onComplete, opts = {}) {
  const showStoredToast = opts.showStoredToast !== false;
  if (typeof onComplete === 'function') {
    refreshCompleters.push(onComplete);
  }
  const reqId = ++refreshSeq;
  const refreshBtn = $('btnRefresh');
  const spinStart = Date.now();
  if (spinTimer) {
    clearTimeout(spinTimer);
    spinTimer = null;
  }
  if (refreshBtn) {
    refreshBtn.classList.add('spinning');
    refreshBtn.setAttribute('aria-busy', 'true');
  }

  const stopSpin = () => {
    if (!refreshBtn) return;
    const elapsed = Date.now() - spinStart;
    const remaining = Math.max(0, 600 - elapsed);
    if (spinTimer) clearTimeout(spinTimer);
    spinTimer = setTimeout(() => {
      spinTimer = null;
      refreshBtn.classList.remove('spinning');
      refreshBtn.removeAttribute('aria-busy');
    }, remaining);
  };

  let paused = false;

  chrome.storage.local.get(
    ['account', 'isp', 'lastResult', 'privacyMask'],
    (s) => {
      if (reqId !== refreshSeq) return;
      if (chrome.runtime.lastError || !s) return;
      currentAccount = (s && typeof s.account === 'string') ? s.account : '';
      if (s && s.privacyMask !== undefined) {
        privacyMask.setMasked(s.privacyMask);
      }
      updateAccountDisplay();
      syncIspDisplay((s && s.isp) || '1');

      const r = s && s.lastResult;
      const rMsg = r && typeof r.message === 'string' ? r.message : '';
      const storedKey = (r && r.time ? String(r.time) : '') + '|' + rMsg;
      if (
        showStoredToast &&
        rMsg &&
        (!r.ok || rMsg.indexOf('无需登录') === -1) &&
        !isStaleLastResult(r) &&
        storedKey !== dismissedStoredMsgKey &&
        Date.now() >= userToastExpiresAt
      ) {
        const msgType = (r.state === 'submitted' || r.pending) ? 'info' : (r.ok === false ? 'err' : 'ok');
        lastStoredMsgKey = storedKey;
        setMsg(rMsg, msgType, 3200, true);
      }
    }
  );

  chrome.runtime.sendMessage({ type: 'status' }, (res) => {
    if (reqId !== refreshSeq) return;
    stopSpin();

    if (chrome.runtime.lastError || !res) {
      lastPopupOnlineState = false;
      durationTicker.stop();
      setStatus('后台无响应', '扩展 Service Worker 可能休眠，请重试', 'off');
      setLocalIp('');
      $('onlineDuration').textContent = '—';
      const popPing = $('popPing');
      if (popPing) {
        popPing.textContent = '—';
        popPing.className = 'dock-value mono';
        setTooltip(popPing, '');
      }
      setTooltip($('onlineDuration'), '');
      renderPingSparkline(-1);
      popupFlowMeter.reset();
      const btnLogin = $('btnLogin');
      if (btnLogin && !loginInFlight) {
        btnLogin.classList.remove('online-mode');
        $('btnLoginText').textContent = '立即登录';
      }
      $('btnLogout').disabled = true;
      logoutConfirmCtrl.reset();
      flushRefreshCompleters(null);
      return;
    }

    paused = !!res.manualLogout;

    // 网关延迟分级与心跳波形图
    const pingEl = $('popPing');
    const hist = Array.isArray(res.pingHistory) && res.pingHistory.length ? res.pingHistory : null;
    const pingInfo = classifyPing(res.pingMs, res.reachable);
    if (pingEl) {
      pingEl.textContent = pingInfo.text;
      pingEl.className = `dock-value mono ping-${pingInfo.grade}`;
      setTooltip(pingEl, pingInfo.tooltip);
    }
    renderPingSparkline(hist || pingInfo.fallbackMs);

    // 流量进度组件渲染
    const rawData = res.raw || {};
    popupFlowMeter.render(rawData, res.online);

    if (!res.reachable) {
      lastPopupOnlineState = false;
      durationTicker.stop();
      setStatus(
        '网络连接失败',
        paused ? '未连上校园网；自动登录当前处于暂停状态' : '未能连接到校园网，请检查 Wi-Fi 或插好网线',
        'off',
        paused ? '已暂停' : '离线'
      );
      setLocalIp('');
      $('onlineDuration').textContent = '网络断开';
      setTooltip($('onlineDuration'), '');
      if (!loginInFlight) {
        $('btnLogin').classList.remove('online-mode');
        $('btnLoginText').textContent = paused ? '恢复登录' : '立即登录';
      }
      $('btnLogout').disabled = true;
      logoutConfirmCtrl.reset();
    } else if (res.online) {
      if (lastPopupOnlineState !== true) {
        triggerStatusRipple();
      }
      lastPopupOnlineState = true;
      if (paused) {
        // 注销后门户会话仍在（logoutResidualOnline），或暂停期间用户自行登录：
        // 会话确实在线，但自动登录处于暂停态。此时按钮必须是「恢复登录」而不是
        // 「刷新状态」—— 后者只会重新拉状态，永远无法清除 manualLogout，
        // 用户在弹窗里会陷入「显示在线却无法恢复自动重连」的死角。
        setStatus('已在线 · 自动登录暂停', '当前会话仍在线；点「恢复登录」可恢复自动重连', 'on', '已暂停');
        if (!loginInFlight) {
          $('btnLogin').classList.remove('online-mode');
          $('btnLoginText').textContent = '恢复登录';
        }
      } else {
        setStatus('已在线 · 认证通过', '', 'on');
        if (!loginInFlight) {
          $('btnLogin').classList.add('online-mode');
          $('btnLoginText').textContent = '刷新状态';
        }
      }
      const logoutBtn = $('btnLogout');
      if (logoutBtn && logoutBtn.getAttribute('aria-busy') !== 'true') {
        logoutBtn.disabled = false;
      }

      const ip = [rawData.v4ip, rawData.ss5].find((v) => v && v !== '0.0.0.0') || '';
      setLocalIp(ip);

      const dur = resolveSessionDuration(res, rawData);
      if (dur.durationInput != null) {
        durationTicker.start(dur.durationInput);
        setTooltip($('onlineDuration'), dur.popupTitle);
      } else {
        durationTicker.stop();
        $('onlineDuration').textContent = '在线中';
        setTooltip($('onlineDuration'), '已在线');
      }
    } else {
      lastPopupOnlineState = false;
      durationTicker.stop();
      if (paused) {
        setStatus('已手动注销 · 自动登录暂停', '点「恢复登录」可恢复自动重连', 'wait', '已暂停');
      } else if (res.unparseable) {
        setStatus('未识别的网络', '当前网络需要网页登录（非校园网认证页）', 'wait', '未识别');
      } else {
        setStatus('未登录 · 需要认证', '已连上校园局域网，请点击登录', 'wait', '待认证');
      }
      if (!loginInFlight) {
        $('btnLogin').classList.remove('online-mode');
        $('btnLoginText').textContent = paused ? '恢复登录' : '立即登录';
      }
      $('btnLogout').disabled = true;
      logoutConfirmCtrl.reset();

      const ip = [rawData.v4ip, rawData.ss5].find((v) => v && v !== '0.0.0.0') || '';
      setLocalIp(ip);
      $('onlineDuration').textContent = '未在线';
      setTooltip($('onlineDuration'), '');
    }

    if (hasInitialRender) {
      triggerTelemetryFade();
    } else {
      hasInitialRender = true;
    }
    flushRefreshCompleters(res);
  });
}

/** 遥测数据刷新时的平滑微动效 (Component: triggerPulseAnimation, 60fps 无 Layout Thrashing) */
const triggerTelemetryFade = () => triggerPulseAnimation('.dock-value');

// --- 登录 / 重新验证 / 刷新状态 ---
$('btnLogin')?.addEventListener('click', () => {
  const btn = $('btnLogin');
  logoutConfirmCtrl.reset();
  toggleIspSheet(false, false);

  if (btn.classList.contains('online-mode')) {
    btn.disabled = true;
    btn.classList.add('loading');
    btn.setAttribute('aria-busy', 'true');
    $('btnLoginText').textContent = '刷新中…';
    refresh((res) => {
      btn.disabled = false;
      btn.classList.remove('loading');
      btn.removeAttribute('aria-busy');
      if (!res) {
        $('btnLoginText').textContent = '立即登录';
        setMsg('后台未响应，请刷新插件', 'err');
      }
    }, { showStoredToast: false });
    return;
  }

  loginInFlight = true;
  btn.disabled = true;
  btn.classList.add('loading');
  btn.setAttribute('aria-busy', 'true');
  $('btnLoginText').textContent = '通信中…';
  setMsg('正在连接校园网登录网站验证…', 'info');

  chrome.runtime.sendMessage({ type: 'login' }, (res) => {
    loginInFlight = false;
    btn.disabled = false;
    btn.classList.remove('loading');
    btn.removeAttribute('aria-busy');
    const isNowOnline = !!(res && res.online);
    btn.classList.toggle('online-mode', isNowOnline);
    $('btnLoginText').textContent = isNowOnline ? '刷新状态' : '立即登录';

    if (chrome.runtime.lastError || !res) {
      lastPopupOnlineState = false;
      setMsg('后台未响应，请刷新插件', 'err');
      return;
    }
    if (res.online) {
      triggerStatusRipple();
      lastPopupOnlineState = true;
    }
    const toastKind = (res.skipped || res.pending || res.state === 'submitted') ? 'info' : (res.ok ? 'ok' : 'err');
    setMsg(res.message || '完成', toastKind);
    if (deferredRefreshTimer) clearTimeout(deferredRefreshTimer);
    deferredRefreshTimer = setTimeout(() => {
      deferredRefreshTimer = null;
      refresh(undefined, { showStoredToast: false });
    }, 500);
  });
});

// --- 组件实例：注销下线二段式确认按钮 ---
const logoutConfirmCtrl = createConfirmButton('btnLogout', {
  defaultText: '注销',
  confirmText: '确认注销？',
  timeoutMs: 3000,
  onPrompt() {
    toggleIspSheet(false, false);
    setMsg('再次点击「确认注销」即可下线断网', 'info', 3000);
  },
  onConfirm() {
    const btn = $('btnLogout');
    btn.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    setMsg('正在向登录网站请求注销下线…', 'info');

    chrome.runtime.sendMessage({ type: 'logout' }, (res) => {
      btn.removeAttribute('aria-busy');
      if (chrome.runtime.lastError || !res) {
        btn.disabled = false;
        setMsg('注销请求超时，请到登录网站手动操作', 'err');
        return;
      }
      const loggedOut = !!(res.ok && !res.skipped);
      if (loggedOut) {
        lastPopupOnlineState = false;
      } else {
        btn.disabled = false;
      }
      setMsg(res.message || '注销完成', res.skipped ? 'info' : (res.ok ? 'ok' : 'err'));
      if (deferredRefreshTimer) clearTimeout(deferredRefreshTimer);
      deferredRefreshTimer = setTimeout(() => {
        deferredRefreshTimer = null;
        refresh(undefined, { showStoredToast: false });
      }, 600);
    });
  }
});

// --- 组件实例：一键复制本机 IP ---
createCopyTrigger({
  target: 'ipChip',
  iconEl: 'copyIcon',
  getValue: () => (currentIp && currentIp !== '未检测到' && currentIp !== '未连接' ? currentIp : ''),
  onEmpty: () => setMsg('当前未获取到本机 IP', 'info', 1800),
  onSuccess: () => setMsg('已复制 IP 到剪贴板', 'ok', 1600),
  onError: (ip) => setMsg(`IP 地址: ${ip}`, 'info', 2500)
});

// --- 组件实例：一键复制认证账号 ---
createCopyTrigger({
  target: 'btnCopyAccount',
  iconEl: 'copyAccountIcon',
  flashEl: 'accountDockItem',
  stopPropagation: true,
  getValue: () => (currentAccount && currentAccount !== '未设置' ? currentAccount : ''),
  onEmpty: () => setMsg('当前未设置认证账号', 'info', 2000),
  onSuccess: () => setMsg('已复制账号到剪贴板', 'ok', 1600),
  onError: (acc) => setMsg(`账号: ${acc}`, 'info', 2500)
});

// --- 点击网关地址胶囊：即时探测网关连通性与延迟 ---
const popGwTag = $('popGwTag');
if (popGwTag) {
  const probeGateway = () => {
    popGwTag.classList.add('probing');
    setMsg('正在探测网关 172.30.100.2 响应…', 'info', 1800);
    refresh((res) => {
      popGwTag.classList.remove('probing');
      if (!res || !res.reachable) {
        setMsg('网关 172.30.100.2 当前不可达', 'err', 2400);
      } else {
        const p = classifyPing(res.pingMs, true);
        setMsg(`网关连通正常 · 响应延迟 ${p.text} (${p.label})`, 'ok', 2200);
      }
    }, { showStoredToast: false });
  };
  popGwTag.addEventListener('click', probeGateway);
  popGwTag.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      probeGateway();
    }
  });
}

// --- 点击版本号胶囊、应用头像或未设置账号快速打开控制中心 ---
function openSettingsAndClose(e) {
  if (e) e.preventDefault();
  if (chrome.runtime && chrome.runtime.openOptionsPage) {
    chrome.runtime.openOptionsPage();
  } else if (chrome.runtime && chrome.runtime.getURL) {
    window.open(chrome.runtime.getURL('options.html'));
  }
  window.close();
}

const handleAccountAction = (e) => {
  e.stopPropagation();
  if (!currentAccount) {
    openSettingsAndClose(e);
    return;
  }
  privacyMask.toggle();
};

$('account')?.addEventListener('click', handleAccountAction);
$('account')?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    handleAccountAction(e);
  }
});

$('msgBox')?.addEventListener('click', () => {
  dismissMsgBox();
});

// ver-pill 是 <span role="button" tabindex="0">：需要显式处理 Enter/Space，
// 否则键盘用户 Tab 到它并按 Enter 不会有任何反应（原生 button 才不会这样）。
$('ver')?.addEventListener('click', openSettingsAndClose);
$('ver')?.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' ') {
    openSettingsAndClose(e);
  }
});
$('openOptions')?.addEventListener('click', openSettingsAndClose);

const brandAvatarEl = $('brandAvatar');
if (brandAvatarEl) {
  brandAvatarEl.addEventListener('click', openSettingsAndClose);
  brandAvatarEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      openSettingsAndClose(e);
    }
  });
}

// --- 刷新按钮 ---
$('btnRefresh')?.addEventListener('click', () => refresh());

// --- 内嵌式运营商直选抽屉面板组件 (In-Card ISP Quick Sheet) ---
const accountIspEl = $('accountIsp');
const ispQuickSheet = $('ispQuickSheet');

function toggleIspSheet(forceOpen, restoreFocus = false) {
  if (!ispQuickSheet) return;
  if (ispFocusOutTimer) {
    clearTimeout(ispFocusOutTimer);
    ispFocusOutTimer = null;
  }
  const open = typeof forceOpen === 'boolean' ? forceOpen : !ispQuickSheet.classList.contains('open');
  ispQuickSheet.classList.toggle('open', open);
  ispQuickSheet.setAttribute('aria-hidden', open ? 'false' : 'true');
  const sheetBtns = ispQuickSheet.querySelectorAll('.isp-sheet-btn');
  const activeBtn = ispQuickSheet.querySelector('.isp-sheet-btn.active') || sheetBtns[0] || null;
  sheetBtns.forEach((btn) => {
    btn.tabIndex = (open && btn === activeBtn) ? 0 : -1;
  });
  if (accountIspEl) {
    accountIspEl.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (!open && restoreFocus) {
      accountIspEl.focus();
    }
  }
  if (open && activeBtn && typeof activeBtn.focus === 'function') {
    activeBtn.focus();
  }
}

if (accountIspEl && ispQuickSheet) {
  accountIspEl.addEventListener('click', (e) => {
    e.stopPropagation();
    toggleIspSheet();
  });

  accountIspEl.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      e.stopPropagation();
      toggleIspSheet();
    }
  });

  ispQuickSheet.addEventListener('click', (e) => {
    e.stopPropagation();
    const btn = e && e.target && typeof e.target.closest === 'function' ? e.target.closest('.isp-sheet-btn') : null;
    if (!btn) return;
    const next = btn.getAttribute('data-isp');
    if (!next || !ISP_ORDER.includes(next)) return;

    const meta = getIspMeta(next);
    chrome.storage.local.set({ isp: next, authError: false }, () => {
      if (chrome.runtime && chrome.runtime.lastError) {
        setMsg('切换运营商失败，请重试', 'err', 2400);
        return;
      }
      syncIspDisplay(next);
      toggleIspSheet(false, true);
      chrome.runtime.sendMessage({ type: 'settingsChanged' }, () => {
        void chrome.runtime.lastError;
      });
      setMsg('已切换运营商: ' + meta.full, 'ok', 2000);
    });
  });

  ispQuickSheet.addEventListener('keydown', (e) => {
    if (e.key === 'Tab') {
      // 关闭直选弹层，避免焦点的背景控件被半遮挡却仍在后台交互
      toggleIspSheet(false, false);
      return;
    }
    const btns = Array.from(ispQuickSheet.querySelectorAll('.isp-sheet-btn'));
    const curIdx = btns.indexOf(document.activeElement);
    if (curIdx === -1) return;
    let nextIdx = -1;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      nextIdx = (curIdx + 1) % btns.length;
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      nextIdx = (curIdx - 1 + btns.length) % btns.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = btns.length - 1;
    }
    if (nextIdx !== -1) {
      e.preventDefault();
      btns.forEach((b, i) => { b.tabIndex = i === nextIdx ? 0 : -1; });
      btns[nextIdx]?.focus();
    }
  });

  ispQuickSheet.addEventListener('focusout', () => {
    if (!ispQuickSheet.classList.contains('open')) return;
    if (ispFocusOutTimer) clearTimeout(ispFocusOutTimer);
    ispFocusOutTimer = setTimeout(() => {
      ispFocusOutTimer = null;
      if (!ispQuickSheet.classList.contains('open')) return;
      const active = document.activeElement;
      if (!ispQuickSheet.contains(active) && active !== accountIspEl) {
        toggleIspSheet(false, false);
      }
    }, 0);
  });

  document.addEventListener('click', (e) => {
    if (ispQuickSheet.classList.contains('open') && (!e.target || typeof e.target.closest !== 'function' || !e.target.closest('#ispQuickSheet'))) {
      toggleIspSheet(false, false);
    }
  });
}

document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (ispQuickSheet && ispQuickSheet.classList.contains('open')) {
    e.preventDefault();
    toggleIspSheet(false, true);
    return;
  }
  if (dismissMsgBox()) {
    e.preventDefault();
  }
});

// --- 同步与切换深色/浅色主题 (Component: createThemeManager) ---
const popupThemeManager = createThemeManager({
  toggleBtnId: 'btnThemeToggle',
  supportAuto: false,
  onNotify: (msg) => setMsg(msg, 'info', 1800)
});

const onPopupStorageChanged = (changes, area) => {
  if (area !== 'local') return;
  if (changes.isp) {
    syncIspDisplay(changes.isp.newValue);
  }
  if (changes.account) {
    currentAccount = typeof changes.account.newValue === 'string' ? changes.account.newValue : '';
    updateAccountDisplay();
  }
};
chrome.storage.onChanged.addListener(onPopupStorageChanged);

initVersionBadge();
initAccent();
initHoverTooltips();
refresh();

// 页面隐藏/关闭时清理计时器与事件监听
window.addEventListener('pagehide', () => {
  if (spinTimer) {
    clearTimeout(spinTimer);
    spinTimer = null;
  }
  if (deferredRefreshTimer) {
    clearTimeout(deferredRefreshTimer);
    deferredRefreshTimer = null;
  }
  if (ispFocusOutTimer) {
    clearTimeout(ispFocusOutTimer);
    ispFocusOutTimer = null;
  }
  if (statusRippleRaf && typeof cancelAnimationFrame === 'function') {
    cancelAnimationFrame(statusRippleRaf);
    statusRippleRaf = 0;
  }
  refreshCompleters = [];
  durationTicker.stop();
  logoutConfirmCtrl.reset();
  if (chrome.storage && chrome.storage.onChanged && typeof chrome.storage.onChanged.removeListener === 'function') {
    chrome.storage.onChanged.removeListener(onPopupStorageChanged);
  }
  if (privacyMask && privacyMask.destroy) privacyMask.destroy();
});

// pagehide 会销毁组件与监听器；若页面从 BFCache 恢复（persisted=true），直接重载恢复状态。
window.addEventListener('pageshow', (e) => {
  if (e && e.persisted) {
    window.location.reload();
  }
});
