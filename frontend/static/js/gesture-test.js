(() => {
  const video = document.getElementById('gesture-camera');
  const overlay = document.getElementById('gesture-landmarks');
  const edges = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[0,17],[17,18],[18,19],[19,20]];
  function drawHands(hands = []) {
    if (!overlay) return;
    overlay.width = video.videoWidth || 640;
    overlay.height = video.videoHeight || 480;
    const ctx = overlay.getContext('2d');
    ctx.clearRect(0, 0, overlay.width, overlay.height);
    overlay.hidden = !hands.length;
    for (const hand of hands) {
      if (hand.length !== 21) continue;
      const points = hand.map(p => [p[0] * overlay.width, p[1] * overlay.height]);
      ctx.strokeStyle = '#55efb1'; ctx.lineWidth = 3;
      for (const [a,b] of edges) { ctx.beginPath(); ctx.moveTo(...points[a]); ctx.lineTo(...points[b]); ctx.stroke(); }
      ctx.fillStyle = '#ffd166';
      for (const [x,y] of points) { ctx.beginPath(); ctx.arc(x,y,4,0,Math.PI*2); ctx.fill(); }
    }
  }
  const placeholder = document.getElementById('gesture-camera-placeholder');
  const startButton = document.getElementById('gesture-camera-start');
  const stopButton = document.getElementById('gesture-camera-stop');
  const cameraState = document.getElementById('gesture-camera-state');
  const errorBox = document.getElementById('gesture-test-error');
  const name = document.getElementById('gesture-result-name');
  const confidence = document.getElementById('gesture-result-confidence');
  const intent = document.getElementById('gesture-result-intent');
  const enable = document.getElementById('gesture-control-enable');
  const gestureControl = window.GestureControl ? new window.GestureControl(async (index, command) => {
    if(command === "stop") {
      window.RobotSpeech?.stop();
      await fetch("/api/speech/stop",{method:"POST"});
      const response=await fetch("/api/tasks/control",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({command:"finish",request_id:crypto.randomUUID()})});
      const result=await response.json(); if(!response.ok) throw new Error(result.message||result.error||"停止失败"); return;
    }
    if(index===4){ await window.RobotSpeech.start(); return; }
    const response = await fetch('/api/tasks/state', {cache:'no-store'});
    const state = await response.json();
    if (!response.ok || !state.device_online || state.is_busy || !['idle','finished'].includes(state.task_state) || state.robot_state !== 'idle') {
      throw new Error(state.error || '设备未空闲或未连接');
    }
    const url = index < 2 ? '/api/tasks/control' : '/api/tasks/action';
    const payload = index < 2 ? {command:'start',task_mode:index === 0 ? 'continuous':'single',request_id:crypto.randomUUID()} :
      {action:index === 2 ? 'stack':'carry',args:{}};
    const sent = await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const result = await sent.json();
    if (!sent.ok || !result.accepted) throw new Error(result.error || result.message || '命令未接受');
  }, (control, message) => {
    document.getElementById('gesture-selected-feature').textContent = control.features[control.index];
    document.getElementById('gesture-control-message').textContent = message;
  }) : null;
  enable?.addEventListener('change', () => {
    gestureControl.reset();
    gestureControl.enabled = enable.checked && !enable.disabled;
    document.getElementById('gesture-control-message').textContent = gestureControl.enabled ? '控制已启用，握拳启动，张掌停止。' : '设备控制已关闭。';
  });
  const mapping = {
    previous_feature: '上一功能', next_feature: '下一功能',
    stop: '停止', start: '启动（测试映射）',
  };
  let stream;
  let active = false;
  let timer;
  let aborter;
  let generation = 0;
  let stableLabel = null;
  let stableCount = 0;

  function stop(message = '测试已停止') {
    active = false;
    generation++;
    clearTimeout(timer);
    aborter?.abort();
    aborter = null;
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    video.hidden = true;
    drawHands();
    placeholder.hidden = false;
    startButton.disabled = false;
    stopButton.disabled = true;
    cameraState.textContent = message;
    name.textContent = '测试已停止';
    confidence.textContent = '—';
    intent.textContent = '—';
    stableLabel = null;
    stableCount = 0;
    gestureControl?.reset();
  }

  async function encodeFrame() {
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 640 / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
    return await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.75));
  }

  async function poll(current) {
    if (!active || current !== generation) return;
    if (!video.videoWidth || !video.videoHeight) {
      timer = setTimeout(() => poll(current), 200);
      return;
    }
    const controller = new AbortController();
    aborter = controller;
    const timeout = setTimeout(() => controller.abort(), 65000);
    try {
      const blob = await encodeFrame();
      if (!blob || blob.size > 1024 * 1024) throw new Error('当前画面压缩失败或超过 1 MB。');
      if (!active || current !== generation) return;
      const response = await fetch('/api/gesture/recognize', {
        method: 'POST', headers: {'Content-Type': 'image/jpeg'}, body: blob,
        cache: 'no-store', signal: controller.signal,
      });
      const result = await response.json();
      if (!active || current !== generation) return;
      if (!response.ok) throw new Error(result.error || '手势识别服务不可用。');
      drawHands(result.landmarks);
      cameraState.textContent = result.hands ? '识别中 · 已检测到手部关节' : '识别中 · 等待手部进入画面';
      const label = result.gesture === 'unknown' ? null : result.gesture;
      stableCount = label && label === stableLabel ? stableCount + 1 : label ? 1 : 0;
      stableLabel = label;
      if (label && stableCount >= 2) {
        name.textContent = `${result.gesture_name}（${label}）`;
        confidence.textContent = `置信度 ${(Number(result.confidence) * 100).toFixed(1)}% · ${result.inference_ms} ms`;
        intent.textContent = mapping[result.intent] || '无操作映射';
        gestureControl?.accept(result.intent);
      } else if (label) {
        name.textContent = `确认中：${result.gesture_name}`;
        confidence.textContent = '请保持手势稳定';
        intent.textContent = '—';
      } else {
        await gestureControl?.accept(null);
        name.textContent = result.hands ? '未稳定识别' : '未检测到手';
        confidence.textContent = result.candidate
          ? `候选：${result.candidate} · ${(Number(result.confidence) * 100).toFixed(1)}%`
          : '请在画面中保持单手静止';
        intent.textContent = '—';
      }
      errorBox.hidden = true;
    } catch (error) {
      if (!active || current !== generation) return;
      errorBox.textContent = error.name === 'AbortError' ? '识别请求超时，请重新开启测试。' : error.message;
      errorBox.hidden = false;
      stop('识别服务异常');
      return;
    } finally {
      clearTimeout(timeout);
    }
    if (active && current === generation) timer = setTimeout(() => poll(current), 500);
  }

  async function start() {
    if (startButton.disabled || active) return;
    const current = ++generation;
    errorBox.hidden = true;
    name.textContent = '等待识别';
    confidence.textContent = '—';
    intent.textContent = '—';
    if (!navigator.mediaDevices?.getUserMedia) {
      errorBox.textContent = '请使用 HTTPS 或 localhost/127.0.0.1 页面访问电脑摄像头。';
      errorBox.hidden = false;
      return;
    }
    startButton.disabled = true;
    stopButton.disabled = false;
    cameraState.textContent = '等待浏览器摄像头授权';
    try {
      const camera = await navigator.mediaDevices.getUserMedia({audio: false,
        video: {facingMode: 'user', width: {ideal: 640}, height: {ideal: 480}}});
      if (current !== generation || document.hidden) {
        camera.getTracks().forEach(track => track.stop());
        if (current === generation) stop('页面已隐藏');
        return;
      }
      stream = camera;
      video.srcObject = camera;
      video.hidden = false;
      placeholder.hidden = true;
      await video.play();
      if (current !== generation) return;
      active = true;
      stopButton.disabled = false;
      cameraState.textContent = '识别已启动，请保持单手静止';
      for (const track of camera.getVideoTracks()) track.addEventListener('ended', () => {
        if (stream === camera) stop('摄像头已断开');
      });
      poll(current);
    } catch (error) {
      if (current !== generation) return;
      stop('摄像头未开启');
      const reasons = {NotAllowedError: '请在浏览器中允许使用电脑摄像头。',
        NotFoundError: '未找到可用电脑摄像头。', NotReadableError: '电脑摄像头可能正被其他程序占用。'};
      errorBox.textContent = reasons[error.name] || `无法开启电脑摄像头：${error.message}`;
      errorBox.hidden = false;
    }
  }

  startButton.addEventListener('click', start);
  stopButton.addEventListener('click', () => stop());
  window.addEventListener('pagehide', () => stop('页面已关闭'));
  document.addEventListener('visibilitychange', () => { if (document.hidden) stop('页面已隐藏'); });
  start();
})();
