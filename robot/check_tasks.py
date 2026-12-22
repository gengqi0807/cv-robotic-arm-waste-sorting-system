#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
任务3/4/5 + 语音识别 检验脚本（只读，不改任何文件）
用法：
    python3 check_tasks.py
    ROBOT_BASE=/home/HwHiAiUser/RobotArm-a python3 check_tasks.py
"""
import os
import sys
import json
import re

BASE = os.environ.get("ROBOT_BASE", "/home/HwHiAiUser/RobotArm-a")
WS = os.path.join(BASE, "ros2_dofbot_ws")
PKG = os.path.join(WS, "src", "dofbot_garbage_yolov5", "dofbot_garbage_yolov5")
CAL = os.path.join(BASE, "Camera_Cal")
INF = os.path.join(BASE, "infer_project")

OK, WARN, FAIL = "ok", "warn", "fail"
MARK = {OK: "[ OK ]", WARN: "[ !! ]", FAIL: "[FAIL]"}
results = []


def rec(item, status, detail):
    results.append({"item": item, "status": status, "detail": detail})
    print("%s  %-26s %s" % (MARK[status], item, detail))


def read_text(path):
    for enc in ("utf-8", "gb18030"):
        try:
            return open(path, encoding=enc).read()
        except Exception:
            continue
    return open(path, encoding="utf-8", errors="replace").read()


def parse_xyt(path):
    d = {}
    for line in read_text(path).strip().splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d


def load_dp(path):
    """读 dp.bin，返回 (字节数, 整数数组)"""
    import numpy as np
    size = os.path.getsize(path)
    arr = np.fromfile(path, dtype=np.int32)
    return size, arr


def order_quad(pts):
    import numpy as np
    by_x = pts[np.argsort(pts[:, 0])]
    left, right = by_x[:2], by_x[2:]
    left = left[np.argsort(left[:, 1])]
    right = right[np.argsort(right[:, 1])]
    return [left[0], left[1], right[1], right[0]]


def is_convex(q):
    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    signs = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        v = cross(a, b, c)
        if abs(v) < 1e-6:
            return False, 0.0
        signs.append(1 if v > 0 else -1)
    # 面积（鞋带公式）
    area = 0.0
    for i in range(4):
        x1, y1 = q[i]
        x2, y2 = q[(i + 1) % 4]
        area += x1 * y2 - x2 * y1
    return len(set(signs)) == 1, abs(area) / 2.0


print("=" * 70)
print(" 任务3/4/5 + 语音识别 检验")
print(" 基准目录: %s" % BASE)
print("=" * 70)

# ============ 任务3：相机校准 ============
print("\n--- 任务3 相机校准与数据采集 ---")

# 3-1 XYT_config.txt
xyt_pkg = os.path.join(PKG, "config", "XYT_config.txt")
xyt_cal = os.path.join(CAL, "config", "XYT_config.txt")
for tag, p in (("3-1 XYT @分拣包", xyt_pkg), ("3-1 XYT @Camera_Cal", xyt_cal)):
    if not os.path.exists(p):
        rec(tag, FAIL, "文件不存在")
        continue
    if os.path.getsize(p) == 0:
        rec(tag, FAIL, "文件为空")
        continue
    d = parse_xyt(p)
    try:
        x, y, th = int(d["x"]), int(d["y"]), int(d["thresh"])
    except Exception as e:
        rec(tag, FAIL, "格式错误: %s" % e)
        continue
    px = 70 <= x <= 110
    py = 50 <= y <= 155
    pt = 0 <= th <= 255
    st = OK if (px and py and pt) else WARN
    rec(tag, st, "x=%d %s, y=%d %s, thresh=%d %s" % (
        x, "在70~110" if px else "超出70~110",
        y, "在50~155" if py else "超出50~155",
        th, "在0~255" if pt else "超出0~255"))

# 3-2 dp.bin
dp_sizes = {}
for tag, p in (("3-2 dp.bin @分拣包", os.path.join(PKG, "config", "dp.bin")),
               ("3-2 dp.bin @Camera_Cal", os.path.join(CAL, "config", "dp.bin"))):
    if not os.path.exists(p):
        rec(tag, FAIL, "文件不存在")
        continue
    size, arr = load_dp(p)
    dp_sizes[tag] = size
    if arr.size < 8:
        rec(tag, FAIL, "整数不足 8 个（实际 %d），无法构成 4 点" % arr.size)
        continue
    pts = arr[:8].reshape(4, 2).astype(float)
    q = order_quad(pts)
    convex, area = is_convex(q)
    ratio = area / (640.0 * 480.0) * 100
    extra = size - 32
    note = "4点=%s" % [list(map(int, x)) for x in q]
    if not convex:
        rec(tag, FAIL, "四点非凸 %s" % note)
    elif ratio < 40:
        rec(tag, WARN, "面积仅占画面 %.0f%% %s" % (ratio, note))
    elif extra > 0:
        rec(tag, WARN, "%d 字节(多 %d 字节尾巴, 读取不受影响) 面积%.0f%% %s" % (size, extra, ratio, note))
    else:
        rec(tag, OK, "%d 字节 面积%.0f%% %s" % (size, ratio, note))

# 两份 dp.bin 一致性
if len(dp_sizes) == 2:
    a, b = list(dp_sizes.values())
    rec("3-5 两份dp.bin一致", OK if a == b else WARN,
        "%d vs %d 字节" % (a, b))

# 3-3 数据采集
img_dirs = []
if os.path.isdir(CAL):
    for n in os.listdir(CAL):
        p = os.path.join(CAL, n)
        if os.path.isdir(p) and n.startswith("Images-"):
            img_dirs.append((n, len([f for f in os.listdir(p) if f.lower().endswith(".jpg")])))
if not img_dirs:
    rec("3-3 数据采集", WARN, "没有 Images-* 目录（模型已现成，此项可豁免）")
else:
    for n, c in img_dirs:
        st = OK if c >= 400 else WARN
        rec("3-3 数据采集", st, "%s: %d 张（课程要求 400=4类×100）" % (n, c))

# ============ 任务4：模型 ============
print("\n--- 任务4 训练积木检测模型 ---")

om_pkg = os.path.join(PKG, "model", "yolov5s_bs1.om")
om_inf = os.path.join(INF, "output", "yolov5s_bs1.om")
for tag, p in (("4-1 om @分拣包", om_pkg), ("4-1 om @infer_project", om_inf)):
    if not os.path.exists(p):
        rec(tag, FAIL, "文件不存在")
        continue
    mb = os.path.getsize(p) / 1024.0 / 1024.0
    rec(tag, OK if 10 <= mb <= 20 else WARN, "%.1f MB" % mb)

# 4-2 类别表
names_p = os.path.join(PKG, "model", "coco_names.txt")
if not os.path.exists(names_p):
    rec("4-2 coco_names", FAIL, "文件不存在")
else:
    lines = [l.strip() for l in read_text(names_p).splitlines() if l.strip()]
    st = OK if len(lines) == 4 else WARN
    rec("4-2 coco_names", st, "%d 类: %s" % (len(lines), " / ".join(lines)))

# 4-3 推理输出
out_img_dir = os.path.join(INF, "output", "img")
pred_json = os.path.join(INF, "output", "predictions.json")
has_img = os.path.isdir(out_img_dir) and len(os.listdir(out_img_dir)) > 0
has_json = os.path.exists(pred_json)
if has_img:
    n = len([f for f in os.listdir(out_img_dir) if f.lower().endswith((".jpg", ".png"))])
    rec("4-3 推理输出图", OK, "output/img/ 有 %d 张" % n)
else:
    # 有些版本直接放在 output/ 下
    cand = [f for f in os.listdir(os.path.join(INF, "output")) if f.lower().endswith(".jpg")] if os.path.isdir(os.path.join(INF, "output")) else []
    rec("4-3 推理输出图", OK if cand else WARN,
        "output/ 下有 %d 张 jpg" % len(cand) if cand else "未见推理结果图")
if has_json:
    try:
        j = json.load(open(pred_json, encoding="utf-8"))
        rec("4-4 predictions.json", OK, "已生成，%d 条记录" % (len(j) if isinstance(j, (list, dict)) else 0))
    except Exception as e:
        rec("4-4 predictions.json", WARN, "存在但解析失败: %s" % e)
else:
    rec("4-4 predictions.json", WARN, "未生成")

# ============ 任务5：分拣包 ============
print("\n--- 任务5 任意位置分拣 ---")

need_py = ["main.py", "garbage_identify.py", "garbage_grap.py",
           "det_utils.py", "npu_utils.py"]
if not os.path.isdir(PKG):
    rec("5-1 功能包", FAIL, "目录不存在: %s" % PKG)
else:
    miss = [f for f in need_py if not os.path.exists(os.path.join(PKG, f))]
    if miss:
        rec("5-1 五个py文件", FAIL, "缺: %s" % ", ".join(miss))
    else:
        sizes = ", ".join("%s %.1fKB" % (f, os.path.getsize(os.path.join(PKG, f)) / 1024) for f in need_py)
        rec("5-1 五个py文件", OK, sizes)

# 5-2 config 三件套
for f in ("XYT_config.txt", "dp.bin", "offset.txt"):
    p = os.path.join(PKG, "config", f)
    rec("5-2 config/%s" % f, OK if os.path.exists(p) else FAIL,
        "存在 %d 字节" % os.path.getsize(p) if os.path.exists(p) else "缺失")

# offset 内容
off_p = os.path.join(PKG, "config", "offset.txt")
if os.path.exists(off_p):
    vals = read_text(off_p).split()
    if len(vals) >= 2:
        try:
            ox, oy = float(vals[0]), float(vals[1])
            rec("5-4 offset 数值", OK, "x=%.4f y=%.4f（课程原值 0.016/0.01）" % (ox, oy))
        except Exception:
            rec("5-4 offset 数值", FAIL, "不是两个浮点数: %s" % vals)

# 5-3 model 目录
m_p = os.path.join(PKG, "model")
if os.path.isdir(m_p):
    rec("5-3 model 目录", OK, ", ".join(os.listdir(m_p)))
else:
    rec("5-3 model 目录", FAIL, "不存在")

# ============ 语音识别 ============
print("\n--- 第四阶段 语音识别 ---")
sr_dirs = [os.path.join(BASE, "speech_recognition")]
om_hits = []
for root, dirs, files in os.walk(BASE):
    if root.count(os.sep) - BASE.count(os.sep) > 4:
        dirs[:] = []
        continue
    for f in files:
        if f == "offline_encoder.om":
            om_hits.append(os.path.join(root, f))

need = {"offline_encoder.om": None, "sample.wav": None, "vocab.txt": None}
for root, dirs, files in os.walk(BASE):
    if root.count(os.sep) - BASE.count(os.sep) > 4:
        dirs[:] = []
        continue
    for f in files:
        if f in need and need[f] is None:
            need[f] = os.path.join(root, f)
for f, p in need.items():
    rec("6-1 %s" % f, OK if p else FAIL, p if p else "全盘未找到")

# ============ 汇总 ============
print("\n" + "=" * 70)
cnt = {OK: 0, WARN: 0, FAIL: 0}
for r in results:
    cnt[r["status"]] += 1
print(" 汇总:  OK %d 个   !! 警告 %d 个   FAIL %d 个" % (cnt[OK], cnt[WARN], cnt[FAIL]))
print("=" * 70)
if cnt[FAIL]:
    print("\n必须先处理的 FAIL 项:")
    for r in results:
        if r["status"] == FAIL:
            print("  - %s: %s" % (r["item"], r["detail"]))
if cnt[WARN]:
    print("\n需要确认的警告项:")
    for r in results:
        if r["status"] == WARN:
            print("  - %s: %s" % (r["item"], r["detail"]))

out = os.path.join(BASE, "check_result.json")
try:
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n结果已存: %s" % out)
except Exception:
    pass
