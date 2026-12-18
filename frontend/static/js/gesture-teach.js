/* 学习模式 · 角度示教：进入/退出学习模式、读取当前角度、记录成第 N 组、演示记录的角度。 */
(() => {
  const panel = document.getElementById('teach-panel');
  if (!panel) return;

  const canControl = document.body.dataset.deviceControl === 'true';
  const btnEnter = document.getElementById('teach-enter');
  const btnExit = document.getElementById('teach-exit');
  const btnRead = document.getElementById('teach-read');
  const btnSave = document.getElementById('teach-save');
  const btnClear = document.getElementById('teach-clear');
  const curEl = document.getElementById('teach-current');
  const errEl = document.getElementById('teach-error');
  const statusEl = document.getElementById('teach-status');
  const groupsEl = document.getElementById('teach-groups');
  const nextNoEl = document.getElementById('teach-next-no');

  const STORE_KEY = 'robotArmTeachGroups.v1';
  const RESULT_HINTS = ['舵机角度', '已演示', '学习模式', '扭矩'];
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  let groups = [];
  try {
    const raw = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
    if (Array.isArray(raw)) {
      groups = raw.filter((g) => g && Array.isArray(g.angles) && g.angles.length === 6);
    }
  } catch (e) { groups = []; }

  let currentAngles = null;
  let runId = 0;

  function setError(text) {
    if (!errEl) return;
    errEl.hidden = !text;
    errEl.textContent = text || '';
  }

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text || '';
  }

  function saveGroups() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(groups)); } catch (e) {}
  }

  function nextNumber() {
    return groups.reduce((m, g) => Math.max(m, Number(g.id) || 0), 0) + 1;
  }

  function angleText(angles) {
    return '[' + angles.join(', ') + ']';
  }

  function showCurrent() {
    if (!curEl) return;
    curEl.innerHTML = '';
    const strong = document.createElement('strong');
    strong.textContent = '当前角度：';
    curEl.appendChild(strong);
    curEl.appendChild(document.createTextNode(currentAngles ? angleText(currentAngles) : '未读取'));
  }

  function parseAngles(message) {
    const m = /舵机角度\s*1-6\s*[:：]\s*\[([^\]]+)\]/.exec(message || '');
    if (!m) return null;
    const arr = m[1].split(',').map((s) => Number(s.trim()));
    if (arr.length !== 6 || arr.some((v) => !Number.isFinite(v))) return null;
    return arr;
  }

  async function readState() {
    try {
      const response = await fetch('/api/tasks/state', { cache: 'no-store' });
      if (response.ok) return await response.json();
    } catch (e) {}
    return {};
  }

  async function sendAction(action, args) {
    const response = await fetch('/api/tasks/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, args: args || {} }),
    });
    let data = {};
    try { data = await response.json(); } catch (e) {}
    if (!response.ok || data.accepted === false) {
      throw new Error(data.message || data.error || '动作未被接受');
    }
    return data;
  }

  async function waitResult(baseline, rid, timeoutMs = 20000) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      if (rid !== runId) return '';
      const state = await readState();
      const message = (state.message || '').trim();
      if (message && message !== baseline && RESULT_HINTS.some((h) => message.includes(h))
          && state.is_busy === false) {
        return message;
      }
      await sleep(300);
    }
    return '';
  }

  // 动作 → 读结果 的通用流程
  async function run(action, args) {
    const rid = ++runId;
    setError('');
    const before = await readState();
    const baseline = (before.message || '').trim();
    const data = await sendAction(action, args);
    setStatus('已发送：' + action + (data.command_seq != null ? ' · #' + data.command_seq : ''));
    const detail = await waitResult(baseline, rid);
    if (rid === runId && detail) setStatus(detail);
    return detail;
  }

  const rawEl = document.getElementById('teach-raw');

  async function refreshStateMessage() {
    const state = await readState();
    const raw = (state.message || '').trim();
    if (rawEl && raw) rawEl.textContent = '板子原始消息：' + raw;
  }

  function renderGroups() {
    if (!groupsEl) return;
    groupsEl.innerHTML = '';
    if (nextNoEl) nextNoEl.textContent = String(nextNumber());
    if (!groups.length) {
      const p = document.createElement('p');
      p.className = 'muted';
      p.textContent = '还没有记录的角度。进入学习模式 → 读取当前角度 → 点「记录为第 N 组」。';
      groupsEl.appendChild(p);
      return;
    }
    for (const g of groups) {
      const row = document.createElement('div');
      row.className = 'teach-group';
      row.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:6px 0;border-bottom:1px solid #eee;';

      const label = document.createElement('strong');
      label.textContent = '第 ' + g.id + ' 组';
      label.style.minWidth = '64px';

      const angles = document.createElement('code');
      angles.textContent = angleText(g.angles);
      angles.style.flex = '1';

      const play = document.createElement('button');
      play.type = 'button';
      play.className = 'button button-primary';
      play.textContent = '演示';
      play.addEventListener('click', async () => {
        try { await run('apply_pose', { joints: g.angles, label: String(g.id) }); }
        catch (err) { setError(err.message || String(err)); }
      });

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'button button-outline';
      del.textContent = '删除';
      del.addEventListener('click', () => {
        groups = groups.filter((x) => x.id !== g.id);
        saveGroups();
        renderGroups();
      });

      row.appendChild(label);
      row.appendChild(angles);
      row.appendChild(play);
      row.appendChild(del);
      groupsEl.appendChild(row);
    }
  }

  if (!canControl) {
    for (const b of [btnEnter, btnExit, btnRead, btnSave, btnClear]) {
      if (b) b.disabled = true;
    }
    setError('当前仅显示识别结果。请使用正式设备账号登录以控制机械臂。');
    renderGroups();
    showCurrent();
    return;
  }

  btnEnter.addEventListener('click', async () => {
    try { await run('learn_mode', {}); } catch (err) { setError(err.message || String(err)); }
  });
  btnExit.addEventListener('click', async () => {
    try { await run('learn_exit', {}); } catch (err) { setError(err.message || String(err)); }
  });
  btnRead.addEventListener('click', async () => {
    try {
      const detail = await run('read_servo', {});
      const angles = parseAngles(detail);
      if (angles) { currentAngles = angles; showCurrent(); }
      else if (detail && detail.includes('None')) {
        setError('学习模式下舵机读不到角度（全是 None）。请先点「退出学习模式（恢复扭矩）」，再点「读取当前角度」。');
      } else if (detail) setError('收到消息但没解析出角度：' + detail);
    } catch (err) { setError(err.message || String(err)); }
  });
  btnSave.addEventListener('click', () => {
    if (!currentAngles) { setError('请先点「读取当前角度」再记录。'); return; }
    setError('');
    const id = nextNumber();
    groups.push({ id, angles: currentAngles.slice(), at: Date.now() });
    saveGroups();
    renderGroups();
    setStatus('已记录第 ' + id + ' 组：' + angleText(currentAngles));
  });
  btnClear.addEventListener('click', () => {
    if (!groups.length) return;
    if (!window.confirm('清空全部 ' + groups.length + ' 组记录？')) return;
    groups = [];
    saveGroups();
    renderGroups();
    setStatus('已清空全部记录。');
  });

  renderGroups();
  showCurrent();
  refreshStateMessage();
  setInterval(refreshStateMessage, 1000);
})();
