# 当前RobotArm-a版本的视频接入

本次基于当前带arm_retry、课程任务、叠罗汉执行器的main.py接入，不覆盖为旧版主程序。

## 文件

- `ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5/main.py`：联调模式下启用独立采集和视频源；JPEG模式继续原上传方式。视频循环退出、异常或Ctrl+C时释放视频源及摄像头。
- 同目录新增`video_source.py`：一个摄像头采集线程同时供识别和视频使用；最新帧队列最多保留1帧；独立JPEG编码和带令牌的HTTP MJPEG服务（默认5001端口）。
- 根目录新增`start_video_robot.sh`：使用当前源码启动，明确设置ROBOT_BRIDGE_LOCAL=0；沿用现有ROS/Conda配置及令牌加载方式。

没有修改抓取坐标、I2C重试、标定、模型、任务动作或事件记录逻辑。现有程序仍会启动回位并自动开始分拣，运行前须按现有操作流程准备现场。本次仅接入视频，不改变其启动行为。

## 传输路径

设备摄像头 → 独立线程MJPEG源 → 电脑FFmpeg编码H.264 → MediaMTX → 网页WebRTC。

视频使用原始摄像头画面，识别使用原有透视变换画面；WebRTC视频不叠加检测框。设备无需安装FFmpeg。摄像头仅打开一次，视频不再等待每轮推理及Flask状态请求。视频失败不生成舵机命令。

## 同步并运行

将上述main.py、video_source.py及start_video_robot.sh同步到设备的同名目录。不要将前端仓库arm目录里的main.py覆盖到这里。保留设备既有robot_bridge.env、arm_retry.py、stack_runner.py及标定/模型文件。

电脑先运行现有Flask：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python app.py
```

设备端：

```bash
conda activate ros-arm-env
cd /home/HwHiAiUser/RobotArm-a
bash start_video_robot.sh
```

电脑另开终端：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python tools/start_video.py --pc-ip 192.168.137.101 --robot-ip 192.168.137.100
```

此脚本从D:\tool定位MediaMTX和FFmpeg，复用电脑.env的固定令牌（必须与设备一致）。浏览器刷新监控页，选择“接口联调”和“低延迟视频”。设备应输出`[视频源] HTTP MJPEG :5001/stream`。

设备需允许电脑访问TCP5001；电脑需允许浏览器访问TCP8889、UDP8189和TCP8189。未自动修改防火墙。电脑详细配置与日志说明见前端项目`docs/MediaMTX视频接入.md`。

## 回退

```bash
export ROBOT_VIDEO_MODE=jpeg
bash start_video_robot.sh
```

网页切到“JPEG兼容模式”。如仍使用原有启动命令，必须先设置`export ROBOT_BRIDGE_LOCAL=0`，否则当前代码默认启动设备本地Web模式，不会给电脑提供新的联调视频源。

## 验证范围

按用户要求未启动真实服务或实机联调。离线测试检查最新帧替换、采集独立运行、JPEG禁用服务、无令牌拒绝启动、当前入口保留控制代码以及异常清理。工具链可用性、设备摄像头、网络和实际延迟仍需现场验证。
