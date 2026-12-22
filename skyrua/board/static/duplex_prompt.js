'use strict';
// Minimal SkyRUA control bar: Prompt input + endpoint selector + ONLY two buttons: 开始 / 中断.
// One click starts continuous execution immediately (no second confirmation); if already running,
// clicking 开始 hot-updates the goal in place. Clicking 中断 stops everything immediately.
(function () {
  const bar = document.getElementById('duplex-bar');
  if (!bar) return;
  document.body.classList.add(document.getElementById('columns') ? 'dp-board' : 'dp-lobby');

  const HIST_KEY = 'skyrua_duplex_prompt_history_v1';
  const DRAFT_KEY = 'skyrua_duplex_prompt_draft_v1';
  const runMatch = location.pathname.match(/^\/s\/([^/]+)\//);
  const currentRunId = runMatch ? decodeURIComponent(runMatch[1]) : null;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function loadHistory() {
    try {
      const arr = JSON.parse(localStorage.getItem(HIST_KEY) || '[]');
      return Array.isArray(arr) ? arr.slice(0, 6) : [];
    } catch (_) {
      return [];
    }
  }

  function saveHistory(text) {
    const t = String(text || '').trim();
    if (!t) return;
    const next = [t, ...loadHistory().filter((x) => x !== t)].slice(0, 6);
    try { localStorage.setItem(HIST_KEY, JSON.stringify(next)); } catch (_) {}
    renderHistory();
  }

  async function api(method, subpath, body, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs || 15000);
    try {
      const opts = {
        method,
        credentials: 'same-origin',
        headers: {},
        signal: ctrl.signal,
      };
      if (body !== undefined) {
        opts.headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(body);
      }
      const res = await fetch('/api/duplex/' + subpath, opts);
      let data = {};
      try { data = await res.json(); } catch (_) { data = { error: 'HTTP ' + res.status }; }
      if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  const mainRow = el('div', 'dp-main');
  const input = el('textarea', 'dp-input');
  input.rows = 1;
  input.placeholder = '输入指令，点「开始」（或 Ctrl+Enter）立即持续执行，直到点「中断」…';
  try { input.value = sessionStorage.getItem(DRAFT_KEY) || ''; } catch (_) {}
  input.addEventListener('input', () => {
    try { sessionStorage.setItem(DRAFT_KEY, input.value); } catch (_) {}
  });

  const epSelect = el('select', 'dp-select');
  epSelect.title = '切换模型端点';

  const EFFORT_LABELS = { off: '关', low: '低', medium: '中', high: '高' };
  const effortSelect = el('select', 'dp-select dp-effort');
  effortSelect.title = '调节当前模型思考强度（本地 Qwen4 与 HexaFuture 6.3 均支持，下一拍生效）';
  for (const [val, lbl] of Object.entries(EFFORT_LABELS)) {
    const opt = el('option', '', '思考: ' + lbl);
    opt.value = val;
    effortSelect.appendChild(opt);
  }

  const MODE_KEY = 'skyrua_duplex_mode_v1';
  const MODE_LABELS = {
    standard: '模式: 默认',
    rua_fused: '模式: 选择性融合(推荐)',
    rua_single: '模式: RUA单路流式',
    rua_duplex: '模式: RUA双路观察',
  };
  const modeSelect = el('select', 'dp-select dp-mode');
  modeSelect.title = '选择执行模式（融合 ruaskydive：默认 / 选择性融合 / RUA单路 / RUA双路本地44ms观察）';
  for (const [val, lbl] of Object.entries(MODE_LABELS)) {
    const opt = el('option', '', lbl);
    opt.value = val;
    modeSelect.appendChild(opt);
  }
  try {
    const savedMode = localStorage.getItem(MODE_KEY);
    if (savedMode && MODE_LABELS[savedMode]) modeSelect.value = savedMode;
  } catch (_) {}
  modeSelect.addEventListener('change', () => {
    try { localStorage.setItem(MODE_KEY, modeSelect.value); } catch (_) {}
    setMsg('已切换执行模式: ' + (MODE_LABELS[modeSelect.value] || modeSelect.value) + '（下次启动生效）');
  });

  const actions = el('div', 'dp-actions');
  const btnStart = el('button', 'dp-btn dp-primary', '开始');
  btnStart.type = 'button';

  const btnStop = el('button', 'dp-btn dp-stop', '中断');
  btnStop.type = 'button';

  const btnReset = el('button', 'dp-btn', '复位');
  btnReset.type = 'button';
  btnReset.title = '一键中断、解除保护、抬高并回到 FR3 默认初始位姿 READY_Q';

  actions.append(btnStart, btnStop, btnReset);
  mainRow.append(input, epSelect, effortSelect, modeSelect, actions);

  const statusRow = el('div', 'dp-status');
  const pillEp = el('span', 'dp-pill', '端点: …');
  const pillFr3 = el('span', 'dp-pill', 'FR3: …');
  const pillRun = el('span', 'dp-pill', '空闲');
  const pillCam = el('span', 'dp-pill mono', '相机: --');
  const msgSpan = el('span', 'dp-msg grow', '');
  const toggleLink = el('button', 'dp-link', '详情 ▾');
  toggleLink.type = 'button';
  statusRow.append(pillEp, pillFr3, pillRun, pillCam, msgSpan, toggleLink);

  const histRow = el('div', 'dp-history');
  histRow.append(el('span', 'muted', '最近:'));

  const drawer = el('div', 'dp-drawer');
  drawer.hidden = true;
  const drawerHead = el('div', 'dp-drawer-head');
  const drawerMeta = el('span', 'muted grow', '');
  drawerHead.append(el('b', '', '执行记录'), drawerMeta);
  const thinkHead = el('div', 'dp-think-head', '思维链');
  const thinkPre = el('pre', 'dp-think', '暂无。');
  const codePre = el('pre', 'dp-code', '暂无输出。');
  const traceList = el('ol', 'dp-trace');
  traceList.hidden = true;
  drawer.append(drawerHead, thinkHead, thinkPre, codePre, traceList);

  const camsRow = el('div', 'dp-cams');
  // Show live dual cameras by default on lobby (session page /s/<run>/ already has a large camera stage)
  camsRow.hidden = !!currentRunId;
  const camImgs = {};
  const camLabels = {};
  ['external', 'wrist'].forEach((camName) => {
    const card = el('div', 'dp-cam-card');
    const img = el('img');
    img.alt = camName;
    img.draggable = false;
    const lbl = el('span', 'dp-cam-label', camName + ' · 加载中…');
    card.append(img, lbl);
    card.addEventListener('click', () => {
      if (!img.src) return;
      const overlay = el('div', 'dp-cam-zoom');
      const big = el('img');
      big.src = img.src;
      overlay.append(big);
      overlay.addEventListener('click', () => overlay.remove());
      document.body.append(overlay);
    });
    camImgs[camName] = img;
    camLabels[camName] = lbl;
    camsRow.append(card);
  });

  bar.append(mainRow, statusRow, camsRow, histRow, drawer);

  let camLoading = {};
  function fmtClock(d) {
    const pad = (n, w) => String(n).padStart(w || 2, '0');
    return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds()) + '.' + pad(d.getMilliseconds(), 3);
  }
  function refreshCameras() {
    if (camsRow.hidden || document.hidden) return;
    const ts = Date.now();
    ['external', 'wrist'].forEach((camName) => {
      if (camLoading[camName]) return;
      camLoading[camName] = true;
      const next = new Image();
      next.onload = () => {
        camImgs[camName].src = next.src;
        camLabels[camName].textContent = camName + ' · ' + fmtClock(new Date());
        camLoading[camName] = false;
      };
      next.onerror = () => {
        camLabels[camName].textContent = camName + ' · 无画面';
        camLoading[camName] = false;
      };
      next.src = '/api/duplex/v1/skyrua/camera/' + camName + '.jpg?t=' + ts;
    });
  }

  let loopRunning = false;
  let lastRunStatus = '';

  function setMsg(text, isErr) {
    msgSpan.textContent = text || '';
    msgSpan.className = 'dp-msg grow' + (isErr ? ' err' : '');
  }

  function openDrawer(open) {
    drawer.hidden = !open;
    toggleLink.textContent = open ? '收起 ▴' : '详情 ▾';
  }

  toggleLink.addEventListener('click', () => openDrawer(drawer.hidden));

  function renderHistory() {
    while (histRow.children.length > 1) histRow.lastChild.remove();
    const list = loadHistory();
    histRow.hidden = list.length === 0;
    list.forEach((item) => {
      const chip = el('button', 'dp-chip', item);
      chip.type = 'button';
      chip.title = item;
      chip.addEventListener('click', () => {
        input.value = item;
        try { sessionStorage.setItem(DRAFT_KEY, input.value); } catch (_) {}
        input.focus();
      });
      histRow.append(chip);
    });
  }

  function extractCode(turn) {
    if (!turn || !turn.arguments) return '';
    try {
      const args = JSON.parse(turn.arguments);
      return args.code || args.summary || '';
    } catch (_) {
      return turn.arguments;
    }
  }

  // The model's reasoning: what it is thinking right now, or else what it thought before its last answer.
  function renderThinking(run, last) {
    const live = run.running && run.live && run.live.thinking ? run.live : null;
    const turn = live || last;
    const stick = thinkPre.scrollTop + thinkPre.clientHeight >= thinkPre.scrollHeight - 8;
    thinkHead.textContent = '思维链' + (turn ? ' #' + turn.turn : '') + (live ? ' · 思考中…' : '');
    if (turn && turn.thinking) thinkPre.textContent = turn.thinking;
    else if (last && last.reasoning_effort === 'off') thinkPre.textContent = '当前端点 ' + last.endpoint + ' 关闭了思考；把上方「思考」下拉框调为 低/中/高 即可输出思维链。';
    else thinkPre.textContent = last ? '这一轮模型没有输出思维链。' : '暂无。';
    if (stick) thinkPre.scrollTop = thinkPre.scrollHeight;
  }

  function renderRunSnapshot(run) {
    if (!run) return;
    const st = run.status || 'idle';
    loopRunning = !!run.running;
    const tick = run.total_turns ? (' #' + run.total_turns) : '';
    const hz = run.last_loop_hz ? (' · ' + run.last_loop_hz + 'Hz') : '';
    const elp = run.elapsed_s ? (' · ' + run.elapsed_s + 's') : '';
    const labelMap = {
      idle: '空闲',
      starting: '启动中',
      waiting_session: '等待会话',
      waiting_cameras: '等待相机',
      running: '执行中',
      halted: '已中断',
      fault_reflex: '碰撞保护已停',
      fault_held: '已安全锁定',
      error: '出错',
      planned: '已规划',
      finished: '已完成',
      turn_limit: '已停止',
    };
    pillRun.textContent = (labelMap[st] || st) + tick + hz + elp;
    pillRun.className = 'dp-pill' + ((st === 'error' || st === 'fault_reflex' || st === 'fault_held') ? ' err' : loopRunning ? ' warn' : '');

    if (run.last_cam_ts) {
      const fms = run.last_cam_fetch_ms != null ? (' ' + run.last_cam_fetch_ms + 'ms') : '';
      pillCam.textContent = '相机: ' + run.last_cam_ts + fms;
      pillCam.className = 'dp-pill mono' + (loopRunning ? ' ok' : '');
    }

    const turns = Array.isArray(run.turns) ? run.turns : [];
    const last = turns.length ? turns[turns.length - 1] : null;
    renderThinking(run, last);
    if (last) {
      const code = extractCode(last);
      const execFlag = last.executed ? (last.code_ok === false ? '出错(续跑)' : '已执行') : '未执行';
      drawerMeta.textContent = [
        '#' + last.turn,
        last.wall_ts ? ('cam@' + last.wall_ts) : '',
        last.endpoint || '',
        last.e2e_ms ? (last.e2e_ms + 'ms') : '',
        last.hz ? (last.hz + 'Hz') : '',
        execFlag,
      ].filter(Boolean).join(' · ');
      const lines = [];
      if (run.goal) lines.push('# Goal: ' + run.goal);
      if (run.run_id) lines.push('# Session: ' + run.run_id);
      if (last.text) lines.push('# Text: ' + last.text);
      if (code) lines.push('\n' + code);
      if (last.result_preview) lines.push('\n# Result: ' + last.result_preview);
      if (last.error) lines.push('\n# Error: ' + last.error);
      codePre.textContent = lines.join('\n');

      const recent = turns.slice(-6).reverse();
      traceList.hidden = recent.length < 2;
      traceList.replaceChildren(...recent.map((t) => {
        const c = extractCode(t).replace(/\s+/g, ' ').slice(0, 90);
        const tag = t.executed ? (t.code_ok === false ? '[ERR]' : '[RUN]') : '[PLAN]';
        const li = el('li', '', '#' + t.turn + ' ' + tag + ' ' + (t.wall_ts || '') + ' ' + (t.e2e_ms || '?') + 'ms · ' + (c || t.tool || '(text)'));
        if (t.thinking) li.append(el('div', 'dp-trace-think', t.thinking));
        return li;
      }));
    } else if (run.error) {
      drawerMeta.textContent = '错误';
      codePre.textContent = run.error;
      traceList.hidden = true;
    }

    if (st !== lastRunStatus && (st === 'running' || st === 'error' || st === 'fault_reflex' || st === 'fault_held')) {
      openDrawer(true);
    }
    lastRunStatus = st;
  }

  const epEffortMap = {};
  function formatEpPill(name, eff) {
    const elbl = EFFORT_LABELS[eff || 'off'] || (eff || 'off');
    return '端点: ' + (name || '?') + ' · 思考:' + elbl;
  }

  async function refreshEndpoints() {
    try {
      const data = await api('GET', 'v1/duplex/endpoints', undefined, 5000);
      const list = Array.isArray(data.endpoints) ? data.endpoints : [];
      const active = data.active || '';
      for (const e of list) {
        epEffortMap[e.name] = (e.reasoning_effort || 'off').toLowerCase();
      }
      const sig = list.map((e) => e.name + ':' + (e.has_key ? 1 : 0)).join(',');
      if (epSelect.dataset.sig !== sig) {
        epSelect.dataset.sig = sig;
        epSelect.replaceChildren(...list.map((e) => {
          const opt = el('option', '', e.name);
          opt.value = e.name;
          opt.title = e.model;
          return opt;
        }));
      }
      if (active && document.activeElement !== epSelect && epSelect.value !== active) epSelect.value = active;
      const curEff = epEffortMap[active] || 'off';
      if (document.activeElement !== effortSelect && EFFORT_LABELS[curEff]) effortSelect.value = curEff;
      pillEp.textContent = formatEpPill(active, curEff);
      pillEp.className = 'dp-pill ok';
    } catch (_) {
      pillEp.textContent = 'Duplex 离线';
      pillEp.className = 'dp-pill err';
    }
  }

  epSelect.addEventListener('change', async () => {
    const name = epSelect.value;
    if (!name) return;
    try {
      const res = await api('POST', 'v1/duplex/endpoints/switch', { name }, 10000);
      const epObj = (res && (res.endpoint || res.active_endpoint)) || {};
      const eff = (epObj.reasoning_effort || epEffortMap[name] || 'off').toLowerCase();
      epEffortMap[name] = eff;
      if (EFFORT_LABELS[eff]) effortSelect.value = eff;
      pillEp.textContent = formatEpPill(name, eff);
      pillEp.className = 'dp-pill ok';
      setMsg('已切换端点: ' + name + '（思考: ' + (EFFORT_LABELS[eff] || eff) + '）');
    } catch (err) {
      setMsg('切换失败: ' + err.message, true);
      refreshEndpoints();
    }
  });

  effortSelect.addEventListener('change', async () => {
    const name = epSelect.value;
    const effort = effortSelect.value;
    if (!name || !effort) return;
    try {
      const res = await api('POST', 'v1/duplex/endpoints/switch', { name, reasoning_effort: effort }, 10000);
      const epObj = (res && (res.endpoint || res.active_endpoint)) || {};
      const eff = (epObj.reasoning_effort || effort).toLowerCase();
      epEffortMap[name] = eff;
      pillEp.textContent = formatEpPill(name, eff);
      pillEp.className = 'dp-pill ok';
      setMsg('已调整 ' + name + ' 思考强度为「' + (EFFORT_LABELS[eff] || eff) + '」（下一拍生效）');
    } catch (err) {
      setMsg('思考强度设置失败: ' + err.message, true);
      refreshEndpoints();
    }
  });

  async function refreshStatus() {
    try {
      const st = await api('GET', 'v1/skyrua/status', undefined, 5000);
      const ep = st.active_endpoint;
      if (ep && ep.name) {
        const eff = (ep.reasoning_effort || 'off').toLowerCase();
        epEffortMap[ep.name] = eff;
        pillEp.textContent = formatEpPill(ep.name, eff);
        pillEp.className = 'dp-pill ok';
        if (document.activeElement !== epSelect && epSelect.value !== ep.name) {
          epSelect.value = ep.name;
        }
        if (document.activeElement !== effortSelect && EFFORT_LABELS[eff] && effortSelect.value !== eff) {
          effortSelect.value = eff;
        }
      }
      const fr = st.franka || {};
      const boardRobots = (st.board && st.board.robots) || [];
      const frInfo = boardRobots.find((r) => r.name === 'fr3') || {};
      if (!fr.reachable) {
        pillFr3.textContent = 'FR3: 离线';
        pillFr3.className = 'dp-pill err';
      } else if (frInfo.moving) {
        pillFr3.textContent = 'FR3: 运动中';
        pillFr3.className = 'dp-pill warn';
      } else {
        pillFr3.textContent = 'FR3: 空闲';
        pillFr3.className = 'dp-pill ok';
      }
      if (st.agent_run) renderRunSnapshot(st.agent_run);
    } catch (err) {
      pillEp.textContent = 'Duplex 离线';
      pillEp.className = 'dp-pill err';
      setMsg(err.message, true);
    }
  }

  async function onStart() {
    const goal = input.value.trim();
    if (!goal) {
      setMsg('请先输入指令', true);
      input.focus();
      return;
    }
    saveHistory(goal);
    openDrawer(true);
    try {
      if (loopRunning) {
        const res = await api('POST', 'v1/skyrua/goal', { goal, sync_duplex: true }, 10000);
        setMsg('已切换目标 (#' + res.goal_seq + '，下一拍生效)');
        refreshStatus();
        return;
      }
      setMsg('启动中…');
      const payload = {
        robot: 'fr3',
        goal,
        allow_code: true,
        continuous: true,
        max_turns: 0,
        loop_interval_ms: 50,
        reset_every_turns: 12,
        stop_on_finish: false,
        wait: false,
        mode: modeSelect.value || 'standard',
      };
      if (currentRunId) payload.run_id = currentRunId;
      const res = await api('POST', 'v1/skyrua/run', payload, 15000);
      renderRunSnapshot(res);
      setMsg('已开始持续执行');
      refreshStatus();
    } catch (err) {
      setMsg('启动失败: ' + err.message, true);
    }
  }

  async function onStop() {
    try {
      const res = await api('POST', 'v1/skyrua/halt', { reason: 'skyrua_web_halt' }, 10000);
      setMsg('已中断' + (res.board_halted ? '（已发送停止）' : ''));
      refreshStatus();
    } catch (err) {
      setMsg('中断失败: ' + err.message + ' — 如机械臂仍在动请按急停！', true);
    }
  }

  async function onReset() {
    btnReset.disabled = true;
    try {
      setMsg('正在复位（抬高并回到 READY_Q）…');
      const res = await api('POST', 'v1/skyrua/reset', { reason: 'skyrua_web_reset', stop_session: true }, 60000);
      const pos = Array.isArray(res.xyz) ? (' xyz=[' + res.xyz.join(', ') + ']') : '';
      setMsg('已复位到原位' + pos + (res.recovered ? '（已解除保护）' : ''));
      if (currentRunId) {
        window.location.href = '/';
        return;
      }
      refreshStatus();
    } catch (err) {
      setMsg('复位失败: ' + err.message, true);
    } finally {
      btnReset.disabled = false;
    }
  }

  btnStart.addEventListener('click', onStart);
  btnStop.addEventListener('click', onStop);
  btnReset.addEventListener('click', onReset);
  input.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      onStart();
    }
  });

  renderHistory();
  refreshEndpoints().then(refreshStatus);
  refreshCameras();
  let lastTick = 0;
  let lastCamTick = 0;
  setInterval(() => {
    if (document.hidden) return;
    const now = Date.now();
    const interval = loopRunning ? 1000 : 2500;
    if (now - lastTick >= interval) {
      lastTick = now;
      refreshStatus();
    }
    const camInterval = loopRunning ? 500 : 1200;
    if (now - lastCamTick >= camInterval) {
      lastCamTick = now;
      refreshCameras();
    }
  }, 250);
})();
