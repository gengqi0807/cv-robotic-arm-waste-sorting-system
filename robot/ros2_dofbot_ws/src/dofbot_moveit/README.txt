# dofbot_moveit 上传包（解压即到位）

解压到 `/home/HwHiAiUser/RobotArm/ros2_dofbot_ws/src/dofbot_moveit/` 即可。

| 包内路径 | 说明 | 网页步骤 |
|---|---|---|
| `CMakeLists.txt` | **仿真版**（不含服务节点，现在就能编译） | （7）去掉了依赖缺失库的部分 |
| `CMakeLists.txt.完整版备份` | 完整版（含服务节点，等拿到 .so 后换回来） | （7）原文 |
| `package.xml` | 依赖声明 | （8） |
| `src/dofbot_server.cpp` | 正逆解服务节点（现在不编译，留着备用） | （6） |
| `launch/dofbot_moveit.launch.py` | 启动 4 个节点 | （4） |
| `rviz/urdf.rviz` | RViz 配置 | （3） |
| `urdf/dofbot.urdf` | 机械臂模型 | （2） |

## 现在这样做

```bash
cd /home/HwHiAiUser/RobotArm/ros2_dofbot_ws/src/dofbot_moveit
mkdir -p include/dofbot_moveit lib src launch rviz urdf
unzip -o /root/dofbot_moveit_上传包.zip
cd /home/HwHiAiUser/RobotArm/ros2_dofbot_ws
colcon build --packages-select dofbot_moveit
source install/setup.bash
ros2 launch dofbot_moveit dofbot_moveit.launch.py
```

## 等拿到那两个文件之后再切回完整版

1. `dofbot_kinemarics.h` → `include/dofbot_moveit/`
2. `libdofbot_kinemarics.so` → `lib/`
3. `cp CMakeLists.txt.完整版备份 CMakeLists.txt`
4. 重新 `colcon build --packages-select dofbot_moveit`

> 完整版里补了 4 行定义 `${library_name}`（网页漏写，不补会编译报错）：
> `set(library_name dofbot_kinemarics)` + `add_library(... SHARED IMPORTED)` + `IMPORTED_LOCATION`。
