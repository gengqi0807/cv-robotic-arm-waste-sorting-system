# 设备声卡语音识别

start_system.sh 自动启动 5003 端口的固定令牌认证服务，日志位于 runtime/speech.log。
前端手势测试页可点击“开始语音识别”，或选择第五项语音识别后握拳。张掌停止录音并请求结束当前机械臂任务；不等于硬件急停。

采集使用 arecord（ALSA），默认 default 声卡；需要切换时在启动前设置：

```bash
arecord -l
export ROBOT_AUDIO_DEVICE=plughw:1,0
bash start_system.sh
```

设备编号需以 arecord -l 的实际结果为准。每次采集5秒、单声道16kHz PCM16 WAV，临时文件自动删除。停止能终止正在录音的 arecord，模型推理一旦开始不强制中断，页面忽略被停止请求的旧结果。

需要设备已有可用 torch、torchaudio、ais_bench、Ascend ACL 环境；不自动安装依赖。模型是原 speech_recognition/offline_encoder.om 和 vocab.txt。与视觉模型共用NPU时的资源和兼容性需要实机验证。语音结果仅显示，不自动执行文字指令。

同步整个 speech_recognition 目录和 start_video_robot.sh 到 RobotArm-a。电脑需要访问设备5003，模型与录音都在机械臂，电脑不使用麦克风。
