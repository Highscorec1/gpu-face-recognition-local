# Registro de pruebas iniciales

## Prueba 1: Verificación de GPU

- Fecha:
- Equipo:
- GPU:
- Comando ejecutado:

```powershell
nvidia-smi
```

- Resultado:
- Evidencia:

## Prueba 2: PyTorch con CUDA

- Fecha:
- Script:

```powershell
python app/test_gpu.py
```

- Resultado esperado:
  - CUDA disponible: True
  - GPU detectada: NVIDIA GeForce RTX ...

- Resultado obtenido:

## Prueba 3: Detección facial

- Fecha:
- Imagen utilizada:
- Script:

```powershell
python app/test_insightface.py
```

- Rostros detectados:
- Observaciones:

## Prueba 4: Comparación facial

- Fecha:
- Imagen 1:
- Imagen 2:
- Script:

```powershell
python app/comparar_rostros.py
```

- Similitud coseno:
- Resultado preliminar:
- Observaciones:

## Variables a controlar

- Iluminación.
- Distancia a cámara.
- Ángulo del rostro.
- Resolución de imagen.
- Uso de lentes, mascarilla, gorra u oclusiones.
- Calidad de cámara.

## Métricas futuras

- Falsos positivos.
- Falsos negativos.
- Precisión.
- Recall.
- Matriz de confusión.
- Tiempo de inferencia.
- FPS.
- Uso de CPU/GPU.
