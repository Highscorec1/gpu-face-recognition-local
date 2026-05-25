import argparse
import json
import numpy as np

from db import inicializar_bd, obtener_embeddings, guardar_verificacion
from face_engine import cargar_modelo, obtener_embedding, similitud_coseno


UMBRAL = 0.35


def main():
    parser = argparse.ArgumentParser(description="Verificar rostro contra base SQLite.")

    parser.add_argument("--imagen", required=True, help="Ruta de imagen a verificar")
    parser.add_argument("--umbral", required=False, type=float, default=UMBRAL, help="Umbral de similitud")

    args = parser.parse_args()

    inicializar_bd()

    registros = obtener_embeddings()

    if len(registros) == 0:
        print("No existen personas registradas en la base de datos.")
        return

    modelo = cargar_modelo()
    embedding_consulta = obtener_embedding(modelo, args.imagen)

    mejor_resultado = None
    mejor_score = -1

    for persona_id, nombre, codigo, imagen_path, embedding_json in registros:
        embedding_guardado = np.array(json.loads(embedding_json), dtype=np.float32)

        score = similitud_coseno(embedding_consulta, embedding_guardado)

        if score > mejor_score:
            mejor_score = score
            mejor_resultado = {
                "persona_id": persona_id,
                "nombre": nombre,
                "codigo": codigo,
                "imagen_path": imagen_path,
                "score": score
            }

    if mejor_score >= args.umbral:
        resultado = "POSIBLE_MISMA_PERSONA"
        persona_detectada = mejor_resultado["nombre"]

        print("Coincidencia encontrada")
        print("Nombre:", mejor_resultado["nombre"])
        print("Código:", mejor_resultado["codigo"])
        print("Similitud:", mejor_score)
        print("Resultado:", resultado)

    else:
        resultado = "NO_COINCIDE"
        persona_detectada = None

        print("No se encontró coincidencia suficiente")
        print("Mejor similitud:", mejor_score)
        print("Resultado:", resultado)

    guardar_verificacion(
        imagen_path=args.imagen,
        persona_detectada=persona_detectada,
        similitud=mejor_score,
        resultado=resultado
    )


if __name__ == "__main__":
    main()