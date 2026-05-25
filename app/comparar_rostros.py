import torch
import onnxruntime as ort
import cv2
import numpy as np
from insightface.app import FaceAnalysis


print("PyTorch:", torch.__version__)
print("CUDA disponible en PyTorch:", torch.cuda.is_available())

if torch.cuda.is_available():
    print("GPU PyTorch:", torch.cuda.get_device_name(0))

try:
    ort.preload_dlls()
    print("DLLs de ONNX Runtime precargadas correctamente.")
except Exception as e:
    print("No se pudo usar ort.preload_dlls():", e)

print("Providers ONNX Runtime:", ort.get_available_providers())


def obtener_embedding(app, ruta_imagen):
    img = cv2.imread(ruta_imagen)

    if img is None:
        raise FileNotFoundError(f"No se pudo leer la imagen: {ruta_imagen}")

    faces = app.get(img)

    if len(faces) == 0:
        raise ValueError(f"No se detectó rostro en: {ruta_imagen}")

    if len(faces) > 1:
        print(f"Advertencia: se detectaron {len(faces)} rostros. Se usará el primero.")

    return faces[0].embedding


def similitud_coseno(a, b):
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))


app = FaceAnalysis(
    name="buffalo_l",
    providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
)

app.prepare(ctx_id=0, det_size=(640, 640))

img1 = "data/pruebas/persona1.jpg"
img2 = "data/pruebas/persona2.jpg"

emb1 = obtener_embedding(app, img1)
emb2 = obtener_embedding(app, img2)

score = similitud_coseno(emb1, emb2)

print("Similitud coseno:", score)

# Umbral inicial referencial. Luego se debe calibrar con pruebas propias.
if score >= 0.35:
    print("Resultado preliminar: posible misma persona")
else:
    print("Resultado preliminar: posible persona diferente")