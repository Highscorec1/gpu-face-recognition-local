import torch

print("Versión de PyTorch:", torch.__version__)
print("CUDA disponible:", torch.cuda.is_available())

if torch.cuda.is_available():
    print("GPU detectada:", torch.cuda.get_device_name(0))
    print("Cantidad de GPU:", torch.cuda.device_count())
else:
    print("No se detectó CUDA desde PyTorch.")
