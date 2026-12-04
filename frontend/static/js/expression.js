const actionSelect = document.querySelector('#action-id');
const enabledSwitch = document.querySelector('#expression-enabled');
const preview = document.querySelector('#expression-preview');
const liveStatus = document.querySelector('#expression-live-status');
const badge = document.querySelector('#status-badge');
const cameraStatus = document.querySelector('#expression-camera-status');
const cameraIndicator = document.querySelector('#expression-camera-indicator');
const smileCount = document.querySelector('#expression-smile-count');
const message = document.querySelector('#config-message');
const canvas = document.createElement('canvas');
const context = canvas.getContext('2d', { alpha: false });
const actionNames = { smile_wave: '挥手', smile_nod: '点头' };
let config;
let capture;
let saving = false;

async function expressionRequest(route, options) {
  const response = await fetch(`/api/expression/${route}`, { cache: 'no-store', ...options });
  if (response.status === 401) window.location.assign('/login');
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '操作失败。');
  return result;
}

function showError(text = '') {
  message.hidden = !text;
  message.textContent = text;
}

function showCameraStatus(text, state = '') {
  if (cameraStatus.textContent !== text) cameraStatus.textContent = text;
  cameraIndicator.dataset.state = state;
}

function updateSmileStatus(result, current) {
  current.neutralFrames = result.detection === 'neutral' ? current.neutralFrames + 1 : 0;
  if (result.detection === 'smile') {
    showCameraStatus('正在微笑', 'smile');
  } else if (result.detection === 'no_face') {
    showCameraStatus('请正对摄像头');
  } else if (current.neutralFrames >= 3) {
    showCameraStatus('已停止微笑，可以再笑一次', 'neutral');
  }
  if (result.attempted) {
    current.smiles++;
    smileCount.textContent = `已识别微笑 ${current.smiles} 次`;
  }
}

function updateButtons() {
  enabledSwitch.checked = Boolean(capture);
  enabledSwitch.disabled = !config || saving;
  actionSelect.disabled = !config || saving || Boolean(capture && !capture.active);
  badge.textContent = capture?.active ? '检测中' : capture ? '正在开启' : '已关闭';
}

function applyConfig(saved) {
  config = saved;
  actionSelect.value = saved.action_id;
  liveStatus.hidden = saved.live_enabled;
  updateButtons();
}

async function updateConfig(enabled) {
  saving = true;
  updateButtons();
  try {
    applyConfig(await expressionRequest('config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled, action_id: actionSelect.value }),
    }));
  } finally {
    saving = false;
    updateButtons();
  }
}

async function loadLog(signal) {
  const { items } = await expressionRequest('log', { signal });
  const last = items.find((item) => !['success', '模拟成功'].includes(item.result));
  document.querySelector('#last-trigger-time').textContent = last
    ? new Date(Number(last.triggered_at_ms)).toLocaleString('zh-CN') : '—';
  document.querySelector('#last-trigger-action').textContent = actionNames[last?.action_id] || '—';
  document.querySelector('#last-trigger-result').textContent = last?.result || '—';
  return items;
}

function stopCapture(status = '摄像头已关闭。') {
  const current = capture;
  if (!current) return;
  capture = undefined;
  current.controller.abort();
  current.stream?.getTracks().forEach((track) => track.stop());
  preview.srcObject = null;
  preview.hidden = true;
  canvas.width = canvas.height = 0;
  showCameraStatus(status);
  updateButtons();
}

function pause(milliseconds) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

async function followAction(logId, current) {
  const { signal } = current.controller;
  try {
    for (let attempt = 0; attempt < 14 && !signal.aborted; attempt++) {
      const items = await loadLog(signal);
      const item = items.find((entry) => entry.log_id === logId);
      if (item && item.result !== '已排队' && !item.result.startsWith('板端已下发')) return;
      await pause(500);
    }
  } catch (error) {
    if (!signal.aborted) showError(error.message);
  }
}

async function detectFrames(current) {
  const { signal } = current.controller;
  while (!signal.aborted) {
    const startedAt = performance.now();
    if (preview.videoWidth && preview.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
      const scale = Math.min(1, 480 / Math.max(preview.videoWidth, preview.videoHeight));
      canvas.width = Math.max(1, Math.round(preview.videoWidth * scale));
      canvas.height = Math.max(1, Math.round(preview.videoHeight * scale));
      context.drawImage(preview, 0, 0, canvas.width, canvas.height);
      const frame = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.72));
      if (signal.aborted) return;
      if (!frame) throw new Error('无法读取摄像头画面。');
      const result = await expressionRequest('frame', {
        method: 'POST', headers: { 'Content-Type': 'image/jpeg' }, body: frame, signal,
      });
      if (signal.aborted) return;
      updateSmileStatus(result, current);
      if (result.attempted) {
        if (result.result === '已排队') void followAction(result.log_id, current);
        else await loadLog(signal);
      }
    }
    await pause(Math.max(0, 230 - (performance.now() - startedAt)));
  }
}

async function startCapture() {
  if (!navigator.mediaDevices?.getUserMedia) {
    updateButtons();
    showCameraStatus('需要支持摄像头的浏览器，请使用 localhost 或 HTTPS 打开页面。');
    return;
  }
  const current = { controller: new AbortController(), neutralFrames: 0, smiles: 0 };
  capture = current;
  updateButtons();
  smileCount.hidden = true;
  showCameraStatus('正在请求摄像头权限。');
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' },
    });
    if (current.controller.signal.aborted) {
      stream.getTracks().forEach((track) => track.stop());
      return;
    }
    current.stream = stream;
    for (const track of stream.getTracks()) {
      track.addEventListener('ended', () => {
        if (capture === current) void disableInteraction('摄像头已断开。');
      });
    }
    preview.srcObject = stream;
    preview.hidden = false;
    await preview.play();
    if (current.controller.signal.aborted) return;
    current.enabling = updateConfig(true);
    await current.enabling;
    if (current.controller.signal.aborted) return;
    current.active = true;
    updateButtons();
    smileCount.textContent = '已识别微笑 0 次';
    smileCount.hidden = false;
    showCameraStatus('请正对摄像头');
    await detectFrames(current);
  } catch (error) {
    if (capture !== current) return;
    const cameraErrors = {
      NotAllowedError: '摄像头权限未授予，请在浏览器中允许访问。',
      NotFoundError: '未找到可用摄像头。',
      NotReadableError: '无法使用摄像头，请检查设备是否被占用。',
    };
    await disableInteraction(cameraErrors[error.name] || error.message);
  }
}

async function disableInteraction(status) {
  const enabling = capture?.enabling;
  stopCapture(status);
  if (enabling) await enabling.catch(() => {});
  if (!config?.enabled) return;
  try {
    await updateConfig(false);
  } catch (error) {
    showError(`未能关闭服务器上的互动开关。${error.message}`);
  }
}

enabledSwitch.addEventListener('change', () => {
  showError();
  if (enabledSwitch.checked) void startCapture();
  else void disableInteraction();
});

actionSelect.addEventListener('change', async () => {
  showError();
  try {
    await updateConfig(Boolean(capture?.active));
  } catch (error) {
    actionSelect.value = config.action_id;
    showError(error.message);
  }
});

window.addEventListener('pagehide', () => stopCapture());
expressionRequest('config').then(applyConfig).then(() => loadLog()).catch((error) => showError(error.message));
