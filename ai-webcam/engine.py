"""AI Webcam engine: 720p webcam -> GPU enhancement (FP16) -> 1080p virtual camera.

Pipeline (one CUDA stream, tensors stay in VRAM between stages):
  capture thread (V4L2, MJPEG, newest frame only)
  -> upload -> colour / low-light (auto white balance, adaptive gamma, saturation)
  -> background matte (Robust Video Matting, recurrent, runs on a small copy)
  -> super-resolution + denoise (Real-ESRGAN realesr-general-x4v3 / wdn blend)
  -> 1920x1080 -> edge-aware sharpening -> background blur composite
  -> YUYV 4:2:2 on the GPU -> v4l2loopback (/dev/videoN)

No UI code here: app.py drives it, and `python3 engine.py --bench` runs it headless.
"""
import fcntl
import os
import struct
import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

DATA = os.path.join(os.path.expanduser("~"), ".local", "share", "ai-webcam")
MODELS = os.path.join(DATA, "models")
OUT_W, OUT_H = 1920, 1080
VCAM_LABEL = "AI_Webcam_Pro"


# ============================================================ settings
@dataclass
class Settings:
    """Changed live by the UI; the engine reads it every frame."""
    camera: str = "/dev/video0"
    output: str | None = None            # None = find the "AI_Webcam_Pro" loopback device
    output_on: bool = True
    upscale: bool = True                 # AI super-resolution + denoise
    sr_quality: int = 0                  # 0 = fast (SR on 640x360, ~15 ms TensorRT), 1 = quality (960x540, ~32 ms)
    denoise: float = 0.6                 # 0 keeps grain, 1 strongest clean-up
    ai_strength: float = 0.7             # how far the AI may change the picture (0..1)
    color: float = 0.5                   # low-light / colour boost 0..1
    sharpen: float = 0.4                 # 0..1
    blur: int = 0                        # 0 off, 1 light, 2 strong
    mirror: bool = False                 # mirror the output (preview is always as sent)
    split: bool = False                  # preview: left = original, right = enhanced
    preview: bool = True


@dataclass
class Stats:
    fps: float = 0.0
    gpu_ms: float = 0.0                  # GPU time of the enhancement stages
    frame_ms: float = 0.0                # whole loop: upload -> GPU -> YUYV download -> write
    latency_ms: float = 0.0              # camera frame arrival -> written to the virtual camera
    vram_mb: float = 0.0
    output: str = ""
    error: str = ""
    backend: str = ""
    history: list = field(default_factory=list)


# ============================================================ helpers
def video_devices():
    """[(path, name)] for every /dev/videoN."""
    out = []
    base = "/sys/class/video4linux"
    for n in sorted(os.listdir(base) if os.path.isdir(base) else [], key=lambda s: int(s[5:] or 0)):
        try:
            name = open(os.path.join(base, n, "name")).read().strip()
        except OSError:
            name = n
        out.append(("/dev/" + n, name))
    return out


def find_vcam():
    """The v4l2loopback device made by setup_vcam.sh (or any loopback device)."""
    devs = video_devices()
    for path, name in devs:
        if name == VCAM_LABEL:
            return path
    for path, name in devs:
        if "dummy" in name.lower() or "loopback" in name.lower():
            return path
    return None


# ============================================================ camera controls
V4L2_CID_EXPOSURE_AUTO_PRIORITY = 0x009A0903
V4L2_CID_PRIVACY = 0x009A0910
V4L2_CID_BACKLIGHT_COMPENSATION = 0x0098091C
V4L2_CID_SHARPNESS = 0x0098091B
# Camera settings used while the app runs (restored when it stops):
# full backlight compensation (exposes for the face, not the lamps behind it) and little
# in-camera sharpening (it draws white outlines; the GPU sharpens more cleanly).
CAMERA_TUNING = {V4L2_CID_BACKLIGHT_COMPENSATION: 2, V4L2_CID_SHARPNESS: 1}          # 1 = camera privacy switch / shutter / Fn key is on
VIDIOC_G_CTRL = 0xC008561B
VIDIOC_S_CTRL = 0xC008561C             # _IOWR('V', 28, struct v4l2_control {u32 id; s32 value})


def get_control(device, cid):
    try:
        fd = os.open(device, os.O_RDWR)
    except OSError:
        return None
    try:
        buf = bytearray(struct.pack("Ii", cid, 0))
        fcntl.ioctl(fd, VIDIOC_G_CTRL, buf)
        return struct.unpack("Ii", buf)[1]
    except OSError:
        return None
    finally:
        os.close(fd)


def set_control(device, cid, value):
    """Set a V4L2 camera control; quietly does nothing if the camera lacks it."""
    try:
        fd = os.open(device, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.ioctl(fd, VIDIOC_S_CTRL, bytearray(struct.pack("Ii", cid, value)))
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


# ============================================================ capture
class Capture:
    """Reads the webcam in its own thread and keeps only the newest frame,
    so a slow frame never queues up old ones (low latency)."""

    def __init__(self, device, width=1280, height=720, fps=30):
        self.device, self.size, self.fps = device, (width, height), fps
        self.frame = None
        self.stamp = 0.0
        self.seq = 0
        self.cond = threading.Condition()
        self.running = False
        self.error = ""

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True, name="capture")
        self.thread.start()

    def stop(self):
        self.running = False
        with self.cond:
            self.cond.notify_all()
        if getattr(self, "thread", None):
            self.thread.join(timeout=2)

    def _open(self):
        # Many webcams halve their frame rate in dim light (longer exposure). Keep 30 fps:
        # the AI denoise and low-light boost handle the darker, noisier picture better.
        set_control(self.device, V4L2_CID_EXPOSURE_AUTO_PRIORITY, 0)
        if not hasattr(self, "saved_controls"):
            self.saved_controls = {cid: get_control(self.device, cid) for cid in CAMERA_TUNING}
        for cid, value in CAMERA_TUNING.items():
            set_control(self.device, cid, value)
        cap = cv2.VideoCapture(self.device, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 2)       # 1 buffer makes this camera drop every other frame (15 fps)
        return cap

    def _run(self):
        cap = self._open()
        if not cap.isOpened():
            self.error = f"Cannot open {self.device}"
            self.running = False
            return
        fails = 0
        while self.running:
            ok, img = cap.read()
            if not ok:
                fails += 1
                if fails > 30:          # camera unplugged or taken by another app: retry
                    cap.release()
                    time.sleep(1)
                    cap = self._open()
                    fails = 0
                continue
            fails = 0
            if self.seq % 30 == 0:          # a black picture is usually the privacy switch
                black = float(img[::16, ::16].max()) < 3
                self.error = ("Camera privacy mode is on: open the lens cover or press the camera key "
                              "(often Fn + F6)") if black and get_control(self.device, V4L2_CID_PRIVACY) == 1 else ""
            with self.cond:
                self.frame, self.stamp = img, time.perf_counter()
                self.seq += 1
                self.cond.notify_all()
        cap.release()
        for cid, value in getattr(self, "saved_controls", {}).items():
            if value is not None:
                set_control(self.device, cid, value)

    def wait(self, last_seq, timeout=1.0):
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq or not self.running, timeout)
            return self.frame, self.stamp, self.seq


class ImageSource(Capture):
    """Feeds one picture at 30 fps instead of a webcam (for testing: --image photo.jpg)."""

    def _run(self):
        img = cv2.resize(cv2.imread(self.device), self.size)
        while self.running:
            time.sleep(1 / self.fps)
            with self.cond:
                self.frame, self.stamp = img, time.perf_counter()
                self.seq += 1
                self.cond.notify_all()


# ============================================================ virtual camera (raw V4L2, no extra library)
V4L2_BUF_TYPE_VIDEO_OUTPUT = 2
V4L2_FIELD_NONE = 1
V4L2_COLORSPACE_SMPTE170M = 1
V4L2_PIX_FMT_YUYV = int.from_bytes(b"YUYV", "little")
VIDIOC_S_FMT = 0xC0D05605             # _IOWR('V', 5, struct v4l2_format), sizeof = 208 on 64-bit


class VirtualCamera:
    def __init__(self, path, width=OUT_W, height=OUT_H):
        self.path, self.width, self.height = path, width, height
        self.fd = os.open(path, os.O_WRONLY)
        pix = struct.pack("12I", width, height, V4L2_PIX_FMT_YUYV, V4L2_FIELD_NONE, width * 2,
                          width * height * 2, V4L2_COLORSPACE_SMPTE170M, 0, 0, 0, 0, 0)
        fmt = struct.pack("I4x", V4L2_BUF_TYPE_VIDEO_OUTPUT) + pix + bytes(208 - 8 - len(pix))
        fcntl.ioctl(self.fd, VIDIOC_S_FMT, bytearray(fmt))

    def write(self, data):
        os.write(self.fd, data)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


# ============================================================ models
class SRVGGNetCompact(nn.Module):
    """Real-ESRGAN's compact network (realesr-general-x4v3): 32 3x3 convs + pixel shuffle."""

    def __init__(self, num_feat=64, num_conv=32, upscale=4):
        super().__init__()
        self.upscale = upscale
        body = [nn.Conv2d(3, num_feat, 3, 1, 1), nn.PReLU(num_parameters=num_feat)]
        for _ in range(num_conv):
            body += [nn.Conv2d(num_feat, num_feat, 3, 1, 1), nn.PReLU(num_parameters=num_feat)]
        body.append(nn.Conv2d(num_feat, 3 * upscale * upscale, 3, 1, 1))
        self.body = nn.ModuleList(body)
        self.upsampler = nn.PixelShuffle(upscale)

    def forward(self, x):
        out = x
        for layer in self.body:
            out = layer(out)
        return self.upsampler(out) + F.interpolate(x, scale_factor=self.upscale, mode="nearest")


def _load_state(path):
    sd = torch.load(path, map_location="cpu", weights_only=True)
    return sd.get("params_ema") or sd.get("params") or sd


class SuperRes:
    """realesr-general-x4v3 with the 'denoise strength' blend between the two official
    checkpoints (x4v3 = strong clean-up, wdn-x4v3 = keeps texture), as in Real-ESRGAN."""

    def __init__(self, device):
        self.device = device
        self.a = _load_state(os.path.join(MODELS, "realesr-general-x4v3.pth"))
        self.b = _load_state(os.path.join(MODELS, "realesr-general-wdn-x4v3.pth"))
        self.net = SRVGGNetCompact().eval()
        self.strength = None
        self.set_denoise(0.6)

    def set_denoise(self, strength):
        strength = round(float(strength), 2)
        if strength == self.strength:
            return
        self.strength = strength
        sd = {k: strength * self.a[k] + (1 - strength) * self.b[k] for k in self.a}
        self.net.load_state_dict(sd)
        self.net = self.net.to(self.device, dtype=torch.float16, memory_format=torch.channels_last)

    @torch.inference_mode()
    def __call__(self, x):                 # x: 1x3xHxW fp16 in 0..1
        return self.net(x.contiguous(memory_format=torch.channels_last)).clamp_(0, 1)


class TRTUpscaler:
    """TensorRT FP16 engines for the super-resolution net (about 2-3x faster than PyTorch).

    TensorRT bakes the weights in, so there is one engine per input size and denoise level
    (the slider snaps to 0, 0.25, 0.5, 0.75, 1). Engines are built in a background thread
    the first time and saved under ~/.local/share/ai-webcam/trt; until one is ready the
    PyTorch model is used, so the video never stops."""

    LEVELS = (0.0, 0.25, 0.5, 0.75, 1.0)

    def __init__(self, sr):
        import tensorrt as trt
        self.trt = trt
        self.sr = sr
        self.logger = trt.Logger(trt.Logger.ERROR)
        self.runtime = trt.Runtime(self.logger)
        self.dir = os.path.join(DATA, "trt", f"{trt.__version__}-{torch.cuda.get_device_name(0).replace(' ', '_')}")
        os.makedirs(self.dir, exist_ok=True)
        self.engines = {}          # (w, h, level) -> (engine, context)
        self.building = None
        self.status = ""
        self.lock = threading.Lock()

    @classmethod
    def level(cls, strength):
        return min(cls.LEVELS, key=lambda v: abs(v - strength))

    def _path(self, w, h, lvl):
        return os.path.join(self.dir, f"sr-{w}x{h}-dn{int(lvl * 100)}.plan")

    def get(self, w, h, strength):
        """A ready (engine, context) or None (and start building it)."""
        key = (w, h, self.level(strength))
        if key in self.engines:
            return self.engines[key]
        path = self._path(*key)
        if os.path.exists(path):
            try:
                with open(path, "rb") as f:
                    eng = self.runtime.deserialize_cuda_engine(f.read())
                self.engines[key] = (eng, eng.create_execution_context())
                return self.engines[key]
            except Exception:
                os.remove(path)
        with self.lock:
            if self.building is None:
                self.building = key
                threading.Thread(target=self._build, args=(key,), daemon=True, name="trt-build").start()
        return None

    def _build(self, key):
        w, h, lvl = key
        trt = self.trt
        try:
            self.status = f"optimizing for your GPU ({w}x{h}, denoise {lvl:g})…"
            net = SRVGGNetCompact().eval()
            net.load_state_dict({k: lvl * self.sr.a[k] + (1 - lvl) * self.sr.b[k] for k in self.sr.a})
            onnx_path = self._path(*key)[:-5] + ".onnx"
            net = net.to("cuda").half()          # an fp16 ONNX keeps inputs/outputs fp16 in TensorRT
            torch.onnx.export(net, torch.zeros(1, 3, h, w, device="cuda", dtype=torch.float16), onnx_path,
                              input_names=["x"], output_names=["y"], opset_version=17, dynamo=False)
            builder = trt.Builder(self.logger)
            flags = 0
            if hasattr(trt.NetworkDefinitionCreationFlag, "STRONGLY_TYPED"):
                flags = 1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED)
            network = builder.create_network(flags)
            parser = trt.OnnxParser(network, self.logger)
            with open(onnx_path, "rb") as f:
                if not parser.parse(f.read()):
                    raise RuntimeError(parser.get_error(0))
            config = builder.create_builder_config()
            if not flags and hasattr(trt.BuilderFlag, "FP16"):
                config.set_flag(trt.BuilderFlag.FP16)
            config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 1 << 30)
            plan = builder.build_serialized_network(network, config)
            if plan is None:
                raise RuntimeError("TensorRT build failed")
            tmp = self._path(*key) + ".tmp"
            with open(tmp, "wb") as f:
                f.write(plan)
            os.replace(tmp, self._path(*key))
            os.remove(onnx_path)
            self.status = ""
        except Exception as e:
            self.status = f"TensorRT: {type(e).__name__}: {e}"[:160]
        finally:
            self.building = None

    def run(self, ctx, x):
        eng, context = ctx
        n, c, h, w = x.shape
        out = torch.empty((1, 3, h * 4, w * 4), device=x.device, dtype=torch.float16)
        x = x.contiguous()
        context.set_tensor_address("x", x.data_ptr())
        context.set_tensor_address("y", out.data_ptr())
        context.execute_async_v3(torch.cuda.current_stream().cuda_stream)
        return out.clamp_(0, 1)


class Matting:
    """Robust Video Matting (MobileNetV3). Recurrent state makes the edge stable over time."""

    def __init__(self, device):
        self.device = device
        m = torch.jit.load(os.path.join(MODELS, "rvm_mobilenetv3_fp32.torchscript"), map_location=device)
        try:
            self.model = torch.jit.freeze(m.eval().half())
            self.dtype = torch.float16
            self.model(torch.zeros(1, 3, 256, 256, device=device, dtype=self.dtype), None, None, None, None,
                       torch.tensor(0.5))
        except Exception:                  # some PyTorch builds cannot run the scripted model in fp16
            self.model = torch.jit.freeze(torch.jit.load(
                os.path.join(MODELS, "rvm_mobilenetv3_fp32.torchscript"), map_location=device).eval())
            self.dtype = torch.float32
        self.rec = [None] * 4

    def reset(self):
        self.rec = [None] * 4

    @torch.inference_mode()
    def __call__(self, x, ratio=0.4):      # x: 1x3xHxW (0..1) -> alpha 1x1xHxW
        if (x.shape, ratio) != getattr(self, "_shape", None):   # new size: old memory does not fit
            self.rec = [None] * 4
            self._shape = (x.shape, ratio)
        fgr, pha, *self.rec = self.model(x.to(self.dtype), *self.rec, torch.tensor(ratio))
        return pha.to(x.dtype)


# ============================================================ image operations (all on the GPU)
def gaussian_kernel(sigma, device, dtype):
    r = max(1, int(sigma * 3))
    t = torch.arange(-r, r + 1, device=device, dtype=torch.float32)
    k = torch.exp(-(t * t) / (2 * sigma * sigma))
    return (k / k.sum()).to(dtype)


def blur(x, sigma):
    k = gaussian_kernel(sigma, x.device, x.dtype)
    c = x.shape[1]
    r = (k.numel() - 1) // 2
    x = F.conv2d(F.pad(x, (r, r, 0, 0), mode="replicate"), k.view(1, 1, 1, -1).repeat(c, 1, 1, 1), groups=c)
    return F.conv2d(F.pad(x, (0, 0, r, r), mode="replicate"), k.view(1, 1, -1, 1).repeat(c, 1, 1, 1), groups=c)


class ColorFix:
    """Gray-world white balance + adaptive gamma (lifts dark frames) + a little saturation.
    Frame statistics are smoothed over time so the picture never flickers."""

    def __init__(self):
        self.gain = None
        self.mean = None

    @torch.inference_mode()
    def __call__(self, x, amount):
        if amount <= 0:
            return x
        small = F.avg_pool2d(x.float(), 8)
        ch = small.mean(dim=(2, 3), keepdim=True)                      # 1x3x1x1
        luma = (0.299 * ch[:, 0] + 0.587 * ch[:, 1] + 0.114 * ch[:, 2]).clamp(1e-3, 1)
        gain = (luma.view(1, 1, 1, 1) / ch.clamp(min=1e-3)).clamp(0.85, 1.2)   # gentle: warm rooms stay warm
        m = small.mean()
        self.gain = gain if self.gain is None else self.gain * 0.92 + gain * 0.08
        self.mean = m if self.mean is None else self.mean * 0.92 + m * 0.08
        wb = 1 + (self.gain - 1) * (0.4 * amount)
        y = x.float() * wb
        # adaptive gamma: aim the average brightness at ~0.45, more strongly when the room is dark
        target = 0.45
        g = torch.log(torch.tensor(target, device=x.device)) / torch.log(self.mean.clamp(0.03, 0.95))
        gamma = (1 + (g.clamp(0.45, 1.3) - 1) * amount)
        y = y.clamp(0, 1).pow(gamma)
        # gentle S-curve for contrast, then saturation
        y = y + (0.3 * amount) * (y * y * (3 - 2 * y) - y)          # smoothstep blend
        lum = (0.299 * y[:, 0:1] + 0.587 * y[:, 1:2] + 0.114 * y[:, 2:3])
        y = lum + (y - lum) * (1 + 0.25 * amount)
        y = shadow_lift(y.clamp(0, 1), amount * 0.4)       # light touch; portrait_light does the face
        return y.clamp(0, 1).to(x.dtype)


def shadow_lift(y, amount):
    """Local tone mapping (like a phone's 'smart HDR'): brightens regions that are dark
    compared with the target, e.g. a face in front of bright ceiling lights or a window,
    and leaves bright areas alone. Works on a blurred brightness map, so there are no halos
    around small details."""
    if amount <= 0:
        return y
    h, w = y.shape[-2:]
    lum = (0.299 * y[:, 0:1] + 0.587 * y[:, 1:2] + 0.114 * y[:, 2:3])
    small = F.interpolate(lum, size=(h // 8, w // 8), mode="area")
    local = F.interpolate(blur(small, 6), size=(h, w), mode="bilinear", align_corners=False).clamp(0.02, 1)
    target = 0.42
    gain = (target / local).clamp(1, 1 + 1.8 * amount) ** (0.8 * amount)   # only ever brighten
    # Only dark pixels are lifted: a bright wall next to a dark face keeps its brightness,
    # so no glowing outline appears around the head.
    dark = (1 - lum / 0.7).clamp(0, 1) ** 1.5
    out = y * (1 + (gain - 1) * dark)
    # smooth shoulder above 0.8 so lifted skin does not clip and lamps keep their shape
    k = 0.8
    over = (out - k).clamp(min=0)
    out = torch.where(out > k, k + (1 - k) * torch.tanh(over / (1 - k)), out)
    # pixels that were already near white keep their (neutral) colour
    white = ((y.min(dim=1, keepdim=True).values - 0.85) / 0.15).clamp(0, 1)
    return out * (1 - white) + y * white


def sharpen(x, amount):
    """Unsharp mask that only boosts real edges and limits overshoot (no halos)."""
    if amount <= 0:
        return x
    detail = x - blur(x, 1.2)
    edge = detail.abs().mean(dim=1, keepdim=True)
    mask = (edge * 25).clamp(0, 1)                                    # flat skin/noise -> ~0
    return (x + amount * 1.2 * mask * detail.clamp(-0.035, 0.035)).clamp(0, 1)


def to_yuyv(rgb):
    """1x3xHxW (0..1) -> HxWx2 uint8 YUYV, BT.601 limited range (what webcams send)."""
    r, g, b = rgb[0, 0].float(), rgb[0, 1].float(), rgb[0, 2].float()
    y = 16 + 219 * (0.299 * r + 0.587 * g + 0.114 * b)
    u = 128 + 224 * (-0.168736 * r - 0.331264 * g + 0.5 * b)
    v = 128 + 224 * (0.5 * r - 0.418688 * g - 0.081312 * b)
    u = (u[:, 0::2] + u[:, 1::2]) * 0.5
    v = (v[:, 0::2] + v[:, 1::2]) * 0.5
    h, w = y.shape
    out = torch.empty((h, w // 2, 4), device=rgb.device, dtype=torch.float32)
    out[..., 0], out[..., 1], out[..., 2], out[..., 3] = y[:, 0::2], u, y[:, 1::2], v
    return out.round_().clamp_(0, 255).to(torch.uint8).view(h, w * 2)


# ============================================================ engine
class Engine:
    def __init__(self, settings=None, on_preview=None):
        self.s = settings or Settings()
        self.stats = Stats()
        self.on_preview = on_preview       # called from the engine thread with (HxWx3 uint8 RGB)
        self.running = False
        self.device = torch.device("cuda")
        torch.backends.cudnn.benchmark = True
        self.sr = SuperRes(self.device)
        try:
            self.trt = TRTUpscaler(self.sr)
        except Exception:                  # TensorRT not installed: PyTorch only
            self.trt = None
        self.matting = Matting(self.device)
        self.color = ColorFix()
        self.vcam = None
        self.cap = None
        self.pinned = None
        self.yuyv_host = torch.empty((OUT_H, OUT_W * 2), dtype=torch.uint8).pin_memory()
        self.preview_host = None

    # ------------------------------------------------------------------ control
    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True, name="engine")
        self.thread.start()

    def stop(self):
        self.running = False
        if getattr(self, "thread", None):
            self.thread.join(timeout=3)
        self._close_output()

    def _close_output(self):
        if self.vcam:
            self.vcam.close()
            self.vcam = None

    def _ensure_output(self):
        if not self.s.output_on:
            if self.vcam:
                self._close_output()
            self.stats.output = "off"
            return
        path = self.s.output or find_vcam()
        if self.vcam and self.vcam.path == path:
            return
        self._close_output()
        if not path:
            self.stats.output = "no virtual camera (run setup_vcam.sh)"
            return
        try:
            self.vcam = VirtualCamera(path)
            self.stats.output = path
        except OSError as e:
            self.stats.output = f"{path}: {e.strerror}"

    # ------------------------------------------------------------------ one frame
    @torch.inference_mode()
    def process(self, img_bgr):
        """720p BGR uint8 numpy -> (1080p RGB fp16 tensor on GPU, original fp16 tensor)."""
        s = self.s
        h, w = img_bgr.shape[:2]
        if self.pinned is None or self.pinned.shape != (h, w, 3):
            self.pinned = torch.empty((h, w, 3), dtype=torch.uint8).pin_memory()
        self.pinned.numpy()[:] = img_bgr
        x = self.pinned.to(self.device, non_blocking=True)
        x = x.permute(2, 0, 1).flip(0).unsqueeze(0).to(torch.float16).div_(255)   # 1x3xHxW RGB
        orig = x
        x = self.color(x, s.color)

        alpha = None
        if s.blur or s.color > 0:
            alpha = self.matting(x, 0.4 if h <= 720 else 0.3)
            if s.color > 0:
                x = self.portrait_light(x, alpha, s.color)
        else:
            self.matting.reset()

        base = F.interpolate(x, size=(OUT_H, OUT_W), mode="bilinear", align_corners=False)
        if s.upscale:
            self.sr.set_denoise(s.denoise)
            sr_in = (640, 360) if s.sr_quality == 0 else (960, 540)
            small = F.interpolate(x, size=sr_in[::-1], mode="area")
            ctx = self.trt.get(sr_in[0], sr_in[1], s.denoise) if self.trt else None
            y = self.trt.run(ctx, small) if ctx else self.sr(small)              # 4x
            self.stats.backend = "TensorRT FP16" if ctx else "PyTorch FP16"
            y = F.interpolate(y, size=(OUT_H, OUT_W), mode="bilinear", antialias=True, align_corners=False)
            # Keep the AI close to the real picture: it may clean noise and refine detail, but
            # large changes (bright outlines on strong edges, painted-looking skin) are capped.
            limit = 0.03 + 0.07 * s.ai_strength
            y = base + (y - base).clamp(-limit, limit) * (0.4 + 0.6 * s.ai_strength)
            if s.sharpen > 0:
                # Put back the camera's real 720p texture on edges (the AI ran on a smaller copy).
                # Worked out at 720p and then enlarged: 2.25x fewer pixels than doing it at 1080p.
                d = x - blur(x, 0.8)
                edges = ((blur(d.abs().mean(1, keepdim=True), 1.0) - 0.008) * 40).clamp(0, 1)
                det = F.interpolate(d.clamp(-0.04, 0.04) * edges, size=(OUT_H, OUT_W), mode="bilinear",
                                    align_corners=False)
                y = (y + (0.6 + 0.8 * s.sharpen) * det).clamp(0, 1)
        else:
            y = base
        y = sharpen(y, s.sharpen)

        if alpha is not None and s.blur:
            a = F.interpolate(alpha, size=(OUT_H, OUT_W), mode="bilinear", align_corners=False)
            sigma = 6 if s.blur == 1 else 14
            bg = F.interpolate(blur(F.interpolate(y, scale_factor=0.25, mode="area"), sigma / 4 * 2),
                               size=(OUT_H, OUT_W), mode="bilinear", align_corners=False)
            y = a * y + (1 - a) * bg
        if s.mirror:
            y = y.flip(3)
        return y, orig

    def portrait_light(self, x, alpha, amount):
        """Expose the person, not the room: the matte from Robust Video Matting says where the
        person is, and their average brightness is pulled toward a healthy level (smoothly over
        time). Like 'portrait lighting', it fixes faces in front of bright lamps or windows."""
        a = alpha.float()
        lum = (0.299 * x[:, 0:1] + 0.587 * x[:, 1:2] + 0.114 * x[:, 2:3]).float()
        # brightness of the person's mid-tones (skin), ignoring black clothes and hair
        mask = a * (lum > 0.06).float()
        mean = (lum * mask).sum() / mask.sum().clamp(min=1)
        self.person_mean = mean if getattr(self, "person_mean", None) is None else \
            self.person_mean * 0.9 + mean * 0.1
        target = 0.36
        # stays a GPU tensor (no waiting for the GPU); no person -> mask sum ~0 -> mean ~0 -> but
        # the matte is ~0 everywhere too, so nothing changes
        gain = (target / self.person_mean.clamp(min=0.03)).clamp(1.0, 2.6) ** (0.5 + amount)
        # shrink the matte a little, then soften it: the lift stays inside the person, so the
        # bright wall right next to the head is never brightened (that made a white outline)
        inner = -F.max_pool2d(-a, 9, stride=1, padding=4)
        soft = F.avg_pool2d(F.avg_pool2d(inner, 15, stride=1, padding=7), 15, stride=1, padding=7)
        darkw = (1 - lum / 0.75).clamp(0, 1)                 # bright pixels stay as they are
        y = x.float() * (1 + (gain - 1) * soft * darkw)
        # gentle shoulder so skin highlights do not clip
        k = 0.85
        y = torch.where(y > k, k + (1 - k) * torch.tanh((y - k) / (1 - k)), y)
        return y.clamp(0, 1).to(x.dtype)

    def _preview(self, y, orig):
        pw, ph = 960, 540
        p = F.interpolate(y, size=(ph, pw), mode="area")
        if self.s.split:
            o = F.interpolate(orig, size=(ph, pw), mode="bilinear", align_corners=False)
            if self.s.mirror:
                o = o.flip(3)
            p = p.clone()
            p[..., : pw // 2] = o[..., : pw // 2]
            p[..., pw // 2 - 1: pw // 2 + 1] = 1.0
        p = (p[0].permute(1, 2, 0).float() * 255).round_().to(torch.uint8)
        if self.preview_host is None:
            self.preview_host = torch.empty((ph, pw, 3), dtype=torch.uint8).pin_memory()
        self.preview_host.copy_(p)
        return self.preview_host.numpy().copy()

    def _run(self):
        try:
            self._loop()
        except Exception as e:  # report to the UI instead of dying silently
            import traceback
            traceback.print_exc()
            self.stats.error = f"{type(e).__name__}: {e}"
        finally:
            if self.cap:
                self.cap.stop()
            self._close_output()
            self.running = False

    def _loop(self):
        start_ev, end_ev = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        seq, frames, t_fps = 0, 0, time.perf_counter()
        camera = None
        last_out_check = 0
        while self.running:
            if camera != self.s.camera:            # camera changed in the UI
                if self.cap:
                    self.cap.stop()
                camera = self.s.camera
                self.cap = (ImageSource if os.path.isfile(camera) and not camera.startswith("/dev/")
                            else Capture)(camera)
                self.cap.start()
                self.matting.reset()
            now = time.perf_counter()
            if now - last_out_check > 1:
                self._ensure_output()
                last_out_check = now
            img, stamp, seq2 = self.cap.wait(seq)
            self.stats.error = self.cap.error
            if img is None or seq2 == seq:
                continue
            seq = seq2
            t0 = time.perf_counter()
            start_ev.record()
            y, orig = self.process(img)
            end_ev.record()
            yuyv = to_yuyv(y)
            self.yuyv_host.copy_(yuyv.view(OUT_H, OUT_W * 2))     # waits for the GPU
            gpu_ms = start_ev.elapsed_time(end_ev)
            if self.vcam:
                try:
                    self.vcam.write(self.yuyv_host.numpy().data)
                except OSError as e:
                    self.stats.output = f"{self.vcam.path}: {e.strerror}"
                    self._close_output()
            t1 = time.perf_counter()
            if self.s.preview and self.on_preview:
                self.on_preview(self._preview(y, orig))
            st = self.stats
            st.gpu_ms = st.gpu_ms * 0.9 + gpu_ms * 0.1 if st.gpu_ms else gpu_ms
            st.frame_ms = st.frame_ms * 0.9 + (t1 - t0) * 1000 * 0.1 if st.frame_ms else (t1 - t0) * 1000
            st.latency_ms = st.latency_ms * 0.9 + (t1 - stamp) * 1000 * 0.1 if st.latency_ms else (t1 - stamp) * 1000
            frames += 1
            if t1 - t_fps >= 1:
                st.fps = frames / (t1 - t_fps)
                st.vram_mb = torch.cuda.memory_reserved() / 2**20
                st.history = (st.history + [st.frame_ms])[-60:]
                frames, t_fps = 0, t1


# ============================================================ command line
def bench(seconds=10, **overrides):
    """Headless test: python3 engine.py --bench [--fast] [--blur 2] [--no-output]"""
    s = Settings(**overrides)
    eng = Engine(s)
    eng.start()
    t_end = time.time() + seconds
    while time.time() < t_end and eng.running:
        time.sleep(1)
        st = eng.stats
        print(f"fps {st.fps:5.1f}  gpu {st.gpu_ms:5.1f} ms  frame {st.frame_ms:5.1f} ms  "
              f"latency {st.latency_ms:5.1f} ms  vram {st.vram_mb:5.0f} MB  {st.backend}  out {st.output}  "
              f"{st.error}{eng.trt.status if eng.trt else ''}",
              flush=True)
    eng.stop()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--seconds", type=int, default=10)
    ap.add_argument("--camera", default="/dev/video0", help="device, or a picture file for testing")
    ap.add_argument("--quality", action="store_true")
    ap.add_argument("--blur", type=int, default=0)
    ap.add_argument("--no-upscale", action="store_true")
    ap.add_argument("--no-output", action="store_true")
    a = ap.parse_args()
    bench(a.seconds, camera=a.camera, sr_quality=1 if a.quality else 0, blur=a.blur,
          upscale=not a.no_upscale, output_on=not a.no_output)
