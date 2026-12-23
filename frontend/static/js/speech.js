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

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  async function readMessage() {
    try {
      const response = await fetch('/api/tasks/state', { cache: 'no-store' });
      if (response.ok) {
        const state = await response.json();
        return (state.message || '').trim();
      }
    } catch (e) {}
    return '';
  }

  // 动作执行完后，板子会把结果写进 message（例如“舵机角度 1-6: [...]”）。
  // 这里轮询 /api/tasks/state，拿到就显示在“已执行”后面。
  // baseline = 执行前的旧消息（上一个动作留下的粘性消息），必须忽略，
  // 否则刚点完新动作、板子还没开始时就会把旧消息当成本次结果。
  async function waitResult(baseline = '', timeoutMs = 15000) {
    const started = Date.now();
    let seen = '';
    // 只认“动作结果”类的消息（白名单）；「任务运行中，正在识别…」「人脸观察位…」等状态提示都不算结果
    const RESULT_HINTS = ['舵机角度', '蜂鸣器响了一声', 'RGB 灯', '摆动完成', '跳舞动作完成',
      '叠罗汉完成', '叠罗汉已中断', '叠罗汉失败', '积木搬运工完成', '积木搬运工已中断', '积木搬运工失败',
      '已回到识别位', '动作完成'];
    while (Date.now() - started < timeoutMs) {
      try {
        const response = await fetch('/api/tasks/state', { cache: 'no-store' });
        if (response.ok) {
          const state = await response.json();
          const message = (state.message || '').trim();
          if (message && message !== baseline && RESULT_HINTS.some((h) => message.includes(h))) seen = message;
          if (seen && state.is_busy === false) return seen;
        }
      } catch (e) {}
      await sleep(300);
    }
    return seen;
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
        const baseline = await readMessage();
        await runAction(action);
        if (current !== generation) return;
        output.textContent = `识别结果：${text} → 已执行：${label}`;
        const detail = await waitResult(baseline);
        if (current !== generation) return;
        if (detail) output.textContent += `｜${detail}`;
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
