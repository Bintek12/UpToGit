import cv2
import sys
import os

image_path = sys.argv[1] if len(sys.argv) > 1 else 'BB1.jpg'

if not os.path.isfile(image_path):
    print(f"❌ No existe el archivo: {image_path}")
    sys.exit(1)

# --- 1. Intentar leer reducida; si el archivo no permite ese flag, leer normal ---
img = None
for flag_name, flag in [
    ("REDUCED_4", cv2.IMREAD_REDUCED_COLOR_4),
    ("REDUCED_2", cv2.IMREAD_REDUCED_COLOR_2),
    ("NORMAL",    cv2.IMREAD_COLOR),
]:
    try:
        img = cv2.imread(image_path, flag)
        if img is not None:
            print(f"📥 Imagen leída con flag: {flag_name}  →  {img.shape[1]}x{img.shape[0]}")
            break
    except cv2.error:
        continue

if img is None:
    print(f"❌ No se pudo leer la imagen: {image_path}")
    sys.exit(1)

# --- 2. Si aún así es muy grande, reescalar a un máximo de 1280 px en el lado mayor ---
MAX_SIDE = 1280
h, w = img.shape[:2]
scale = MAX_SIDE / max(h, w)
if scale < 1.0:
    new_w, new_h = int(w * scale), int(h * scale)
    img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
    print(f"🔧 Re-escalada a {new_w}x{new_h} (máx {MAX_SIDE} px)")

# --- 3. Crear el detector YuNet ---
model_path = "face_detection_yunet_2023mar.onnx"
if not os.path.isfile(model_path):
    print(f"❌ No se encuentra el modelo: {model_path}")
    sys.exit(1)

detector = cv2.FaceDetectorYN.create(model_path, "", (320, 320), 0.9, 0.3, 5000)
detector.setInputSize((img.shape[1], img.shape[0]))

# --- 4. Detectar ---
_, faces = detector.detect(img)
count = 0 if faces is None else len(faces)

print(f"✅ YuNet detectó {count} rostro(s).")
if faces is not None:
    for i, face in enumerate(faces, 1):
        x, y, fw, fh = face[0:4].astype(int)
        print(f"   · Rostro {i}: x={x}, y={y}, ancho={fw}, alto={fh}")