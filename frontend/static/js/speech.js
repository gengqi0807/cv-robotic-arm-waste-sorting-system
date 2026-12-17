(() => {
  let generation = 0;
  const output = document.getElementById('speech-result');

  function newRequestId() {
    return globalThis.crypto?.randomUUID?.() ||
      ('req-' + Date.now() + '-' + Math.random().toString(16).slice(2));
  }

  // 把识别出的动作发给后端：后端排队，板子 main.py 轮询后执行
  async function runAction(action) {
    if (!action || action === 'asr') return null;
    if (action === 'start' || action === 'finish') {
      const body = {
        command: action,
        task_mode: 'continuous',
        request_id: newRequestId(),
      };
      if (action === 'finish') body.return_to_initial = true;
      const response = await fetch('/api/tasks/control', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      let data = {};
      try { data = await response.json(); } catch (e) {}
      if (!response.ok || data.accepted === false) {
        throw new Error(data.message || data.error || '动作未被接受');
      }
      return data;
    }
    const response = await fetch('/api/tasks/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, args: {} }),
    });
    let data = {};
    try { data = await response.json(); } catch (e) {}
    if (!response.ok || data.accepted === false) {
      throw new Error(data.message || data.error || '动作未被接受');
    }
    return data;
  }

  async function start() {
    const current = ++generation;
    output.textContent = '正在通过机械臂声卡录音（5秒），请面向设备说话…';
    try {
      const response = await fetch('/api/speech/recognize', { method: 'POST' });
      const result = await response.json();
      if (current !== generation) return;
      if (!response.ok) throw new Error(result.error || '识别失败');

      const text = (result.text || '').trim();
      if (!text) {
        output.textContent = result.error || '未识别到文字，请重试。';
        return;
      }
      const action = result.action || null;
      const label = result.label || action;
      if (!action) {
        output.textContent = `识别结果：${text}（未匹配到动作）`;
        return;
      }

      output.textContent = `识别结果：${text} → 正在执行：${label}`;
      try {
        await runAction(action);
        if (current !== generation) return;
        output.textContent = `识别结果：${text} → 已执行：${label}`;
      } catch (error) {
        output.textContent = `识别结果：${text} → 执行失败：${error.message}`;
      }
    } catch (error) {
      if (current === generation) output.textContent = error.message;
      throw error;
    }
  }

  function stop() {
    generation++;
    output.textContent = '已请求停止录音；已进入推理的请求结果将忽略。';
  }

  window.RobotSpeech = { start, stop };
  document.getElementById('speech-start').addEventListener('click', () => start().catch(() => {}));
  document.getElementById('speech-stop').addEventListener('click', () => {
    stop();
    fetch('/api/speech/stop', { method: 'POST' }).catch(() => {});
  });
})();
