import time
import cv2

device = "/dev/v4l/by-id/usb-USB_Camera_USB_Camera_01.00.00-video-index0"
width, height, fps = 640, 480, 60

cap = cv2.VideoCapture(device, cv2.CAP_V4L2)
if not cap.isOpened():
    raise RuntimeError(f"无法打开相机：{device}")

cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
cap.set(cv2.CAP_PROP_FPS, fps)

print(
    "实际配置:",
    int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
    int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
    cap.get(cv2.CAP_PROP_FPS),
)

# 丢弃预热帧，避免启动阶段影响结果
for _ in range(30):
    ok, _ = cap.read()
    if not ok:
        raise RuntimeError("相机读取预热帧失败")

start = time.perf_counter()
frames = 0
duration = 10.0

while True:
    elapsed = time.perf_counter() - start
    if elapsed >= duration:
        break

    ok, frame = cap.read()
    if not ok or frame is None:
        raise RuntimeError("读取相机帧失败")

    frames += 1
    if frames % 60 == 0:
        print(f"当前平均帧率: {frames / elapsed:.2f} FPS")

actual_fps = frames / (time.perf_counter() - start)
cap.release()

print(f"测试完成：{frames} 帧，实际平均帧率 {actual_fps:.2f} FPS")