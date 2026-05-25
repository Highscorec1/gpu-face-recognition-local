import sqlite3
from pathlib import Path
DB_PATH = Path("data/database/rostros.db")
def main():
    if not DB_PATH.exists(): print("No existe la base de datos:", DB_PATH); return
    conn = sqlite3.connect(DB_PATH); cursor = conn.cursor(); cursor.execute("""
    SELECT personas.id, personas.nombre, personas.codigo, personas.observacion, personas.fecha_registro, COUNT(embeddings.id) AS total_embeddings
    FROM personas LEFT JOIN embeddings ON embeddings.persona_id = personas.id GROUP BY personas.id ORDER BY personas.id ASC
    """); personas = cursor.fetchall(); conn.close()
    if not personas: print("No hay personas registradas."); return
    print("="*100); print("PERSONAS REGISTRADAS"); print("="*100)
    for persona_id,nombre,codigo,observacion,fecha,total_embeddings in personas:
        print(f"ID: {persona_id}"); print(f"Nombre: {nombre}"); print(f"Código: {codigo}"); print(f"Embeddings registrados: {total_embeddings}"); print(f"Fecha registro: {fecha}"); print(f"Observación: {observacion}"); print("-"*100)
if __name__ == "__main__": main()
