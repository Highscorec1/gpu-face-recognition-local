import torch
import onnxruntime as ort
import cv2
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

# ctx_id = 0 usa GPU
# ctx_id = -1 usa CPU
app = FaceAnalysis(
    name="buffalo_l",
    providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
)

app.prepare(ctx_id=0, det_size=(640, 640))

imagen_path = "data/pruebas/persona1.jpg"
img = cv2.imread(imagen_path)

if img is None:
    raise FileNotFoundError(
        f"No se pudo leer la imagen: {imagen_path}. "
        "Coloca una imagen autorizada con ese nombre."
    )

faces = app.get(img)

print("Rostros detectados:", len(faces))

for i, face in enumerate(faces):
    print(f"Rostro {i + 1}")
    print("Bounding box:", face.bbox)
    print("Embedding shape:", face.embedding.shape)