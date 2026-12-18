import cv2
import sys
import os

image_path = sys.argv[1] if len(sys.argv) > 1 else 'BB1.jpg'

if not os.path.isfile(image_path):
    print(f"❌ No existe el archivo: {image_path}")
    sys.exit(1)

# 1. Cargar el modelo YuNet
model_path = "face_detection_yunet_2023mar.onnx"
if not os.path.isfile(model_path):
    print(f"❌ No se encuentra el modelo YuNet en: {model_path}")
    print("   Descárgalo con: wget https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx")
    sys.exit(1)

# 2. Crear el detector
# Los parámetros (score_threshold, nms_threshold, top_k) se pueden ajustar
detector = cv2.FaceDetectorYN.create(model_path, "", (320, 320), 0.9, 0.3, 5000)

# 3. Leer la imagen y obtener sus dimensiones
img = cv2.imread(image_path)
if img is None:
    print(f"❌ No se pudo leer la imagen: {image_path}")
    sys.exit(1)

h, w = img.shape[:2]

# 4. El detector necesita saber el tamaño de la imagen de entrada
detector.setInputSize((w, h))

# 5. Realizar la detección
# 'faces' será una tupla. El primer elemento es el número de rostros.
# El segundo es un array con los datos de cada rostro (o None si no hay).
_, faces = detector.detect(img)

if faces is None:
    count = 0
else:
    count = len(faces)

print(f"✅ YuNet detectó {count} rostro(s).")

# Si quieres ver las coordenadas, puedes iterar sobre 'faces'
if faces is not None:
    for i, face in enumerate(faces, 1):
        # face[0:4] contiene [x, y, w, h] del rectángulo del rostro
        x, y, fw, fh = face[0:4].astype(int)
        print(f"   · Rostro {i}: x={x}, y={y}, ancho={fw}, alto={fh}")