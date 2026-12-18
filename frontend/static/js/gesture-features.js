/* 手势测试页 · 已实现功能按钮：直接下发 /api/tasks/action，并把板子回传的结果显示出来。 */
(() => {
  const log = document.getElementById('feature-log');
  const error = document.getElementById('feature-error');
  const cancel = document.getElementById('feature-cancel');
  if (!document.getElementById('feature-actions') && !document.getElementById('learn-actions')) return;

  const buttons = Array.from(document.querySelectorAll('#feature-actions .feature-action, #learn-actions .feature-action'));
  const canControl = document.body.dataset.deviceControl === 'true';
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // 只认“动作结果”类消息；“任务运行中…”“人脸观察位…”等状态提示不算。
  const RESULT_HINTS = ['舵机角度', '蜂鸣器响了一声', 'RGB 灯', '摆动完成', '跳舞动作完成',
    '叠罗汉完成', '叠罗汉已中断', '叠罗汉失败', '积木搬运工完成', '积木搬运工已中断', '积木搬运工失败',
    '已回到识别位', '动作完成', '学习模式', '扭矩', '已恢复'];

  let runId = 0;   // 每次点击/取消都会变；旧的等待看到 runId 变了就立刻退出

  function setButtons(disabled) {
    for (const b of buttons) b.disabled = disabled;
  }

  function setError(text) {
    if (!error) return;
    error.hidden = !text;
    error.textContent = text || '';
  }

  function showLog(text) {
    if (!log) return;
    log.hidden = false;
    log.textContent = text;
  }

  async function readState() {
    try {
      const response = await fetch('/api/tasks/state', { cache: 'no-store' });
      if (response.ok) return await response.json();
    } catch (e) {}
    return {};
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

  if (cancel) {
    cancel.addEventListener('click', () => {
      runId += 1;                 // 让正在等待的旧请求立刻放弃
      setError('');
      setButtons(false);
      showLog('已停止等待（机械臂动作不受影响）。');
    });
  }

  const stopBtn = document.getElementById('feature-stop');

  async function stopCurrent() {
    setError('');
    const state = await readState();
    const taskState = state.task_state;
    if (taskState !== 'running' && taskState !== 'paused') {
      setError('当前没有正在执行的任务（状态：' + (taskState || '未知') + '）。');
      return;
    }
    const requestId = globalThis.crypto?.randomUUID?.() ||
      ('req-' + Date.now() + '-' + Math.random().toString(16).slice(2));
    const response = await fetch('/api/tasks/control', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        command: 'finish',
        task_mode: state.task_mode === 'single' ? 'single' : 'continuous',
        request_id: requestId,
        return_to_initial: true,
      }),
    });
    let data = {};
    try { data = await response.json(); } catch (e) {}
    if (!response.ok || data.accepted === false) {
      throw new Error(data.message || data.error || '停止请求未被接受');
    }
    runId += 1;               // 取消之前的等待
    setButtons(false);        // 恢复可点，可立即重新开始
    let text = '已发送停止请求 · #' + (data.command_seq ?? '') + '\n等待机械臂结束当前动作并回到初始位…';
    showLog(text);
    for (let i = 0; i < 60; i++) {
      await sleep(500);
      const s = await readState();
      const msg = (s.message || '').trim();
      if ((s.task_state === 'finished' || s.task_state === 'idle') && !s.reset_pending) {
        text = '已结束 · 状态 ' + s.task_state + (msg ? '\n' + msg : '');
        break;
      }
    }
    showLog(text);
  }

  if (stopBtn) {
    if (canControl) stopBtn.disabled = false;
    stopBtn.addEventListener('click', () => {
      stopCurrent().catch((err) => setError(err.message || String(err)));
    });
  }

  if (!canControl) {
    setError('当前仅显示识别结果。请使用正式设备账号登录以控制机械臂。');
    return;
  }

  for (const button of buttons) {
    button.disabled = false;
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      const rid = ++runId;
      const name = button.querySelector('strong')?.textContent || button.dataset.action;
      setError('');
      setButtons(true);
      try {
        const before = await readState();
        const baseline = (before.message || '').trim();
        const response = await fetch('/api/tasks/action', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: button.dataset.action, args: {} }),
        });
        let data = {};
        try { data = await response.json(); } catch (e) {}
        if (rid !== runId) return;
        if (!response.ok || data.accepted === false) {
          throw new Error(data.message || data.error || '动作未被接受');
        }
        const sent = '已发送：' + name + ' · #' + (data.command_seq ?? '');
        showLog(sent);
        const detail = await waitResult(baseline, rid);
        if (rid === runId && detail) showLog(sent + '\n' + detail);
      } catch (err) {
        if (rid === runId) setError(err.message || String(err));
      } finally {
        if (rid === runId) setButtons(false);
      }
    });
  }
})();
