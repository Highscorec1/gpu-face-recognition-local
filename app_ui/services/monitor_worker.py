import json
import re
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import mss
import numpy as np
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QImage

# Permite que la UI importe módulos que están dentro de /app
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


class IntegratedMonitorWorker(QObject):
    frame_ready = Signal(QImage)
    status_ready = Signal(dict)
    log = Signal(str)
    event_detected = Signal(dict)
    finished = Signal()

    def __init__(
        self,
        project_root,
        monitor_id,
        segmentos,
        categoria,
        codigo_objetivo,
        nombre_objetivo,
        umbral,
        procesar_cada,
        guardar_eventos,
        preview_width,
        preview_height,
    ):
        super().__init__()
        self.project_root = Path(project_root)
        self.monitor_id = monitor_id
        self.segmentos = segmentos
        self.categoria = categoria
        self.codigo_objetivo = codigo_objetivo
        self.nombre_objetivo = nombre_objetivo
        self.umbral = umbral
        self.procesar_cada = procesar_cada
        self.guardar_eventos = guardar_eventos
        self.preview_width = preview_width
        self.preview_height = preview_height

        self._running = True
        self.low_power = False
        self.normal_preview_width = int(preview_width)
        self.normal_preview_height = int(preview_height)
        self.low_preview_width = 320
        self.low_preview_height = 180
        self.historial_eventos = {}
        self.historial_validacion = {}
        # Cache visual para que el cuadro no titile entre ciclos de inferencia.
        self.visual_detections = {}
        self.total_coincidencias = 0

    def stop(self):
        self._running = False

    @Slot(bool)
    def set_low_power(self, enabled):
        self.low_power = bool(enabled)
        if self.low_power:
            self.log.emit("Modo minimizado: vista reducida y menos FPS para ahorrar recursos.")
        else:
            self.log.emit("Modo normal: vista y frecuencia restauradas.")

    def processing_interval(self):
        if self.low_power:
            return max(int(self.procesar_cada) * 4, 40)
        return max(int(self.procesar_cada), 1)

    def preview_size(self):
        if self.low_power:
            return self.low_preview_width, self.low_preview_height
        return self.normal_preview_width, self.normal_preview_height

    def loop_sleep(self):
        return 0.12 if self.low_power else 0.01

    def run(self):
        try:
            inicializar_bd()

            self.log.emit("Cargando modelo facial...")
            modelo = cargar_modelo()

            base_embeddings = self.cargar_base_embeddings()

            if len(base_embeddings) == 0:
                self.log.emit("No hay embeddings para el filtro seleccionado.")
                self.finished.emit()
                return

            self.log.emit(f"Embeddings cargados: {len(base_embeddings)}")
            self.log.emit(f"Filtro categoría: {self.categoria}")
            self.log.emit(f"Monitor seleccionado: {self.monitor_id}")
            self.log.emit(f"Segmentos: {self.segmentos}")

            with mss.mss() as sct:
                monitores = sct.monitors

                if self.monitor_id >= len(monitores):
                    self.log.emit("Monitor inválido.")
                    self.finished.emit()
                    return

                monitor = monitores[self.monitor_id]
                zonas = self.crear_zonas(monitor)

                if not zonas:
                    self.log.emit("No se generaron zonas de análisis.")
                    self.finished.emit()
                    return

                estados = ["Analizando..." for _ in zonas]
                frame_count = 0

                while self._running:
                    frame_count += 1
                    frames_visuales = []

                    for idx, zona in enumerate(zonas):
                        frame = self.capturar_region(sct, zona["region"])

                        if frame_count % self.processing_interval() == 0:
                            frame_modelo, escala_modelo = self.preparar_frame_modelo(frame)
                            faces = modelo.get(frame_modelo)

                            if len(faces) == 0:
                                estados[idx] = "Sin rostro"

                            for face in faces:
                                mejor, score = self.buscar_coincidencia(face.embedding, base_embeddings)

                                codigo = "SIN_CODIGO"
                                nombre = "SIN_OBJETIVO"
                                categoria = "SIN_CATEGORIA"

                                if mejor is not None:
                                    nombre = mejor["nombre"]
                                    codigo = mejor["codigo"] or "SIN_CODIGO"
                                    categoria = mejor["categoria"] or "SIN_CATEGORIA"

                                positivo = mejor is not None and score >= self.umbral

                                # Vista profesional: no marcamos rostros no objetivo.
                                if not positivo:
                                    continue

                                clave_evento = f"{zona['nombre']}_{codigo}"
                                confirmado, positivos, total = self.actualizar_validacion(clave_evento, positivo)

                                bbox = self.escalar_bbox(face.bbox, escala_modelo)
                                color = self.color_por_categoria(categoria)
                                texto = f"{nombre} {score:.3f}"
                                self.actualizar_cache_visual(
                                    zona["nombre"], clave_evento, bbox, texto, color,
                                    nombre, categoria, score, positivos, VENTANA_VALIDACION, confirmado
                                )

                                self.status_ready.emit({
                                    "total": self.total_coincidencias,
                                    "positives": positivos,
                                    "window": VENTANA_VALIDACION,
                                    "nombre": nombre,
                                    "categoria": categoria,
                                    "score": float(score),
                                })

                                if confirmado:
                                    puede, restantes = self.puede_guardar_evento(clave_evento)

                                    if puede:
                                        ruta_evento = "PANEL_INTEGRADO"

                                        if self.guardar_eventos:
                                            ruta_evento = self.guardar_captura_evento(frame, nombre, zona["nombre"])

                                        resultado_evento = f"OBJETIVO_CONFIRMADO_{zona['nombre']}_{categoria}"
                                        event_id = guardar_verificacion(
                                            imagen_path=ruta_evento,
                                            persona_detectada=nombre,
                                            similitud=float(score),
                                            resultado=resultado_evento,
                                        )

                                        self.historial_eventos[clave_evento] = time.time()
                                        self.historial_validacion[clave_evento].clear()
                                        self.total_coincidencias += 1

                                        self.status_ready.emit({
                                            "total": self.total_coincidencias,
                                            "positives": VENTANA_VALIDACION,
                                            "window": VENTANA_VALIDACION,
                                            "nombre": nombre,
                                            "categoria": categoria,
                                            "score": float(score),
                                        })

                                        self.event_detected.emit({
                                            "id": event_id,
                                            "nombre": nombre,
                                            "codigo": codigo,
                                            "categoria": categoria,
                                            "zona": zona["nombre"],
                                            "score": float(score),
                                            "resultado": resultado_evento,
                                            "imagen": ruta_evento,
                                        })

                                        self.log.emit(
                                            f"Evento guardado | Zona: {zona['nombre']} | Persona: {nombre} | "
                                            f"Categoría: {categoria} | Score: {score:.4f}"
                                        )
                                    else:
                                        estados[idx] = f"Cooldown {nombre}: {restantes}s"

                            self.dibujar_cache_visual(frame, zona["nombre"])

                        # Dibuja detecciones recientes también en frames intermedios para evitar titileo.
                        if frame_count % self.processing_interval() != 0:
                            self.dibujar_cache_visual(frame, zona["nombre"])

                        frame_preparado = self.preparar_frame_visual(frame, zona["nombre"], estados[idx])
                        frames_visuales.append(frame_preparado)

                    mosaico = self.crear_mosaico(frames_visuales)
                    mosaico = self.dibujar_cruz_separacion(mosaico)
                    preview_w, preview_h = self.preview_size()
                    mosaico = cv2.resize(mosaico, (preview_w, preview_h))

                    # En modo minimizado bajamos también la frecuencia de repintado de la miniatura.
                    if not self.low_power or frame_count % 8 == 0:
                        self.frame_ready.emit(np_to_qimage(mosaico))

                    time.sleep(self.loop_sleep())

        except Exception as exc:
            self.log.emit(f"ERROR monitoreo integrado: {exc}")

        self.finished.emit()

    def cargar_base_embeddings(self):
        categoria = self.categoria
        if categoria == "SOSPECHOSOS":
            categoria = "SOSPECHOSO"

        registros = obtener_embeddings_con_categoria(
            categoria=categoria,
            codigo=self.codigo_objetivo or None,
            nombre=self.nombre_objetivo or None,
        )

        base = []

        for persona_id, nombre, codigo, categoria, imagen_path, embedding_json in registros:
            base.append({
                "persona_id": persona_id,
                "nombre": nombre,
                "codigo": codigo,
                "categoria": categoria,
                "imagen_path": imagen_path,
                "embedding": np.array(json.loads(embedding_json), dtype=np.float32),
            })

        return base

    def crear_zonas(self, monitor):
        left = monitor["left"]
        top = monitor["top"]
        width = monitor["width"]
        height = monitor["height"]

        zonas = []

        if self.segmentos == "1 zona":
            defs = [(0, 0, width, height, "Vista completa")]
        elif self.segmentos == "2 vertical":
            defs = [
                (0, 0, width // 2, height, "Izquierda"),
                (width // 2, 0, width // 2, height, "Derecha"),
            ]
        elif self.segmentos == "2 horizontal":
            defs = [
                (0, 0, width, height // 2, "Superior"),
                (0, height // 2, width, height // 2, "Inferior"),
            ]
        elif self.segmentos == "4 secciones":
            defs = [
                (0, 0, width // 2, height // 2, "Superior izquierda"),
                (width // 2, 0, width // 2, height // 2, "Superior derecha"),
                (0, height // 2, width // 2, height // 2, "Inferior izquierda"),
                (width // 2, height // 2, width // 2, height // 2, "Inferior derecha"),
            ]
        else:
            defs = [(0, 0, width, height, "Vista completa")]

        for x, y, w, h, name in defs:
            zonas.append({
                "nombre": name,
                "region": {
                    "left": left + x,
                    "top": top + y,
                    "width": w,
                    "height": h,
                },
            })

        return zonas

    def capturar_region(self, sct, region):
        captura = np.array(sct.grab(region))
        return cv2.cvtColor(captura, cv2.COLOR_BGRA2BGR)

    def buscar_coincidencia(self, embedding_consulta, base_embeddings):
        mejor = None
        mejor_score = -1

        for registro in base_embeddings:
            score = similitud_coseno(embedding_consulta, registro["embedding"])

            if score > mejor_score:
                mejor_score = score
                mejor = registro

        return mejor, mejor_score

    def actualizar_validacion(self, clave_evento, positivo):
        if clave_evento not in self.historial_validacion:
            self.historial_validacion[clave_evento] = deque(maxlen=VENTANA_VALIDACION)

        self.historial_validacion[clave_evento].append(1 if positivo else 0)

        total = len(self.historial_validacion[clave_evento])
        positivos = sum(self.historial_validacion[clave_evento])
        confirmado = total >= VENTANA_VALIDACION and positivos >= LECTURAS_POSITIVAS_REQUERIDAS

        return confirmado, positivos, total

    def puede_guardar_evento(self, clave_evento):
        ahora = time.time()

        if clave_evento not in self.historial_eventos:
            return True, 0

        transcurridos = ahora - self.historial_eventos[clave_evento]
        restantes = COOLDOWN_EVENTO_SEGUNDOS - transcurridos

        if transcurridos >= COOLDOWN_EVENTO_SEGUNDOS:
            return True, 0

        return False, int(restantes)

    def color_por_categoria(self, categoria):
        categoria = str(categoria or "").upper()
        # BGR para OpenCV. SOSPECHOSO queda rojo estable; VIP, dorado suave.
        if "VIP" in categoria:
            return (0, 180, 255)
        if "SOSPE" in categoria:
            return (0, 0, 255)
        return (80, 200, 255)

    def actualizar_cache_visual(self, zona, clave, bbox, texto, color, nombre, categoria, score, positivos, ventana, confirmado):
        ahora = time.time()
        self.visual_detections[clave] = {
            "zona": zona,
            "bbox": bbox.astype(int),
            "texto": texto,
            "color": color,
            "expires": ahora + 2.2,
            "confirmed": bool(confirmado),
            "nombre": nombre,
            "categoria": categoria,
            "score": float(score),
            "positivos": int(positivos),
            "ventana": int(ventana),
        }

    def dibujar_cache_visual(self, frame, zona):
        ahora = time.time()
        vencidas = []
        for clave, item in list(self.visual_detections.items()):
            if item.get("expires", 0) < ahora:
                vencidas.append(clave)
                continue
            if item.get("zona") != zona:
                continue
            bbox = item["bbox"]
            color = item["color"]
            grosor = 3 if item.get("confirmed") else 2
            self.dibujar_resultado(frame, bbox, item.get("texto", ""), color, grosor=grosor)
        for clave in vencidas:
            self.visual_detections.pop(clave, None)

    def guardar_captura_evento(self, frame, nombre, zona):
        carpeta = self.project_root / "resultados" / "eventos"
        carpeta.mkdir(parents=True, exist_ok=True)

        fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
        nombre_limpio = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(nombre))[:80]
        zona_limpia = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(zona))[:80]

        ruta = carpeta / f"evento_{fecha}_{zona_limpia}_{nombre_limpio}.jpg"
        cv2.imwrite(str(ruta), frame)
        return str(ruta)

    def preparar_frame_modelo(self, frame):
        if not self.low_power:
            return frame, 1.0

        alto, ancho = frame.shape[:2]
        max_ancho = 480
        if ancho <= max_ancho:
            return frame, 1.0

        escala = max_ancho / float(ancho)
        nuevo_alto = max(1, int(alto * escala))
        reducido = cv2.resize(frame, (max_ancho, nuevo_alto))
        return reducido, escala

    def escalar_bbox(self, bbox, escala):
        if not escala or escala == 1.0:
            return bbox.astype(int)
        return (bbox / escala).astype(int)

    def dibujar_resultado(self, frame, bbox, texto, color, grosor=2):
        x1, y1, x2, y2 = bbox.astype(int)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, grosor)

    def preparar_frame_visual(self, frame, nombre_zona, estado, ancho=640, alto=360):
        # Vista limpia: sin barras negras ni rótulos que tapen la imagen.
        # La separación entre zonas se conserva con la línea roja del mosaico.
        return cv2.resize(frame, (ancho, alto))

    def crear_mosaico(self, frames):
        if len(frames) == 1:
            return frames[0]

        while len(frames) < 4:
            frames.append(np.zeros((360, 640, 3), dtype=np.uint8))

        fila_1 = np.hstack((frames[0], frames[1]))
        fila_2 = np.hstack((frames[2], frames[3]))
        return np.vstack((fila_1, fila_2))

    def dibujar_cruz_separacion(self, mosaico):
        alto, ancho = mosaico.shape[:2]
        color = (0, 0, 255)
        grosor = 5

        if self.segmentos == "4 secciones":
            cv2.line(mosaico, (ancho // 2, 0), (ancho // 2, alto), color, grosor)
            cv2.line(mosaico, (0, alto // 2), (ancho, alto // 2), color, grosor)
        elif self.segmentos == "2 vertical":
            cv2.line(mosaico, (ancho // 2, 0), (ancho // 2, alto), color, grosor)
        elif self.segmentos == "2 horizontal":
            cv2.line(mosaico, (0, alto // 2), (ancho, alto // 2), color, grosor)

        return mosaico
