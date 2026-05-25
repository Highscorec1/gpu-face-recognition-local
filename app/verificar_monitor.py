import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import cv2
import mss
import numpy as np

from db import inicializar_bd, obtener_embeddings, guardar_verificacion
from face_engine import cargar_modelo, similitud_coseno


UMBRAL = 0.35
PROCESAR_CADA_N_FRAMES = 10
COOLDOWN_EVENTO_SEGUNDOS = 30


def cargar_base_embeddings(objetivo_codigo=None, objetivo_nombre=None):
    registros = obtener_embeddings()
    base = []

    for persona_id, nombre, codigo, imagen_path, embedding_json in registros:
        if objetivo_codigo and codigo != objetivo_codigo:
            continue

        if objetivo_nombre and nombre.lower() != objetivo_nombre.lower():
            continue

        embedding = np.array(json.loads(embedding_json), dtype=np.float32)

        base.append({
            "persona_id": persona_id,
            "nombre": nombre,
            "codigo": codigo,
            "imagen_path": imagen_path,
            "embedding": embedding
        })

    return base


def buscar_coincidencia(embedding_consulta, base_embeddings):
    mejor = None
    mejor_score = -1

    for registro in base_embeddings:
        score = similitud_coseno(embedding_consulta, registro["embedding"])

        if score > mejor_score:
            mejor_score = score
            mejor = registro

    return mejor, mejor_score


def dibujar_resultado(frame, bbox, texto, color):
    x1, y1, x2, y2 = bbox.astype(int)

    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

    y_texto = y1 - 10 if y1 - 10 > 20 else y1 + 25

    cv2.putText(
        frame,
        texto,
        (x1, y_texto),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        color,
        2
    )


def guardar_captura_evento(frame, nombre_resultado):
    carpeta = Path("resultados/eventos")
    carpeta.mkdir(parents=True, exist_ok=True)

    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
    nombre_limpio = nombre_resultado.replace(" ", "_").replace("/", "_")

    ruta = carpeta / f"evento_monitor_{fecha}_{nombre_limpio}.jpg"

    cv2.imwrite(str(ruta), frame)

    return str(ruta)


def puede_guardar_evento(clave_persona, historial_eventos):
    ahora = time.time()

    if clave_persona not in historial_eventos:
        return True, 0

    segundos_transcurridos = ahora - historial_eventos[clave_persona]
    segundos_restantes = COOLDOWN_EVENTO_SEGUNDOS - segundos_transcurridos

    if segundos_transcurridos >= COOLDOWN_EVENTO_SEGUNDOS:
        return True, 0

    return False, int(segundos_restantes)


def capturar_monitor(sct, monitor):
    captura = np.array(sct.grab(monitor))

    # MSS entrega BGRA. OpenCV trabaja bien con BGR.
    frame = cv2.cvtColor(captura, cv2.COLOR_BGRA2BGR)

    return frame


def main():
    parser = argparse.ArgumentParser(
        description="Verificación facial capturando pantalla/monitor del NVR."
    )

    parser.add_argument("--monitor", type=int, default=1, help="Número de monitor detectado por MSS")
    parser.add_argument("--objetivo_codigo", required=False, help="Código de la persona objetivo. Ejemplo: P001")
    parser.add_argument("--objetivo_nombre", required=False, help="Nombre exacto de la persona objetivo")
    parser.add_argument("--umbral", type=float, default=UMBRAL, help="Umbral de similitud")
    parser.add_argument("--guardar_eventos", action="store_true", help="Guardar captura solo cuando aparezca el objetivo")
    parser.add_argument("--mostrar", action="store_true", help="Mostrar ventana de análisis")

    args = parser.parse_args()

    if not args.objetivo_codigo and not args.objetivo_nombre:
        raise ValueError("Debes indicar --objetivo_codigo o --objetivo_nombre.")

    inicializar_bd()

    base_embeddings = cargar_base_embeddings(
        objetivo_codigo=args.objetivo_codigo,
        objetivo_nombre=args.objetivo_nombre
    )

    if len(base_embeddings) == 0:
        print("No se encontró la persona objetivo en la base SQLite.")
        print("Verifica que esté registrada con el código o nombre indicado.")
        return

    modelo = cargar_modelo()

    historial_eventos = {}
    frame_count = 0
    ultimo_resultado = "Analizando pantalla..."

    with mss.mss() as sct:
        monitores = sct.monitors

        if args.monitor >= len(monitores):
            print("Monitor no válido.")
            print("Monitores disponibles:")

            for i, monitor in enumerate(monitores):
                print(f"Monitor {i}: {monitor}")

            return

        monitor = monitores[args.monitor]

        print("Sistema iniciado.")
        print("Modo: captura de monitor/NVR")
        print("Monitor seleccionado:", args.monitor)
        print("Área:", monitor)
        print("Umbral:", args.umbral)
        print("Cooldown:", COOLDOWN_EVENTO_SEGUNDOS, "segundos")
        print("Embeddings objetivo cargados:", len(base_embeddings))
        print("Presiona Q, q o ESC para salir si usas --mostrar.")
        print("Para detener desde terminal: Ctrl + C")

        while True:
            frame = capturar_monitor(sct, monitor)
            frame_count += 1

            if frame_count % PROCESAR_CADA_N_FRAMES == 0:
                faces = modelo.get(frame)

                if len(faces) == 0:
                    ultimo_resultado = "Sin rostro detectado"

                for face in faces:
                    embedding = face.embedding
                    mejor, score = buscar_coincidencia(embedding, base_embeddings)

                    if mejor is not None and score >= args.umbral:
                        nombre = mejor["nombre"]
                        codigo = mejor["codigo"] if mejor["codigo"] else "SIN_CODIGO"

                        clave_persona = codigo if codigo else nombre

                        puede_guardar, segundos_restantes = puede_guardar_evento(
                            clave_persona,
                            historial_eventos
                        )

                        if puede_guardar:
                            texto = f"OBJETIVO: {nombre} | {score:.3f}"
                            color = (0, 255, 0)
                            resultado = "OBJETIVO_DETECTADO_MONITOR"

                            ruta_evento = "CAPTURA_MONITOR"

                            if args.guardar_eventos:
                                ruta_evento = guardar_captura_evento(frame, nombre)

                            guardar_verificacion(
                                imagen_path=ruta_evento,
                                persona_detectada=nombre,
                                similitud=float(score),
                                resultado=resultado
                            )

                            historial_eventos[clave_persona] = time.time()

                            print("Evento guardado:")
                            print("Persona:", nombre)
                            print("Código:", codigo)
                            print("Similitud:", round(float(score), 4))
                            print("Ruta evento:", ruta_evento)

                        else:
                            texto = f"OBJETIVO EN COOLDOWN: {nombre} | faltan {segundos_restantes}s"
                            color = (0, 255, 255)

                        ultimo_resultado = texto
                        dibujar_resultado(frame, face.bbox, texto, color)

                    else:
                        texto = f"No objetivo | {score:.3f}"
                        color = (0, 0, 255)
                        ultimo_resultado = texto

                        # Se muestra, pero NO se guarda evento.
                        dibujar_resultado(frame, face.bbox, texto, color)

            if args.mostrar:
                frame_visual = cv2.resize(frame, (1280, 720))

                cv2.putText(
                    frame_visual,
                    f"Estado: {ultimo_resultado}",
                    (20, 35),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (255, 255, 255),
                    2
                )

                cv2.putText(
                    frame_visual,
                    "Captura monitor/NVR - Q/q/ESC para salir",
                    (20, 70),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    (255, 255, 255),
                    2
                )

                cv2.imshow("Analisis de monitor NVR", frame_visual)

                tecla = cv2.waitKey(1) & 0xFF

                if tecla in [ord("q"), ord("Q"), 27]:
                    print("Salida manual solicitada por el usuario.")
                    break

                if cv2.getWindowProperty("Analisis de monitor NVR", cv2.WND_PROP_VISIBLE) < 1:
                    print("Ventana cerrada por el usuario.")
                    break

    cv2.destroyAllWindows()
    print("Sistema finalizado.")


if __name__ == "__main__":
    main()