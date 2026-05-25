# Instalación del entorno local para reconocimiento facial

## 1. Objetivo

Implementar un entorno local de pruebas para reconocimiento facial utilizando una GPU NVIDIA, Python, OpenCV, InsightFace, ONNX Runtime GPU y PyTorch.

## 2. Hardware utilizado

- Procesador:
- Memoria RAM:
- GPU NVIDIA:
- VRAM:
- Sistema operativo:

## 3. Software utilizado

- Python:
- NVIDIA Driver:
- CUDA reportado por `nvidia-smi`:
- PyTorch:
- ONNX Runtime GPU:
- InsightFace:
- OpenCV:

## 4. Procedimiento

### 4.1 Verificación de GPU

```powershell
nvidia-smi
```

Guardar captura como evidencia en:

```text
resultados/capturas/
```

### 4.2 Creación de entorno virtual

```powershell
python -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip setuptools wheel
```

### 4.3 Instalación de dependencias

```powershell
pip install -r requirements.txt
```

### 4.4 Prueba de GPU

```powershell
python app/test_gpu.py
```

### 4.5 Prueba de detección facial

Colocar una imagen autorizada en:

```text
data/pruebas/persona1.jpg
```

Ejecutar:

```powershell
python app/test_insightface.py
```

### 4.6 Prueba de comparación facial

Colocar dos imágenes autorizadas:

```text
data/pruebas/persona1.jpg
data/pruebas/persona2.jpg
```

Ejecutar:

```powershell
python app/comparar_rostros.py
```

## 5. Evidencias esperadas

- Captura de `nvidia-smi`.
- Resultado de `torch.cuda.is_available()`.
- Cantidad de rostros detectados.
- Valor de similitud coseno.
- Observaciones de errores, iluminación, ángulo y distancia.

## 6. Observaciones de seguridad

El sistema debe procesar la información localmente, evitando el envío de imágenes biométricas a servicios externos.
