import csv
import sqlite3
import sys
from pathlib import Path
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.settings import DB_PATH, REPORTS_DIR, ensure_project_dirs


def main():
    ensure_project_dirs()
    if not DB_PATH.exists():
        print("No existe la base de datos:", DB_PATH)
        return

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
    salida = REPORTS_DIR / f"eventos_reconocimiento_facial_{fecha}.csv"

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    SELECT id, fecha_verificacion, persona_detectada, similitud, resultado, imagen_path
    FROM verificaciones
    ORDER BY id ASC
    """)
    eventos = cursor.fetchall()
    conn.close()

    if not eventos:
        print("No existen eventos para exportar.")
        return

    with open(salida, "w", newline="", encoding="utf-8-sig") as archivo:
        writer = csv.writer(archivo)
        writer.writerow(["id", "fecha_verificacion", "persona_detectada", "similitud", "resultado", "imagen_path"])
        writer.writerows(eventos)

    try:
        from app.db import registrar_auditoria
        registrar_auditoria("EXPORTACION_CSV", "verificaciones", None, str(salida))
    except Exception:
        pass

    print("Eventos exportados correctamente.")
    print("Archivo:", salida)


if __name__ == "__main__":
    main()
