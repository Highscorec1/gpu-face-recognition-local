import sqlite3
from pathlib import Path


DB_PATH = Path("data/database/rostros.db")


def main():
    if not DB_PATH.exists():
        print("No existe la base de datos:", DB_PATH)
        return

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
    SELECT 
        id,
        fecha_verificacion,
        persona_detectada,
        similitud,
        resultado,
        imagen_path
    FROM verificaciones
    ORDER BY id DESC
    LIMIT 50
    """)

    eventos = cursor.fetchall()
    conn.close()

    if not eventos:
        print("No existen eventos registrados.")
        return

    print("=" * 120)
    print("ULTIMOS EVENTOS REGISTRADOS")
    print("=" * 120)

    for evento in eventos:
        id_evento, fecha, persona, similitud, resultado, imagen = evento

        persona = persona if persona else "NO_IDENTIFICADA"
        similitud_txt = f"{similitud:.4f}" if similitud is not None else "N/A"

        print(f"ID: {id_evento}")
        print(f"Fecha: {fecha}")
        print(f"Persona: {persona}")
        print(f"Similitud: {similitud_txt}")
        print(f"Resultado: {resultado}")
        print(f"Imagen/Event Path: {imagen}")
        print("-" * 120)


if __name__ == "__main__":
    main()