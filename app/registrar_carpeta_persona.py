import argparse
from pathlib import Path

from db import inicializar_bd, registrar_persona, guardar_embedding
from face_engine import cargar_modelo, obtener_embedding


EXTENSIONES_VALIDAS = [".jpg", ".jpeg", ".png", ".bmp"]


def obtener_imagenes(carpeta):
    carpeta = Path(carpeta)

    if not carpeta.exists():
        raise FileNotFoundError(f"No existe la carpeta: {carpeta}")

    imagenes = []

    for archivo in carpeta.iterdir():
        if archivo.suffix.lower() in EXTENSIONES_VALIDAS:
            imagenes.append(archivo)

    return sorted(imagenes)


def main():
    parser = argparse.ArgumentParser(description="Registrar carpeta de imágenes de un usuario.")

    parser.add_argument("--nombre", required=True, help="Nombre del usuario")
    parser.add_argument("--codigo", required=True, help="Código interno único. Ejemplo: P001")
    parser.add_argument("--carpeta", required=True, help="Carpeta con imágenes autorizadas")
    parser.add_argument("--observacion", required=False, help="Observación opcional")
    parser.add_argument("--categoria", required=False, default="SOSPECHOSOS", help="Grupo operativo")

    args = parser.parse_args()

    inicializar_bd()

    imagenes = obtener_imagenes(args.carpeta)

    if len(imagenes) == 0:
        print("No se encontraron imágenes válidas en la carpeta.")
        return

    modelo = cargar_modelo()

    persona_id = registrar_persona(
        nombre=args.nombre,
        codigo=args.codigo,
        observacion=args.observacion,
        categoria=args.categoria,
        carpeta_path=args.carpeta
    )

    registrados = 0
    errores = 0

    print("Usuario:", args.nombre)
    print("Código:", args.codigo)
    print("Grupo:", args.categoria)
    print("Imágenes encontradas:", len(imagenes))
    print("-" * 80)

    for imagen in imagenes:
        try:
            embedding = obtener_embedding(modelo, str(imagen))

            guardar_embedding(
                persona_id=persona_id,
                imagen_path=str(imagen),
                embedding=embedding
            )

            registrados += 1

            print("Registrada:", imagen)
            print("Dimensión embedding:", embedding.shape)

        except Exception as e:
            errores += 1
            print("Error con imagen:", imagen)
            print("Detalle:", e)

        print("-" * 80)

    print("Registro múltiple finalizado.")
    print("ID usuario:", persona_id)
    print("Imágenes registradas:", registrados)
    print("Errores:", errores)


if __name__ == "__main__":
    main()
