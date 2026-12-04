# 智能机械臂垃圾分拣与管理系统

`gengqi` 合并 FXH 页面、人脸登录与角色权限，保留 MediaMTX / FFmpeg / WebRTC 视频工具。

## 部署结构

| 位置 | 职责 | 默认端口 |
|---|---|---|
| 本仓库 frontend/ | 页面、浏览器摄像头采集、同源 API 转发 | 5000 |
| RobotArm-a/web_api/ | 业务 API、人脸模型与匹配、会话、MySQL | 5002 |
| RobotArm-a 原有 ROS 程序 | 检测、抓取、命令轮询、MJPEG 视频源 | 视频 5001 |
| tools/start_video.py | 电脑 FFmpeg 编码和 MediaMTX 分发 | RTSP 8554、WHEP 8889、ICE 8189 |

完整后端在 `D:/code/python/robotic-arm/RobotArm-a/web_api`，Linux 对应 `/home/HwHiAiUser/RobotArm-a/web_api`。模型及特征在其中的 `data/faces/`，不放入前端仓库。API 独立启动，不导入 ROS、不启动舵机。原始 RobotArm 不修改。

浏览器经电脑 `/api/*` 同源转发到 `BACKEND_URL`。Cookie 会话和操作员/班组长/维护员权限由后端维护。视频配置在电脑生成，WHEP 指向电脑 MediaMTX。

## 电脑摄像头联调

后端终端（代码仍位于 RobotArm-a）：

```powershell
cd D:\code\python\robotic-arm\RobotArm-a\web_api
python -m pip install -r backend/requirements-face.txt
# 首次建表和准备四名成员账号；保留已有分拣数据
python -m backend.db.init_db
python setup_face_demo.py
python run_backend.py
```

前端终端：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python -m pip install -r requirements.txt
python app.py
```

前端 `.env` 使用 `BACKEND_URL=http://127.0.0.1:5002`。后端 `.env` 启用 `WEB_AUTH_REQUIRED=1`、`FACE_IMAGE_LOGIN_ENABLED=1`、`FACE_THRESHOLD=0.45`，并默认 `FACE_CAMERA_SOURCE=robot`；电脑临时人脸测试可显式改为 `browser`。数据库填 `web_api/backend/db/config.ini`。两份配置独立，不公开令牌、密码或特征。

打开 **http://127.0.0.1:5000/login**，默认从机械臂人脸观察位自动识别，无需开启电脑摄像头。登录成功显示姓名和身份，再进入角色页。明确将 `FACE_CAMERA_SOURCE=browser` 时，登录页改用电脑摄像头。

| 账号 | 角色 | 登录后页面 |
|---|---|---|
| geng-qi（耿绮） | manager | 运营统计 |
| zuo-yiwei（左逸伟） | maintainer | 设备维护 |
| liu-tianyue（刘天悦） | operator | 分拣工作台 |
| fei-xianghong（费翔鸿） | operator | 分拣工作台 |

登录后可进入「手势测试」页面，使用电脑摄像头。测试页只显示识别结果和映射，不发送任务命令；拇指上/下映射上一/下一功能，张掌映射确认，握拳映射启动。

YuNet 检测 + SFace INT8 特征匹配；0.45 是余弦距离阈值，越小越相似。没有活体检测。无脸、多脸、陌生人不应获得会话。模型加载及接口测试不能代替真人准确率测试。重新采集见 [PHOTO_GUIDE.md](PHOTO_GUIDE.md)，其中命令从 RobotArm-a/web_api 执行。

## Linux 机械臂部署

完整同步 `web_api`（含本地模型及许可证），按该目录 README 创建 Python 3.10 独立虚拟环境，避免改变 Ascend/ROS 依赖。后端设 `BACKEND_HOST=0.0.0.0`，电脑前端设 `BACKEND_URL=http://192.168.137.100:5002`。

桥接程序 `ROBOT_BRIDGE_URL` 指向 `http://127.0.0.1:5002` 或同一 API 的可达地址，令牌与后端一致。四台电脑可配置同一机械臂 API，无需将业务后端绑定某台 101/102/103/104 电脑。任务队列在内存，API 只启动一份。MySQL 若仍在电脑，机械臂数据库配置需填写电脑可达地址与授权，不能沿用 Linux 本机 127.0.0.1。

## 视频与页面

保留 [MediaMTX 说明](docs/MediaMTX视频接入.md) 中的链路。API 迁移不会自动启动视频或机械臂动作。

```powershell
python tools/start_video.py --pc-ip 192.168.137.101 --robot-ip 192.168.137.100
```

网页切换「接口联调」，支持 WebRTC/JPEG 及重连。任务视频与默认人脸登录使用机械臂摄像头；手势测试使用电脑摄像头。保留记录查询、统计、任务与课程演示 UI；表情互动仍含模拟接口，不能视为真实表情动作已完成。

`arm/` 是历史快照，实机使用独立 RobotArm-a，勿跨版本覆盖控制、标定和模型。

## 测试

```powershell
python -m unittest discover -s tests -v
node --test tests/webrtc-player.test.cjs tests/login.test.cjs tests/gesture-test.test.cjs
```

测试默认从相邻 RobotArm-a/web_api 导入业务源码，可用 `ROBOT_WEB_API_ROOT` 指定。普通 `python app.py` 可独立部署，仅需 Flask 和远程 API。

## 启动认证与机械臂人脸观察位

实机流程已改为：启动 API → 机器人复用叠罗汉 ready → 到位验证 → 自动人脸认证 → 操作员显式启动 → 返回分拣观察位。启动不自动抓取。Linux API 使用 `bash web_api/run_robot_api.sh`，机器人在 ros-arm-env 使用 `bash start_authenticated_robot.sh`；电脑前端 BACKEND_URL 指向机械臂 5002。详见 RobotArm-a/启动认证与观察位说明.md。

部署模式从机械臂相机认证，登录页不打开电脑摄像头；本机临时测试仍用 `python run_backend.py` 和 browser 相机配置，不会驱动机械臂。

## 本机手势测试（2026-12-04）

人脸默认使用机械臂摄像头，手势测试使用电脑浏览器摄像头。正常登录后访问 http://127.0.0.1:5000/gesture-test，允许摄像头，保持单手稳定。模型在电脑本机 Flask 推理，两帧稳定后显示配置映射。首次模型加载可能需要几十秒。无手、多手或低置信度不显示操作。

当前只显示映射，不发送实际任务命令、不切换任务功能。若要单独联调电脑相机而设备尚未就绪，可使用已有密码/工牌备用认证后进入页面；不需要为了测试而关闭认证。手势依赖在电脑安装 `python -m pip install -r requirements-gesture.txt`，机械臂无需安装 MediaPipe/scikit-learn/joblib。手势图片不传往机械臂，电脑仅向业务后端查询登录状态；真人手势准确率仍待实测。

## 当前手势部署（2026-12-04）

手势推理与模型统一位于本电脑项目：frontend/gesture_recognition.py、frontend/gesture_api.py、data/gestures/。模型本地保存，不进入 Git。机械臂业务后端不再处理 /api/gesture/recognize；电脑 Flask 拦截该地址本地执行，仅登录状态校验请求 /api/web/context 发往机械臂，图片始终留在电脑。人脸认证和机械臂任务仍保持原架构。

电脑运行：

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python -m pip install -r requirements-gesture.txt
$env:BACKEND_URL="http://192.168.137.100:5002"
python app.py
```

登录后打开 http://127.0.0.1:5000/gesture-test。电脑须使用 Python 3.10–3.12（推荐已有 Python 3.12）。现有 OpenCV/依赖如果已能加载模型，不必为了测试重复安装。只需要普通页面时继续安装 requirements.txt。不因本项任务修改机械臂 Python 环境；旧版可选 requirements-gesture.txt 留作历史文件，无需在机械臂执行。

## 独立启动与相机回退

只运行 `python app.py` 也能打开登录页。登录时先探测机械臂后端及人脸观察位画面，画面可用优先用机械臂摄像头；后端不可达/画面未就绪自动改用电脑摄像头和本地 data/faces 模型认证。无需机械臂或数据库即可登录本机手势测试页。本机模式单独显示“本机测试”，四名登记人员保持原姓名和角色；签名会话 Cookie 与机械臂登录分开，服务重启需重新登录。

本机认证只授予本机测试权限，不转发任务操作、不读取或伪造真实数据库记录。连接设备后退出本机登录，再登录机械臂完成设备认证。模型和登记特征仅本地保存，未提交 Git；换电脑须另行复制 data/faces 和 data/gestures。电脑摄像头须通过 localhost/127.0.0.1 或 HTTPS 授权。

```powershell
cd D:\code\python\cv-robotic-arm-waste-sorting-system
python app.py
```

打开 http://127.0.0.1:5000/login，成功后自动进入 http://127.0.0.1:5000/gesture-test。无需运行 RobotArm-a/web_api。首次电脑依赖安装 `python -m pip install -r requirements-gesture.txt`，它同时包含人脸所需 OpenCV/numpy。未连接设备时密码/工牌不能向设备校验，请使用本机人脸认证。

## 当前交互（2026-12-04）

当前人脸和手势均固定用电脑摄像头，不随设备在线状态切到机械臂相机。登录页点击“开始识别”后才开启摄像头及连续识别。先过滤过小人脸，剩余有效脸必须恰好一张；有效多脸拒绝，不做人体人数检测。

手势页已接入四个功能选择：连续分拣、单次分拣、叠罗汉、积木搬运工。拇指上/下选择功能，张掌确认，10 秒内握拳启动。功能切换或停止识别会取消确认，同一手势持续保持只触发一次。真实控制默认关闭，必须设备操作员会话且手动启用；发送前校验设备在线/空闲，后端继续验证权限。本机测试登录不向设备发指令，因此本机登录用户只能验证选择与确认提示。需要后续连接设备认证才能现场验收真实动作。

本次可执行的本机专项测试：14 项 JavaScript、3 项独立前端回退测试、1 项有效人脸过滤测试通过。原 RobotArm-a/web_api 路径当前不存在，整套依赖该历史路径的后端测试未重新运行，不代表设备端已验证。

## 网页与实时视频一起启动

运行 `python app.py --video` 同时启动 Flask 和 MediaMTX/FFmpeg。默认机器人 IP 为 192.168.137.100，按本机到机器人路由自动选择电脑地址；多网卡/VPN 选错时用 `--pc-ip 192.168.137.101` 显式指定。可用 `--robot-ip` 指定机器人地址。只运行 `python app.py` 仍为无视频工具的独立前端测试。

Ctrl+C 停止网页与本次启动的视频子进程；视频启动失败时网页继续运行并显示终端错误，端口冲突不抢占。仍须先启动机器人端相机/后端，电脑已配置固定令牌及 D:/tool 的工具。本次静态及视频模块 7 项测试通过，未执行实机推流。

## 数据库归属修正

机械臂启动不再运行 Flask/MySQL 预检。电脑运行 `python app.py --with-backend --video` 在 5000 同时提供页面和业务 API；仅电脑访问其本机 MySQL。数据库配置在 backend/db/config.ini 或电脑 .env 的 MYSQL_*。机械臂同步 tools/start_system.py 和 start_authenticated_robot.sh 后执行 bash start_system.sh，自动使用 SSH 来源电脑的 5000 API，或用 --pc-ip 显式指定。机械臂不需要 MySQL、PyMySQL 或数据库账号；已安装的 PyMySQL 无需卸载。
