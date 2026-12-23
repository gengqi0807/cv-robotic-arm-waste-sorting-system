# 基于计算机视觉的智能机械臂垃圾分拣与管理系统

项目包含四类积木视觉识别与分拣、机械臂抓取与示教、人脸登录、权限管理、手势操作、语音识别、表情互动、实时视频及执行记录。

本仓库同时保存电脑端与机械臂端代码，便于老师查看完整项目。**源码放在同一仓库不改变部署方式：电脑端在电脑运行，`robot/RobotArm-a/` 在 Linux 机械臂上运行。**

## 目录说明

| 路径 | 用途 | 运行位置 |
| --- | --- | --- |
| `app.py` | 页面与业务 API 的统一入口，可同时启动视频工具 | 电脑 |
| `frontend/` | 登录页面、任务页面、手势识别与视频播放 | 电脑 |
| `backend/` | 业务 API、账号权限、人脸/表情识别、任务及记录管理 | 电脑 |
| `tools/start_video.py` | FFmpeg 与 MediaMTX 视频服务管理 | 电脑 |
| `data/faces/` | 本地人脸模型、登记数据及特征 | 电脑，私有资源另行准备 |
| `data/gestures/` | 手势分类器及手部关键点模型 | 电脑，模型另行准备 |
| `robot/RobotArm-a/` | 机械臂设备端完整目录，保持原有部署结构 | Linux 机械臂 |
| `arm/` | 早期机械臂代码快照 | 历史参考 |
| `tests/` | 电脑端自动化测试 | 电脑 |

机械臂端主要代码位于：

- `robot/RobotArm-a/ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5/`：视觉识别、抓取、桥接通信及视频源。
- `robot/RobotArm-a/ros2_dofbot_ws/src/dofbot_info/`：ROS 服务接口。
- `robot/RobotArm-a/ros2_dofbot_ws/src/dofbot_moveit/`：运动学服务及机械臂描述。
- `robot/RobotArm-a/arm_basic/`：课程动作、叠罗汉/搬运示教脚本与点位。
- `robot/RobotArm-a/speech_recognition/`：设备声卡录音与语音识别。
- `robot/RobotArm-a/start_system.sh`、`tools/start_system.py`：设备启动入口。

设备目录中保留的 `web_api/` 等文件按原项目保存供查阅；当前根目录 `app.py` 默认在电脑运行业务 API，不要求额外在机械臂启动一套业务 API 或 MySQL。

## 部署与通信

| 服务 | 位置 | 默认端口 |
| --- | --- | --- |
| 页面与业务 API | 电脑 | TCP 5000 |
| MySQL | 电脑 | TCP 3306 |
| MediaMTX RTSP | 电脑 | TCP 8554 |
| MediaMTX WHEP | 电脑 | TCP 8889 |
| WebRTC 媒体 | 电脑 | 默认 8189，按生成配置放行 |
| 摄像头 MJPEG 源 | 机械臂 | TCP 5001 |
| 设备语音服务 | 机械臂 | TCP 5003 |

机械臂通过 HTTP 桥接向电脑业务 API 上报状态与记录，并接收任务指令。两端 `ROBOT_BRIDGE_TOKEN` 必须一致。机械臂不需要连接 MySQL。

任务视频链路：机械臂摄像头 → MJPEG → 电脑 FFmpeg 编码 → RTSP → MediaMTX → WebRTC → 浏览器。当前人脸登录和手势识别默认使用电脑摄像头；语音采集使用机械臂声卡。

## 电脑端准备

在已有可用 Python 环境中操作，推荐 Python 3.12，不要求创建 `.venv`：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python -m pip install -r requirements-gesture.txt
```

依赖清单包含 Flask、PyMySQL、OpenCV、MediaPipe、numpy、joblib 和 scikit-learn。手势模型使用固定版本 scikit-learn 1.5.1，避免跨版本加载持久化模型。

### 本地配置与数据库

已有可用配置无需覆盖。首次使用时：

```powershell
Copy-Item .env.example .env
Copy-Item backend/db/config.example.ini backend/db/config.ini
```

编辑 `.env`，填写与机械臂一致的 `ROBOT_BRIDGE_TOKEN`。当前默认运行模式为本地页面与业务 API 合并部署；`.env.example` 中保留的 `BACKEND_URL` 是旧代理模式配置，不应据此额外启动设备 5002 服务。只有显式使用 `--frontend-only` 时，才需要配置外部业务 API 地址。

编辑 `backend/db/config.ini`，填写电脑上的 MySQL 账号、密码，数据库名为 `garbage_sorting`。也支持 `MYSQL_*` 环境变量覆盖配置。启动前确认 MySQL 服务已运行；当前入口不会自动启动 Windows MySQL 服务。

仅首次建库或需要补充表结构时执行：

```powershell
python -m backend.db.init_db --dry-run
python -m backend.db.init_db
```

已有数据应先备份。初始化不能替代已有旧表的字段迁移，不要通过删库解决版本差异。

### 模型与工具

模型、个人照片、登记特征和本地配置不保证包含在 Git 中，新电脑需单独恢复可信资源：

| 资源 | 位置 |
| --- | --- |
| YuNet 人脸检测模型 | `data/faces/face_detection_yunet_2023mar.onnx` |
| SFace 特征模型 | `data/faces/face_recognition_sface_2021dec_int8.onnx` |
| 登记特征与采集数据 | `data/faces/face_embeddings.npz`、登记清单及成员照片；见 [PHOTO_GUIDE.md](PHOTO_GUIDE.md) |
| 手势分类器 | `data/gestures/custom_gesture_classifier_svm.joblib` |
| 手部关键点模型 | `data/gestures/hand_landmarker.task` |
| MediaMTX、FFmpeg | 默认在 `D:/tool` 查找，也可用 `MEDIAMTX_EXE`、`FFMPEG_EXE` 指定 |

仅加载可信来源的 joblib 模型。表情识别使用 YuNet 与 OpenCV 微笑分类器。

## 电脑端启动

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python app.py --video
```

该命令同时启动页面、业务 API 及视频服务，无需另开终端重复启动推流工具。打开 **http://127.0.0.1:5000/login**，点击“开始识别”并允许浏览器使用电脑摄像头。

多网卡或自动选错电脑 IP 时，显式指定：

```powershell
python app.py --video --pc-ip 192.168.137.101 --robot-ip 192.168.137.100
```

`--pc-ip` 改为本次电脑实际地址，四台电脑可分别使用 101、102、103、104；每次联调使用对应电脑的 API。仅查看页面和本地摄像头功能时可运行 `python app.py`。真实任务需要登录、数据库及设备状态就绪，网页能打开不等于机械臂已经连接。

浏览器摄像头优先通过 localhost/127.0.0.1 访问，跨电脑访问需满足浏览器安全上下文及权限要求。人脸认证过滤较小人脸后要求恰好一张有效人脸；不提供活体检测。

## 机械臂端部署与启动

仓库中的 `robot/RobotArm-a/` 是设备代码存放位置。实机仍按原目录部署到：

```text
/home/HwHiAiUser/RobotArm-a/
```

即将 `robot/RobotArm-a/` 内部内容同步至上述目录，而不是在电脑运行其 ROS 或舵机程序。保留设备已有模型、令牌、标定与示教点位；Windows 构建产物不能替代 Linux 上的 ROS 安装结果。

沿用机械臂已有的 ROS 2、Ascend、`ros-arm-env`、Arm_Lib、OpenCV、torch/torchaudio、ais_bench、ALSA 等可用环境，不在机械臂安装电脑的人脸/手势依赖。

设备需保留视觉 `.om` 模型、语音 `speech_recognition/offline_encoder.om` 与 `vocab.txt`，以及对应 ROS 接口、厂商运动学库和已构建工作空间。它们可能被 Git 忽略，不能假定仅克隆仓库即可运行。现有路径及环境依赖按实机配置保留，本次文档修改不更改任何设备运行代码。

先启动电脑端，再通过该电脑 SSH 到机械臂：

```bash
conda activate ros-arm-env
cd /home/HwHiAiUser/RobotArm-a
bash start_system.sh --check-only
bash start_system.sh
```

默认从 SSH 来源推导电脑地址。非 SSH 环境或需要手动指定时：

```bash
bash start_system.sh --pc-ip 192.168.137.101
```

`--check-only` 只检查电脑 API 可达及认证配置，不启动摄像头、移动机械臂或检验数据库。正常启动会加载设备程序、认证观察位及语音服务；执行前停止其他舵机控制程序，确认运动空间无阻挡。认证成功后仍需用户显式启动任务。

设备 `robot_bridge.env` 与电脑 `.env` 使用相同令牌。若设备包目录中存在旧连接配置，应核对其与根目录配置是否一致，避免加载不同版本。

需要调整设备声卡时先查看编号：

```bash
arecord -l
export ROBOT_AUDIO_DEVICE=plughw:1,0
bash start_system.sh
```

示例声卡编号以实际设备为准。语音服务日志为设备 `runtime/speech.log`。语音模块及命令联动以最终实机版本为准，模型识别成功不代表动作执行成功。

## 使用要点

- 耿绮为班组长，左逸伟为维护员，费翔鸿与刘天悦为操作员；四名成员均有任务操作权限，班组长负责账号管理。
- 手势：拇指向上/向下选择上一个/下一个功能，握拳启动，五指张开停止；页面显示手部关键点。停止命令不等于硬件急停。
- 随机抓取、叠罗汉、积木搬运、语音与表情互动按页面选项使用，真实动作受设备状态和权限约束。
- 当前抓取配置关闭垂直 90°下抓，并排紧邻积木使用默认抓取；倾斜目标保留已有示教修正。具体参数见设备 `grasp_rotation.json`。
- I2C 写入有重试与反馈检查；指令发送成功、夹爪到位和实际抓住物体是不同状态，应结合动作及记录核验。

## 常见问题

| 问题 | 检查内容 |
| --- | --- |
| 设备检查 API 超时 | 电脑 Flask 是否运行；是否选对 101/102/103/104；防火墙是否允许 TCP 5000 |
| 401、等待设备连接 | 两端令牌、电脑 API 模式、设备桥接心跳与认证状态 |
| 无实时视频 | 设备 5001 源；电脑 `runtime/video/ffmpeg.log`、MediaMTX 日志；8889 与媒体端口是否可达 |
| 8554 已占用 | 是否重复启动 `app.py --video` 和独立推流程序，先停止旧服务 |
| `Kinemarics` 无法导入 | 设备 ROS 工作空间是否在 Linux 正确构建，环境是否加载正确 |
| 人脸/手势不能识别 | 模型与登记数据、依赖版本、相机权限、光照与有效人脸/手数量 |
| I2C 错误或夹爪不动 | 电源、线路、并发控制程序及重试后的真实反馈，避免无限重发 |

## 源码查看与提交

本仓库用于完整展示项目；电脑端和设备端继续分别部署，不因归档而重写启动路径、迁移模型或修改舵机策略。

当前 `.gitignore` 含 `RobotArm-a` 规则，因此 **复制到 `robot/RobotArm-a/` 不代表已经被 Git 跟踪**。可检查：

```powershell
git check-ignore -v robot/RobotArm-a/start_system.sh
git ls-files robot/RobotArm-a
```

若要上传设备代码，需先单独调整该目录的忽略策略并检查待提交清单。不要直接强制添加整个设备目录，其中包含本地配置、模型、备份、构建产物及运行文件。令牌、密码、人脸照片与特征、录音不应公开；模型和厂商库的分发遵循原许可。

更新本 README 后推送当前 main：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
git switch main
git add README.md
git commit -m "docs: clarify PC and robot deployment instructions"
git fetch origin
git merge origin/main
git push origin main
```

这组命令只提交 README 及当前分支已有提交，不会自动收录被忽略的设备目录。若合并出现冲突，先解决冲突并完成提交，再推送；不要使用强制推送覆盖远程历史。
