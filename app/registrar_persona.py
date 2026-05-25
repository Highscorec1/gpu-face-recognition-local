import argparse
from db import inicializar_bd, registrar_persona, guardar_embedding
from face_engine import cargar_modelo, obtener_embedding


def main():
    parser = argparse.ArgumentParser(description="Registrar usuario en SQLite.")

    parser.add_argument("--nombre", required=True, help="Nombre del usuario")
    parser.add_argument("--codigo", required=False, help="Código interno opcional")
    parser.add_argument("--imagen", required=True, help="Ruta de imagen autorizada")
    parser.add_argument("--observacion", required=False, help="Observación opcional")
    parser.add_argument("--categoria", required=False, default="SOSPECHOSOS", help="Grupo operativo")

    args = parser.parse_args()

    inicializar_bd()

    modelo = cargar_modelo()
    embedding = obtener_embedding(modelo, args.imagen)

    persona_id = registrar_persona(
        nombre=args.nombre,
        codigo=args.codigo,
        observacion=args.observacion,
        categoria=args.categoria
    )

    guardar_embedding(
        persona_id=persona_id,
        imagen_path=args.imagen,
        embedding=embedding
    )

    print("Usuario registrado correctamente.")
    print("ID usuario:", persona_id)
    print("Nombre:", args.nombre)
    print("Código:", args.codigo)
    print("Grupo:", args.categoria)
    print("Imagen:", args.imagen)
    print("Dimensión embedding:", embedding.shape)


if __name__ == "__main__":
    main()
