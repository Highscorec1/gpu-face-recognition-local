import json
import re
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = PROJECT_ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from db import inicializar_bd, obtener_embeddings_con_categoria, guardar_verificacion
from face_engine import cargar_modelo, similitud_coseno

COOLDOWN_EVENTO_SEGUNDOS = 30
VENTANA_VALIDACION = 5
LECTURAS_POSITIVAS_REQUERIDAS = 3


def np_to_qimage(frame_bgr):
    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = frame_rgb.shape
    bytes_per_line = ch * w
    image = QImage(frame_rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
    return image.copy()


class RecordingAnalysisWorker(QObject):
    frame_ready = Signal(QImage)
    log = Signal(str)
    event_detected = Signal(dict)
    progress = Signal(int, int)
    finished = Signal()

    def __init__(self, project_root, video_path, categoria, codigo_objetivo, nombre_objetivo,
                 umbral=0.35, procesar_cada=10, guardar_eventos=True):
        super().__init__()
        self.project_root = Path(project_root)
        self.video_path = Path(video_path)
        self.categoria = categoria or "TODOS"
        self.codigo_objetivo = codigo_objetivo or None
        self.nombre_objetivo = nombre_objetivo or None
        self.umbral = float(umbral)
        self.procesar_cada = max(int(procesar_cada), 1)
        self.guardar_eventos = bool(guardar_eventos)
        self._running = True
        self.historial_eventos = {}
        self.historial_validacion = {}

    def stop(self):
        self._running = False

    def run(self):
        try:
            inicializar_bd()
            if not self.video_path.exists():
                self.log.emit("No existe la grabación seleccionada.")
                self.finished.emit()
                return

            self.log.emit("Cargando modelo facial para analizar grabación...")
            modelo = cargar_modelo()
            base_embeddings = self.cargar_base_embeddings()
            if not base_embeddings:
                self.log.emit("No hay embeddings para el grupo/persona seleccionado.")
                self.finished.emit()
                return

            cap = cv2.VideoCapture(str(self.video_path))
            if not cap.isOpened():
                self.log.emit("No se pudo abrir el video seleccionado.")
                self.finished.emit()
                return

            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            self.log.emit(f"Analizando: {self.video_path.name}")
            self.log.emit(f"Filtro: grupo={self.categoria} | código={self.codigo_objetivo or 'TODOS'} | nombre={self.nombre_objetivo or 'TODOS'}")
            self.log.emit(f"Embeddings cargados: {len(base_embeddings)} | FPS video: {fps:.2f} | Frames: {total_frames}")

            frame_count = 0
            eventos = 0
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    break
                frame_count += 1

                if frame_count % max(self.procesar_cada * 3, 15) == 0:
                    preview = self.preparar_preview(frame)
                    self.frame_ready.emit(np_to_qimage(preview))
                    self.progress.emit(frame_count, total_frames)

                if frame_count % self.procesar_cada != 0:
                    continue

                frame_modelo, escala = self.preparar_frame_modelo(frame)
                faces = modelo.get(frame_modelo)
                if not faces:
                    continue

                for face in faces:
                    mejor, score = self.buscar_coincidencia(face.embedding, base_embeddings)
                    if mejor is None:
                        continue

                    nombre = mejor["nombre"]
                    codigo = mejor["codigo"] or "SIN_CODIGO"
                    categoria = mejor["categoria"] or "SIN_CATEGORIA"
                    positivo = score >= self.umbral
                    clave = f"{self.video_path.name}_{codigo}"
                    confirmado, positivos, total = self.actualizar_validacion(clave, positivo)

                    if positivo and not confirmado:
                        self.log.emit(f"Prealerta grabación {positivos}/{VENTANA_VALIDACION}: {nombre} | {score:.4f}")

                    if confirmado:
                        puede, restantes = self.puede_guardar_evento(clave)
                        if not puede:
                            continue

                        ruta_evento = "GRABACION_ANALIZADA"
                        if self.guardar_eventos:
                            ruta_evento = self.guardar_captura_evento(frame, nombre)

                        resultado_evento = f"GRABACION_CONFIRMADO_{categoria}"
                        event_id = guardar_verificacion(
                            imagen_path=ruta_evento,
                            persona_detectada=nombre,
                            similitud=float(score),
                            resultado=resultado_evento,
                        )
                        eventos += 1
                        self.historial_eventos[clave] = time.time()
                        self.historial_validacion[clave].clear()

                        self.event_detected.emit({
                            "id": event_id,
                            "nombre": nombre,
                            "codigo": codigo,
                            "categoria": categoria,
                            "zona": "GRABACION",
                            "score": float(score),
                            "resultado": resultado_evento,
                            "imagen": ruta_evento,
                            "video": str(self.video_path),
                        })
                        self.log.emit(f"Evento generado desde grabación | Persona: {nombre} | Grupo: {categoria} | Score: {score:.4f}")

            cap.release()
            self.progress.emit(frame_count, total_frames)
            self.log.emit(f"Análisis finalizado. Eventos generados: {eventos}")
        except Exception as exc:
            self.log.emit(f"ERROR analizando grabación: {exc}")
        self.finished.emit()

    def cargar_base_embeddings(self):
        categoria = self.categoria
        if categoria == "SOSPECHOSOS":
            categoria = "SOSPECHOSOS"
        elif categoria == "SOSPECHOSO":
            categoria = "SOSPECHOSOS"
        registros = obtener_embeddings_con_categoria(
            categoria=categoria,
            codigo=self.codigo_objetivo,
            nombre=self.nombre_objetivo,
        )
        base = []
        for persona_id, nombre, codigo, grupo, imagen_path, embedding_json in registros:
            base.append({
                "persona_id": persona_id,
                "nombre": nombre,
                "codigo": codigo,
                "categoria": grupo,
                "imagen_path": imagen_path,
                "embedding": np.array(json.loads(embedding_json), dtype=np.float32),
            })
        return base

    def buscar_coincidencia(self, embedding_consulta, base_embeddings):
        mejor = None
        mejor_score = -1.0
        for registro in base_embeddings:
            score = similitud_coseno(embedding_consulta, registro["embedding"])
            if score > mejor_score:
                mejor_score = float(score)
                mejor = registro
        return mejor, mejor_score

    def actualizar_validacion(self, clave, positivo):
        if clave not in self.historial_validacion:
            self.historial_validacion[clave] = deque(maxlen=VENTANA_VALIDACION)
        self.historial_validacion[clave].append(bool(positivo))
        positivos = sum(1 for x in self.historial_validacion[clave] if x)
        total = len(self.historial_validacion[clave])
        confirmado = total >= VENTANA_VALIDACION and positivos >= LECTURAS_POSITIVAS_REQUERIDAS
        return confirmado, positivos, total

    def puede_guardar_evento(self, clave):
        ahora = time.time()
        if clave not in self.historial_eventos:
            return True, 0
        transcurridos = ahora - self.historial_eventos[clave]
        restantes = COOLDOWN_EVENTO_SEGUNDOS - transcurridos
        if transcurridos >= COOLDOWN_EVENTO_SEGUNDOS:
            return True, 0
        return False, int(restantes)

    def guardar_captura_evento(self, frame, nombre):
        carpeta = self.project_root / "resultados" / "eventos"
        carpeta.mkdir(parents=True, exist_ok=True)
        fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
        nombre_limpio = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(nombre))[:80]
        video_limpio = re.sub(r"[^A-Za-z0-9_.-]+", "_", self.video_path.stem)[:80]
        ruta = carpeta / f"evento_grabacion_{fecha}_{video_limpio}_{nombre_limpio}.jpg"
        cv2.imwrite(str(ruta), frame)
        return str(ruta)

    def preparar_frame_modelo(self, frame):
        alto, ancho = frame.shape[:2]
        max_ancho = 960
        if ancho <= max_ancho:
            return frame, 1.0
        escala = max_ancho / float(ancho)
        nuevo_alto = max(1, int(alto * escala))
        reducido = cv2.resize(frame, (max_ancho, nuevo_alto))
        return reducido, escala

    def preparar_preview(self, frame, ancho=640):
        h, w = frame.shape[:2]
        if w <= ancho:
            return frame
        escala = ancho / float(w)
        return cv2.resize(frame, (ancho, max(1, int(h * escala))))
