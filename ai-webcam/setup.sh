#!/usr/bin/env bash
# AI Webcam Pro: Python environment, model weights and app launcher. No sudo needed
# (except setup_vcam.sh for the virtual camera itself).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="$HOME/.local/share/ai-webcam"
VENV="$DATA/venv"
MODELS="$DATA/models"
APPDIR="$DATA/app"
mkdir -p "$MODELS" "$APPDIR" "$HOME/.local/share/applications"

echo "== Python environment ($VENV) =="
[ -x "$VENV/bin/python" ] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q torch torchvision --index-url https://download.pytorch.org/whl/cu128
"$VENV/bin/pip" install -q opencv-python-headless numpy
# TensorRT makes the upscaler ~2x faster. Its wheels are large: unpack on disk, not in /tmp (RAM).
mkdir -p "$HOME/.cache/ai-webcam-tmp"
TMPDIR="$HOME/.cache/ai-webcam-tmp" "$VENV/bin/pip" install -q --extra-index-url https://pypi.nvidia.com \
  tensorrt-cu12 onnx || echo "  TensorRT not installed: the app will use PyTorch (slower)"
rm -rf "$HOME/.cache/ai-webcam-tmp"

echo "== Model weights =="
get() {  # url sha256
  local f="$MODELS/$(basename "$1")"
  if [ ! -f "$f" ] || ! echo "$2  $f" | sha256sum -c --status; then
    curl -fL --progress-bar -o "$f.part" "$1" && mv "$f.part" "$f"
  fi
  echo "$2  $f" | sha256sum -c --quiet && echo "  ok $(basename "$f")"
}
get https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth \
    8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292
get https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-wdn-x4v3.pth \
    1641f8c4464b9f097c9fdda5589273713f67cf59f3d909e0bd688f0cee269dca
get https://github.com/PeterL1n/RobustVideoMatting/releases/download/v1.0.0/rvm_mobilenetv3_fp32.torchscript \
    f01e0c9338b9a6a31b881ea6d4360d70c1e549701b3792e14c9ed88d6196c5a1

echo "== App =="
cp "$HERE/engine.py" "$HERE/app.py" "$APPDIR/"
cat > "$HOME/.local/share/applications/io.github.ubuntu_macos_setup.AIWebcam.desktop" <<DESK
[Desktop Entry]
Name=AI Webcam Pro
Comment=Enhance the webcam with AI (1080p, denoise, low light, background blur)
Exec=$VENV/bin/python $APPDIR/app.py
Icon=org.gnome.Snapshot
Terminal=false
Type=Application
Categories=AudioVideo;Video;
Keywords=camera;webcam;virtual;zoom;obs;كاميرا;
StartupWMClass=io.github.ubuntu_macos_setup.AIWebcam
DESK
"$VENV/bin/python" -c "import torch; assert torch.cuda.is_available(), 'CUDA not available'; print('  GPU:', torch.cuda.get_device_name(0))"
echo "Done. Run ai-webcam/setup_vcam.sh once (sudo) for the virtual camera, then open 'AI Webcam Pro'."
