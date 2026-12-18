/* 手势测试页 · 已实现功能按钮：直接下发 /api/tasks/action，并把板子回传的结果显示出来。 */
(() => {
  const grid = document.getElementById('feature-actions');
  const learnGrid = document.getElementById('learn-actions');
  const log = document.getElementById('feature-log');
  const error = document.getElementById('feature-error');
  if (!grid && !learnGrid) return;

  const buttons = Array.from(document.querySelectorAll('#feature-actions .feature-action, #learn-actions .feature-action'));
  const canControl = document.body.dataset.deviceControl === 'true';
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // 只认“动作结果”类消息；“任务运行中…”“人脸观察位…”等状态提示不算。
  const RESULT_HINTS = ['舵机角度', '蜂鸣器响了一声', 'RGB 灯', '摆动完成', '跳舞动作完成',
    '叠罗汉完成', '叠罗汉已中断', '叠罗汉失败', '积木搬运工完成', '积木搬运工已中断', '积木搬运工失败',
    '已回到识别位', '动作完成', '学习模式', '扭矩'];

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

  async function waitResult(baseline, timeoutMs = 20000) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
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

  if (!canControl) {
    setError('当前仅显示识别结果。请使用正式设备账号登录以控制机械臂。');
    return;
  }

  for (const button of buttons) {
    button.disabled = false;
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      const name = button.querySelector('strong')?.textContent || button.dataset.action;
      setError('');
      for (const b of buttons) b.disabled = true;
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
        if (!response.ok || data.accepted === false) {
          throw new Error(data.message || data.error || '动作未被接受');
        }
        const sent = '已发送：' + name + ' · #' + (data.command_seq ?? '');
        showLog(sent);
        const detail = await waitResult(baseline);
        if (detail) showLog(sent + '\n' + detail);
      } catch (err) {
        setError(err.message || String(err));
      } finally {
        for (const b of buttons) b.disabled = false;
      }
    });
  }
})();
