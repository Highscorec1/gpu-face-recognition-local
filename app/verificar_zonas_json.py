import argparse
import json
import time
from collections import deque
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

VENTANA_VALIDACION = 5
LECTURAS_POSITIVAS_REQUERIDAS = 3


def cargar_configuracion(ruta_config):
    with open(ruta_config, "r", encoding="utf-8") as archivo:
        return json.load(archivo)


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


def construir_region(monitor_base, zona):
    return {
        "left": monitor_base["left"] + int(zona["x"]),
        "top": monitor_base["top"] + int(zona["y"]),
        "width": int(zona["w"]),
        "height": int(zona["h"])
    }


def capturar_region(sct, region):
    captura = np.array(sct.grab(region))
    frame = cv2.cvtColor(captura, cv2.COLOR_BGRA2BGR)
    return frame


def dibujar_resultado(frame, bbox, texto, color):
    x1, y1, x2, y2 = bbox.astype(int)

    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

    y_texto = y1 - 10 if y1 - 10 > 20 else y1 + 25

    cv2.putText(
        frame,
        texto,
        (x1, y_texto),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        color,
        2
    )


def guardar_captura_evento(frame, nombre_resultado, nombre_zona):
    carpeta = Path("resultados/eventos")
    carpeta.mkdir(parents=True, exist_ok=True)

    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
    nombre_limpio = nombre_resultado.replace(" ", "_").replace("/", "_")
    zona_limpia = nombre_zona.replace(" ", "_").replace("/", "_")

    ruta = carpeta / f"evento_{fecha}_{zona_limpia}_{nombre_limpio}.jpg"

    cv2.imwrite(str(ruta), frame)

    return str(ruta)


def puede_guardar_evento(clave_evento, historial_eventos):
    ahora = time.time()

    if clave_evento not in historial_eventos:
        return True, 0

    segundos_transcurridos = ahora - historial_eventos[clave_evento]
    segundos_restantes = COOLDOWN_EVENTO_SEGUNDOS - segundos_transcurridos

    if segundos_transcurridos >= COOLDOWN_EVENTO_SEGUNDOS:
        return True, 0

    return False, int(segundos_restantes)


def preparar_frame_visual(frame, nombre_zona, estado, ancho=640, alto=360):
    frame = cv2.resize(frame, (ancho, alto))

    cv2.rectangle(frame, (0, 0), (ancho, 38), (0, 0, 0), -1)

    cv2.putText(
        frame,
        nombre_zona,
        (10, 26),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (255, 255, 255),
        2
    )

    cv2.putText(
        frame,
        estado,
        (10, alto - 15),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (255, 255, 255),
        2
    )

    return frame


def crear_mosaico(frames):
    while len(frames) < 4:
        frames.append(np.zeros((360, 640, 3), dtype=np.uint8))

    fila_1 = np.hstack((frames[0], frames[1]))
    fila_2 = np.hstack((frames[2], frames[3]))

    return np.vstack((fila_1, fila_2))

def dibujar_cruz_separacion(mosaico, color=(0, 0, 255), grosor=4):
    """
    Dibuja una cruz roja para separar visualmente las 4 zonas del mosaico.
    color en OpenCV es BGR, por eso rojo = (0, 0, 255)
    """
    alto, ancho = mosaico.shape[:2]

    centro_x = ancho // 2
    centro_y = alto // 2

    # Línea vertical
    cv2.line(mosaico, (centro_x, 0), (centro_x, alto), color, grosor)

    # Línea horizontal
    cv2.line(mosaico, (0, centro_y), (ancho, centro_y), color, grosor)

    return mosaico


def actualizar_validacion(historial_validacion, clave_evento, positivo):
    if clave_evento not in historial_validacion:
        historial_validacion[clave_evento] = deque(maxlen=VENTANA_VALIDACION)

    historial_validacion[clave_evento].append(1 if positivo else 0)

    total_lecturas = len(historial_validacion[clave_evento])
    positivos = sum(historial_validacion[clave_evento])

    confirmado = (
        total_lecturas >= VENTANA_VALIDACION
        and positivos >= LECTURAS_POSITIVAS_REQUERIDAS
    )

    return confirmado, positivos, total_lecturas


def main():
    parser = argparse.ArgumentParser(
        description="Analiza zonas del monitor/NVR usando JSON con validación 3 de 5 lecturas."
    )

    parser.add_argument(
        "--config",
        required=True,
        help="Ruta del archivo JSON. Ejemplo: config/config_zonas_monitor_4_secciones.json"
    )

    parser.add_argument("--objetivo_codigo", required=False, help="Código de la persona objetivo. Ejemplo: P001")
    parser.add_argument("--objetivo_nombre", required=False, help="Nombre exacto de la persona objetivo")
    parser.add_argument("--umbral", type=float, default=UMBRAL, help="Umbral de similitud")
    parser.add_argument("--guardar_eventos", action="store_true", help="Guardar captura solo cuando aparezca el objetivo")
    parser.add_argument("--mostrar", action="store_true", help="Mostrar mosaico de análisis")
    parser.add_argument("--procesar_cada", type=int, default=PROCESAR_CADA_N_FRAMES, help="Procesar cada N frames")

    args = parser.parse_args()

    if not args.objetivo_codigo and not args.objetivo_nombre:
        raise ValueError("Debes indicar --objetivo_codigo o --objetivo_nombre.")

    inicializar_bd()

    config = cargar_configuracion(args.config)

    zonas = config.get("zonas", [])
    zonas = [zona for zona in zonas if zona.get("activa", True)]

    if len(zonas) == 0:
        print("No hay zonas activas en el archivo JSON.")
        return

    if len(zonas) > 4:
        print("Advertencia: esta versión muestra máximo 4 zonas en mosaico.")
        zonas = zonas[:4]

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
    historial_validacion = {}

    estados = ["Analizando..." for _ in zonas]
    frame_count = 0

    with mss.mss() as sct:
        monitores = sct.monitors

        print("Sistema iniciado con zonas JSON.")
        print("Archivo config:", args.config)
        print("Zonas activas cargadas:", len(zonas))
        print("Umbral:", args.umbral)
        print("Procesar cada:", args.procesar_cada, "frames")
        print("Validación:", LECTURAS_POSITIVAS_REQUERIDAS, "de", VENTANA_VALIDACION, "lecturas")
        print("Cooldown:", COOLDOWN_EVENTO_SEGUNDOS, "segundos")
        print("Embeddings objetivo cargados:", len(base_embeddings))
        print("Presiona Q, q o ESC para salir si usas --mostrar.")
        print("Para detener desde terminal: Ctrl + C")

        regiones = []

        for zona in zonas:
            monitor_id = int(zona.get("monitor", 1))

            if monitor_id >= len(monitores):
                print(f"Monitor inválido para zona {zona.get('nombre')}: {monitor_id}")
                continue

            monitor_base = monitores[monitor_id]
            region = construir_region(monitor_base, zona)

            regiones.append({
                "zona": zona,
                "region": region
            })

            print("Zona cargada:", zona.get("nombre"))
            print("Región:", region)

        while True:
            frame_count += 1
            frames_visuales = []

            for idx, item in enumerate(regiones):
                zona = item["zona"]
                region = item["region"]
                nombre_zona = zona.get("nombre", f"Zona {idx + 1}")

                frame = capturar_region(sct, region)

                if frame_count % args.procesar_cada == 0:
                    faces = modelo.get(frame)

                    if len(faces) == 0:
                        estados[idx] = "Sin rostro detectado"

                    for face in faces:
                        embedding = face.embedding
                        mejor, score = buscar_coincidencia(embedding, base_embeddings)

                        nombre_objetivo = "SIN_OBJETIVO"
                        codigo = "SIN_CODIGO"

                        if mejor is not None:
                            nombre_objetivo = mejor["nombre"]
                            codigo = mejor["codigo"] if mejor["codigo"] else "SIN_CODIGO"

                        clave_evento = f"{nombre_zona}_{codigo}"

                        positivo = mejor is not None and score >= args.umbral

                        confirmado, positivos, total = actualizar_validacion(
                            historial_validacion,
                            clave_evento,
                            positivo
                        )

                        if positivo:
                            texto = f"Prealerta {positivos}/{VENTANA_VALIDACION}: {nombre_objetivo} | {score:.3f}"
                            color = (0, 255, 255)
                        else:
                            texto = f"No objetivo | {score:.3f}"
                            color = (0, 0, 255)

                        if confirmado:
                            puede_guardar, segundos_restantes = puede_guardar_evento(
                                clave_evento,
                                historial_eventos
                            )

                            if puede_guardar:
                                texto = f"OBJETIVO CONFIRMADO: {nombre_objetivo} | {score:.3f}"
                                color = (0, 255, 0)
                                resultado = f"OBJETIVO_CONFIRMADO_{nombre_zona}"

                                ruta_evento = "CAPTURA_ZONA_JSON"

                                if args.guardar_eventos:
                                    ruta_evento = guardar_captura_evento(
                                        frame,
                                        nombre_objetivo,
                                        nombre_zona
                                    )

                                guardar_verificacion(
                                    imagen_path=ruta_evento,
                                    persona_detectada=nombre_objetivo,
                                    similitud=float(score),
                                    resultado=resultado
                                )

                                historial_eventos[clave_evento] = time.time()

                                print("Evento confirmado y guardado:")
                                print("Zona:", nombre_zona)
                                print("Persona:", nombre_objetivo)
                                print("Código:", codigo)
                                print("Similitud:", round(float(score), 4))
                                print("Validación:", positivos, "de", total)
                                print("Ruta evento:", ruta_evento)

                                # Reinicia validación para evitar guardar de nuevo inmediatamente.
                                historial_validacion[clave_evento].clear()

                            else:
                                texto = f"CONFIRMADO EN COOLDOWN: {nombre_objetivo} | {segundos_restantes}s"
                                color = (0, 255, 255)

                        estados[idx] = texto
                        dibujar_resultado(frame, face.bbox, texto, color)

                frame_visual = preparar_frame_visual(frame, nombre_zona, estados[idx])
                frames_visuales.append(frame_visual)

            if args.mostrar:
                mosaico = crear_mosaico(frames_visuales)

                # Dibujar cruz roja de separación
                mosaico = dibujar_cruz_separacion(mosaico, color=(0, 0, 255), grosor=5)



                cv2.putText(
                    mosaico,
                    "Analisis por zonas JSON - Validacion 3/5 - Q/q/ESC para salir",
                    (20, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8,
                    (255, 255, 255),
                    2
                )

                cv2.imshow("Monitor NVR - Zonas configuradas", mosaico)

                tecla = cv2.waitKey(1) & 0xFF

                if tecla in [ord("q"), ord("Q"), 27]:
                    print("Salida manual solicitada por el usuario.")
                    break

                if cv2.getWindowProperty("Monitor NVR - Zonas configuradas", cv2.WND_PROP_VISIBLE) < 1:
                    print("Ventana cerrada por el usuario.")
                    break

            else:
                time.sleep(0.01)

    cv2.destroyAllWindows()
    print("Sistema finalizado.")


if __name__ == "__main__":
    main()