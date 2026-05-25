# Proyecto de tesis: Reconocimiento facial local con GPU NVIDIA

## Objetivo

Implementar un entorno local para pruebas de reconocimiento facial utilizando Python, OpenCV, InsightFace, ONNX Runtime GPU y PyTorch con aceleración NVIDIA CUDA.

## Enfoque inicial

La primera fase no entrena un modelo desde cero. Se trabaja con modelos preentrenados para:

- detectar rostros;
- extraer embeddings faciales;
- comparar similitud entre rostros;
- validar uso de GPU NVIDIA;
- documentar evidencias técnicas para la tesis.

## Estructura del proyecto

```text
tesis_reconocimiento_facial_local/
│
├── app/
│   ├── test_gpu.py
│   ├── test_insightface.py
│   └── comparar_rostros.py
│
├── data/
│   ├── pruebas/
│   └── rostros_autorizados/
│
├── resultados/
│   ├── capturas/
│   └── logs/
│
├── docs/
│   ├── instalacion.md
│   ├── pruebas.md
│   └── Guia_documentacion_tesis_reconocimiento_facial.pdf
│
├── modelos/
├── requirements.txt
└── README.md
```

## Orden recomendado

1. Verificar NVIDIA con `nvidia-smi`.
2. Crear entorno virtual.
3. Instalar dependencias.
4. Ejecutar `app/test_gpu.py`.
5. Ejecutar `app/test_insightface.py`.
6. Ejecutar `app/comparar_rostros.py`.

## Nota ética y legal

Usar únicamente imágenes autorizadas. Los datos biométricos deben protegerse con controles de acceso, retención limitada y procesamiento local.

## Mejoras incorporadas en esta revisión

### Seguridad local y trazabilidad
- Se agregó creación automática de carpetas críticas mediante `app/settings.py`.
- Se agregó tabla `auditoria_acciones` para registrar acciones administrativas.
- Se agregó tabla `usuarios_sistema` con usuario local inicial `LOCAL_ADMIN`.
- Se agregó tabla `configuracion_sistema` para parámetros como retención de eventos.
- La eliminación normal de usuarios ahora funciona como **baja lógica**: el usuario queda inactivo, pero se conserva trazabilidad.
- Se mantiene una opción separada de **eliminación definitiva**, pensada solo para administración.

### Respaldo y retención
- Nueva acción de backup de la base SQLite desde la pantalla Configuración.
- Nueva acción de limpieza de eventos antiguos con retención configurable en días.
- La limpieza puede eliminar registros antiguos y capturas asociadas.

### Auditoría y estado del sistema
- La pantalla Configuración ahora muestra estado de BD, cantidad de usuarios, grupos, embeddings, verificaciones y disponibilidad de CUDA/ONNX.
- Se agregó tabla visual de auditoría de acciones.

### Métricas biométricas para tesis
- Nuevo script: `app/calcular_metricas_biometricas.py`.
- Permite calcular accuracy, precision, recall, F1 y matriz de confusión desde un CSV de evaluación manual.
- Archivo de ejemplo: `data/evaluacion_manual_ejemplo.csv`.

Ejemplo:

```bash
python -m app.calcular_metricas_biometricas --csv data/evaluacion_manual_ejemplo.csv --umbral 0.35
```

### Limpieza de proyecto
- Se agregó `.gitignore`.
- Se fijaron rangos de versiones en `requirements.txt`.
- Se ocultó en la UI el comando completo con rutas sensibles durante registros.
