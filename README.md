# 基于计算机视觉的智能机械臂垃圾分拣与管理系统

同一仓库管理电脑端页面、业务 API 和 Linux 机械臂程序。本次 `main` 合并本地最新 `lty`（包含 `gengqi` 的更新），机械臂源码来自终版 `D:/code/python/RobotArm-a`。

## 目录与部署位置

| 目录 | 运行位置与用途 |
| --- | --- |
| `frontend/` | 电脑：页面、人脸采集、手势识别、实时视频播放器 |
| `backend/` | 电脑：Flask API、人脸及表情识别、会话权限、任务控制、MySQL 记录 |
| `tools/start_video.py` | 电脑：FFmpeg 拉取机械臂 MJPEG，MediaMTX 分发 WebRTC |
| `robot/` | Linux/ARM64 机械臂：ROS 2、Ascend 视觉推理、舵机控制、示教、设备声卡语音 |
| `tests/`、`robot/tests/` | 不连接真实硬件的自动化测试 |
| `arm/` | 历史代码快照，仅供参考，实机统一部署 `robot/` |

机械臂不运行 MySQL，不需要安装电脑端人脸/手势依赖。电脑默认通过 `python app.py` 同时运行页面和业务 API；`--frontend-only` 仅用于另有业务 API 的特殊部署。

## 一、电脑首次准备（PowerShell）

以下命令在仓库根目录执行，建议使用 Python 3.12，保留原有可用环境即可，不要求创建 `.venv`。

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python -m pip install -r requirements-gesture.txt
Copy-Item .env.example .env
Copy-Item backend/db/config.example.ini backend/db/config.ini
```

复制命令仅用于首次准备，已有 `.env`、数据库配置请保留。编辑 `backend/db/config.ini` 填写本机 MySQL 凭据；数据库名固定为 `garbage_sorting`。MySQL 需在电脑上处于运行状态；本分支启动代码未包含自动启动 MySQL 服务的逻辑。Windows 服务未启动时，使用管理员 PowerShell 执行 `Start-Service <实际MySQL服务名>`，服务名可用 `Get-Service *mysql*` 查询。

仅首次建库/补充表结构：

```powershell
python -m backend.db.init_db --dry-run
python -m backend.db.init_db
```

先核对输出及已有数据库备份，不要删除现有数据库。此脚本使用 `CREATE TABLE IF NOT EXISTS`；已有旧表的字段迁移应按实际差异处理，不能用删库代替迁移。

在 `.env` 设置非空的 `ROBOT_BRIDGE_TOKEN`，与机械臂配置一致。私有令牌、数据库密码、人脸照片及特征文件均不提交 Git。

### 模型与本地资源

Git 不包含大模型及成员生物特征数据。新克隆后需从项目已有可信资源恢复到以下位置；这些资源缺失时，不能仅凭源码完成登录或识别。

| 资源 | 放置位置 |
| --- | --- |
| YuNet、SFace、人脸登记特征及成员照片/登记清单 | `data/faces/`：`face_detection_yunet_2023mar.onnx`、`face_recognition_sface_2021dec_int8.onnx`、`face_embeddings.npz` 等；采集见 [PHOTO_GUIDE.md](PHOTO_GUIDE.md) |
| 手势分类器与关键点模型 | `data/gestures/custom_gesture_classifier_svm.joblib`、`data/gestures/hand_landmarker.task` |
| 四类积木视觉模型 | `robot/ros2_dofbot_ws/src/dofbot_garbage_yolov5/dofbot_garbage_yolov5/model/yolov5s_bs1.om`；类别表已随源码保留 |
| 设备声卡语音模型 | `robot/speech_recognition/offline_encoder.om`；`vocab.txt` 已保留 |
| MediaMTX / FFmpeg | 默认从电脑 `D:/tool` 搜索，或通过 `.env` 指定 exe 路径 |

手势分类器依赖 scikit-learn 1.5.1，按依赖清单安装，避免不同版本加载持久化模型。仅加载可信来源的 joblib。表情互动使用 YuNet 与 OpenCV 的微笑分类器，实际行为以当前页面功能为准。

## 二、启动电脑端

```powershell
python app.py --video
```

打开 **http://127.0.0.1:5000/login**。点击“开始识别”后使用电脑摄像头登录；人脸、手势均默认使用电脑摄像头。允许浏览器摄像头权限，电脑本地访问优先使用 localhost/127.0.0.1。默认拒绝多张有效人脸，过滤过小人脸。人脸认证不等同于活体检测。

`--video` 已在同一进程启动视频管理线程，无需再开终端执行推流脚本。多网卡时可明确指定：

```powershell
python app.py --video --pc-ip 192.168.137.101 --robot-ip 192.168.137.100
```

电脑可使用 101/102/103/104 中自己的地址。机械臂未启动时视频线程会重连；页面仍可打开，但真实设备任务需要设备就绪。只进行页面/本地摄像头测试可运行 `python app.py`。

| 成员 | 身份 |
| --- | --- |
| 耿绮 | 班组长 manager |
| 左逸伟 | 维护员 maintainer |
| 费翔鸿、刘天悦 | 操作员 operator |

四名成员均有任务操作权限，账号管理由班组长使用。人脸登记、会话及账号资料由电脑业务后端管理。

## 三、机械臂部署与首次构建（Linux Bash）

将仓库 **`robot/` 的内容**同步到机械臂 `/home/HwHiAiUser/RobotArm-a/`。保留设备自己的模型、令牌和标定配置，不能用示例覆盖。不要上传 Windows 下的 `build/`、`install/`、缓存或备份。

机械臂须已具备 ROS 2 Humble、`ros-arm-env`、Arm_Lib/I2C、Ascend ACL/ais_bench、OpenCV、torch/torchaudio 和 ALSA `arecord`。这些依赖与设备架构绑定，沿用已验证环境，不运行电脑端 pip 安装命令。

新部署或 ROS 接口缺失时，在机械臂新终端构建（不是 Windows）：

```bash
cd /home/HwHiAiUser/RobotArm-a/ros2_dofbot_ws
source /opt/ros/humble/setup.bash
/usr/bin/python3 -m colcon build --symlink-install --packages-select dofbot_info dofbot_moveit
```

须使用具备 colcon 依赖的系统 Python。仓库保留了设备原有 `libdofbot_kinemarics.so`（ARM64），它不适用于 Windows/x86；厂商组件的使用与再分发以原许可为准。逆解服务通过 ROS 包目录查找 URDF，不再要求旧 `RobotArm/` 路径。C++ 修改需重新构建。启动脚本会校验 `Kinemarics` 接口，若复用旧工作空间须确认版本一致。

首次创建机械臂令牌配置：

```bash
cd /home/HwHiAiUser/RobotArm-a
cp robot_bridge.env.example robot_bridge.env
# 编辑 robot_bridge.env，令牌必须与电脑 .env 完全一致
```

默认按 SSH 来源识别本次电脑 IP，不需要为四台电脑改代码。若包目录中留有旧 `robot_bridge.env`，应与根目录配置统一；程序优先读取离模块最近的配置。

## 四、启动机械臂

先启动电脑 API，再通过该电脑 SSH 到机械臂：

```bash
conda activate ros-arm-env
cd /home/HwHiAiUser/RobotArm-a
bash start_system.sh --check-only
bash start_system.sh
```

非 SSH 启动或需要指定电脑时：

```bash
bash start_system.sh --pc-ip 192.168.137.101
```

`--check-only` 仅校验电脑 `/api/web/context` 可达且启用认证，不证明数据库、模型、舵机或视频已通过实机测试。正常启动加载 ROS/视觉程序、机械臂认证观察位以及设备声卡语音服务；启动可能移动机械臂，应清空运动空间并停止其他控制/示教进程。网页认证成功并显式启动任务后执行抓取。

语音使用机械臂声卡，不调用电脑麦克风；声卡编号由 `arecord -l` 确认，必要时在启动前设置：

```bash
export ROBOT_AUDIO_DEVICE=plughw:1,0
bash start_system.sh
```

语音服务日志在 `runtime/speech.log`。当前服务包含分拣、停止、叠罗汉、搬运、跳舞等词语的动作匹配；是否下发动作仍受电脑 API 登录权限和任务状态约束。识别文本不等于动作执行成功。

## 五、任务、手势与抓取策略

- 拇指向上/向下：上一个/下一个功能；握拳：启动所选功能；五指张开：停止。页面显示手部关键点与识别状态。停止命令不能代替硬件断电急停。
- 识别框由机械臂处理后进入视频：机械臂摄像头 → HTTP MJPEG → 电脑 FFmpeg/RTSP → MediaMTX/WebRTC → 浏览器。
- 当前终版配置关闭垂直 90°下抓，并排紧邻目标使用默认夹取；保留倾斜目标的示教旋转修正和默认回退策略。示教点与标定参数对应原设备，换机需复核。
- 单舵机、六舵机及数组写入均有 I2C 重试；最终失败必须进入失败处理。写入成功或夹爪角度到位不能直接证明抓到了物体，日志需区分失败、未核验与已核验结果。

## 六、连接与排错

| 现象 | 检查点 |
| --- | --- |
| `--check-only` 超时 | 电脑 API 是否监听 `0.0.0.0:5000`；SSH 来源 IP 是否正确；Windows 防火墙允许局域网 TCP 5000 |
| HTTP 401/设备不在线 | 两端令牌是否一致；是否误用 `--frontend-only`；设备桥接心跳是否成功 |
| `Kinemarics` 导入失败 | 在 Linux 构建 ROS 接口并 source 对应 install；不要同步 Windows 安装目录 |
| 没有实时视频 | 查看 `runtime/video/ffmpeg.log`、`mediamtx.log`；设备 5001 是否就绪；WHEP 8889 和 ICE UDP 8189 是否可达 |
| 端口 8554 已占用 | 停止同一电脑旧的视频服务，避免同时运行独立推流和 `app.py --video` |
| 人脸/手势加载失败 | 检查私有本地资源、相机权限和固定依赖版本，不能把加载失败当成识别失败 |
| 夹爪不动、I2C error | 检查电源、线路、并发控制程序；检查重试后反馈。不能靠无限重发掩盖硬件故障 |

端口：电脑 TCP 5000（API）、8554（RTSP）、8889（WHEP）与 UDP 8189（ICE）；设备 TCP 5001（MJPEG）、5003（语音）。MySQL 留在电脑，默认 3306，无需向机械臂开放。

## 七、离线测试与版本提交

在电脑仓库根目录执行，不启动电机或初始化数据库：

```powershell
python -m unittest discover -s tests -v
python -m unittest discover -s robot/tests -v
node --test tests/login.test.cjs tests/gesture-test.test.cjs tests/gesture-control.test.cjs tests/webrtc-player.test.cjs
```

这些检查不能替代机械臂上的 ROS 编译、真实抓取、NPU/声卡以及浏览器网络联调。

仓库忽略 `.env`、`robot_bridge.env`、数据库密码、模型权重、人脸数据、运行日志、构建产物及本地 HTTPS 身份文件。旧版本曾跟踪 `auto.key`，本次停止跟踪但历史仍存在；请重新生成对应本地证书/私钥后再用于需要 HTTPS 的场景，不要继续复用已公开的私钥。第三方 SDK、模型及库遵循各自许可证；本项目尚未统一声明再分发许可。

本次文件清单及已知测试基线见 [main 整合记录](docs/main-integration.md)。机械臂 102 项历史测试目前有 25 个失败、2 个错误，原终版目录复跑结果相同；不能视为整套测试已通过。
