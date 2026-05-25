import sqlite3
import json
from pathlib import Path
from datetime import datetime
import shutil

try:
    from app.settings import DB_PATH, BACKUP_DIR, EVENTS_DIR, REPORTS_DIR, ensure_project_dirs
except Exception:
    DB_PATH = Path("data/database/rostros.db")
    BACKUP_DIR = Path("backups")
    EVENTS_DIR = Path("resultados/eventos")
    REPORTS_DIR = Path("resultados/reportes")
    def ensure_project_dirs():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def conectar():
    ensure_project_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _columna_existe(cursor, tabla, columna):
    cursor.execute(f"PRAGMA table_info({tabla})")
    columnas = [row[1] for row in cursor.fetchall()]
    return columna in columnas


def inicializar_bd():
    conn = conectar()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS grupos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT NOT NULL UNIQUE,
        descripcion TEXT,
        activo INTEGER NOT NULL DEFAULT 1,
        fecha_registro TEXT NOT NULL
    )
    """)

    fecha = datetime.now().isoformat(timespec="seconds")

    grupos_base = [
        ("SOSPECHOSOS", "Personas de interés operativo o investigativo."),
        ("VIP", "Personas relevantes que deben ser notificadas o monitoreadas de forma diferenciada.")
    ]

    for nombre, descripcion in grupos_base:
        cursor.execute("""
        INSERT OR IGNORE INTO grupos (nombre, descripcion, activo, fecha_registro)
        VALUES (?, ?, 1, ?)
        """, (nombre, descripcion, fecha))

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS personas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT NOT NULL,
        codigo TEXT UNIQUE,
        observacion TEXT,
        fecha_registro TEXT NOT NULL
    )
    """)

    if not _columna_existe(cursor, "personas", "categoria"):
        cursor.execute("ALTER TABLE personas ADD COLUMN categoria TEXT DEFAULT 'SOSPECHOSOS'")

    if not _columna_existe(cursor, "personas", "grupo_id"):
        cursor.execute("ALTER TABLE personas ADD COLUMN grupo_id INTEGER")

    if not _columna_existe(cursor, "personas", "activo"):
        cursor.execute("ALTER TABLE personas ADD COLUMN activo INTEGER NOT NULL DEFAULT 1")

    if not _columna_existe(cursor, "personas", "carpeta_path"):
        cursor.execute("ALTER TABLE personas ADD COLUMN carpeta_path TEXT")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS embeddings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        persona_id INTEGER NOT NULL,
        imagen_path TEXT,
        embedding_json TEXT NOT NULL,
        fecha_registro TEXT NOT NULL,
        FOREIGN KEY (persona_id) REFERENCES personas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS verificaciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        imagen_path TEXT NOT NULL,
        persona_detectada TEXT,
        similitud REAL,
        resultado TEXT NOT NULL,
        fecha_verificacion TEXT NOT NULL
    )
    """)

    # Estados de revisión humana para eventos biométricos.
    if not _columna_existe(cursor, "verificaciones", "estado_revision"):
        cursor.execute("ALTER TABLE verificaciones ADD COLUMN estado_revision TEXT NOT NULL DEFAULT 'PENDIENTE'")
    if not _columna_existe(cursor, "verificaciones", "revisado_por"):
        cursor.execute("ALTER TABLE verificaciones ADD COLUMN revisado_por TEXT")
    if not _columna_existe(cursor, "verificaciones", "fecha_revision"):
        cursor.execute("ALTER TABLE verificaciones ADD COLUMN fecha_revision TEXT")
    if not _columna_existe(cursor, "verificaciones", "nota_revision"):
        cursor.execute("ALTER TABLE verificaciones ADD COLUMN nota_revision TEXT")



    cursor.execute("""
    CREATE TABLE IF NOT EXISTS usuarios_sistema (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        usuario TEXT NOT NULL UNIQUE,
        rol TEXT NOT NULL DEFAULT 'OPERADOR',
        activo INTEGER NOT NULL DEFAULT 1,
        fecha_registro TEXT NOT NULL
    )
    """)

    if not _columna_existe(cursor, "usuarios_sistema", "pin_hash"):
        cursor.execute("ALTER TABLE usuarios_sistema ADD COLUMN pin_hash TEXT")
    if not _columna_existe(cursor, "usuarios_sistema", "fecha_actualizacion"):
        cursor.execute("ALTER TABLE usuarios_sistema ADD COLUMN fecha_actualizacion TEXT")


    cursor.execute("""
    CREATE TABLE IF NOT EXISTS auditoria_acciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha TEXT NOT NULL,
        usuario_sistema TEXT NOT NULL DEFAULT 'LOCAL',
        accion TEXT NOT NULL,
        entidad TEXT,
        entidad_id INTEGER,
        detalle TEXT
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS configuracion_sistema (
        clave TEXT PRIMARY KEY,
        valor TEXT NOT NULL,
        fecha_actualizacion TEXT NOT NULL
    )
    """)

    if not _columna_existe(cursor, "personas", "fecha_actualizacion"):
        cursor.execute("ALTER TABLE personas ADD COLUMN fecha_actualizacion TEXT")

    if not _columna_existe(cursor, "personas", "eliminado_en"):
        cursor.execute("ALTER TABLE personas ADD COLUMN eliminado_en TEXT")

    # Usuario local inicial. PIN por defecto: admin123. Cambiarlo en Ajustes antes de uso real.
    import hashlib
    default_pin_hash = hashlib.sha256("admin123".encode("utf-8")).hexdigest()
    cursor.execute("""
    INSERT OR IGNORE INTO usuarios_sistema (usuario, rol, activo, fecha_registro, pin_hash)
    VALUES ('LOCAL_ADMIN', 'ADMIN', 1, ?, ?)
    """, (fecha, default_pin_hash))
    cursor.execute("""
    UPDATE usuarios_sistema
    SET pin_hash = COALESCE(pin_hash, ?)
    WHERE usuario = 'LOCAL_ADMIN'
    """, (default_pin_hash,))


    defaults_config = {
        'retention_days': '90',
        'recording_retention_days': '180',
        'umbral_sospechosos': '0.35',
        'umbral_vip': '0.35',
        'frames_positivos': '3',
        'lecturas_requeridas': '5',
        'cooldown_alerta': '30',
        'modo_ahorro_minimizar': '1',
    }
    for clave, valor in defaults_config.items():
        cursor.execute("""
        INSERT OR IGNORE INTO configuracion_sistema (clave, valor, fecha_actualizacion)
        VALUES (?, ?, ?)
        """, (clave, valor, fecha))

    # Migración: si personas no tienen grupo_id, asignar según categoria.
    cursor.execute("SELECT id, categoria FROM personas WHERE grupo_id IS NULL")
    pendientes = cursor.fetchall()

    for persona_id, categoria in pendientes:
        grupo_nombre = (categoria or "SOSPECHOSOS").upper()

        if grupo_nombre == "SOSPECHOSO":
            grupo_nombre = "SOSPECHOSOS"

        cursor.execute("SELECT id FROM grupos WHERE UPPER(nombre) = ?", (grupo_nombre,))
        row = cursor.fetchone()

        if not row:
            cursor.execute("""
            INSERT INTO grupos (nombre, descripcion, activo, fecha_registro)
            VALUES (?, ?, 1, ?)
            """, (grupo_nombre, "Grupo migrado automáticamente.", fecha))
            grupo_id = cursor.lastrowid
        else:
            grupo_id = row[0]

        cursor.execute("""
        UPDATE personas
        SET grupo_id = ?, categoria = ?
        WHERE id = ?
        """, (grupo_id, grupo_nombre, persona_id))

    conn.commit()
    conn.close()


def obtener_grupo_id_por_nombre(nombre):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    nombre = (nombre or "SOSPECHOSOS").upper()

    if nombre == "SOSPECHOSO":
        nombre = "SOSPECHOSOS"

    cursor.execute("SELECT id FROM grupos WHERE UPPER(nombre) = ?", (nombre,))
    row = cursor.fetchone()

    if row:
        grupo_id = row[0]
    else:
        fecha = datetime.now().isoformat(timespec="seconds")
        cursor.execute("""
        INSERT INTO grupos (nombre, descripcion, activo, fecha_registro)
        VALUES (?, ?, 1, ?)
        """, (nombre, "Grupo creado automáticamente.", fecha))
        conn.commit()
        grupo_id = cursor.lastrowid

    conn.close()
    return grupo_id


def crear_grupo(nombre, descripcion=None):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    fecha = datetime.now().isoformat(timespec="seconds")
    nombre = nombre.strip().upper()

    cursor.execute("""
    INSERT OR IGNORE INTO grupos (nombre, descripcion, activo, fecha_registro)
    VALUES (?, ?, 1, ?)
    """, (nombre, descripcion, fecha))

    conn.commit()
    conn.close()


def obtener_grupos(activos_solo=False):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    if activos_solo:
        cursor.execute("""
        SELECT id, nombre, descripcion, activo, fecha_registro
        FROM grupos
        WHERE activo = 1
        ORDER BY nombre ASC
        """)
    else:
        cursor.execute("""
        SELECT id, nombre, descripcion, activo, fecha_registro
        FROM grupos
        ORDER BY nombre ASC
        """)

    datos = cursor.fetchall()
    conn.close()
    return datos


def eliminar_grupo(grupo_id):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM personas WHERE grupo_id = ?", (grupo_id,))
    total = cursor.fetchone()[0]

    if total > 0:
        conn.close()
        raise ValueError("No se puede eliminar el grupo porque tiene usuarios asignados.")

    cursor.execute("DELETE FROM grupos WHERE id = ?", (grupo_id,))
    conn.commit()
    conn.close()


def registrar_persona(nombre, codigo=None, observacion=None, categoria="SOSPECHOSOS", carpeta_path=None):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    fecha = datetime.now().isoformat(timespec="seconds")
    categoria = (categoria or "SOSPECHOSOS").upper()

    if categoria == "SOSPECHOSO":
        categoria = "SOSPECHOSOS"

    grupo_id = obtener_grupo_id_por_nombre(categoria)

    cursor.execute("""
    INSERT OR IGNORE INTO personas (
        nombre, codigo, observacion, fecha_registro, categoria, grupo_id, activo, carpeta_path
    )
    VALUES (?, ?, ?, ?, ?, ?, 1, ?)
    """, (nombre, codigo, observacion, fecha, categoria, grupo_id, carpeta_path))

    if codigo:
        cursor.execute("""
        UPDATE personas
        SET nombre = ?,
            observacion = COALESCE(?, observacion),
            categoria = ?,
            grupo_id = ?,
            activo = 1,
            carpeta_path = COALESCE(?, carpeta_path)
        WHERE codigo = ?
        """, (nombre, observacion, categoria, grupo_id, carpeta_path, codigo))

    conn.commit()

    if codigo:
        cursor.execute("SELECT id FROM personas WHERE codigo = ?", (codigo,))
    else:
        cursor.execute("""
        SELECT id FROM personas
        WHERE nombre = ?
        ORDER BY id DESC
        LIMIT 1
        """, (nombre,))

    persona_id = cursor.fetchone()[0]
    conn.close()
    return persona_id


def actualizar_usuario(persona_id, nombre=None, codigo=None, observacion=None, grupo_nombre=None, activo=None):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    campos = []
    params = []

    if nombre is not None:
        campos.append("nombre = ?")
        params.append(nombre)

    if codigo is not None:
        campos.append("codigo = ?")
        params.append(codigo)

    if observacion is not None:
        campos.append("observacion = ?")
        params.append(observacion)

    if grupo_nombre is not None:
        grupo_nombre = grupo_nombre.upper()
        grupo_id = obtener_grupo_id_por_nombre(grupo_nombre)
        campos.append("categoria = ?")
        params.append(grupo_nombre)
        campos.append("grupo_id = ?")
        params.append(grupo_id)

    if activo is not None:
        campos.append("activo = ?")
        params.append(1 if activo else 0)

    if not campos:
        conn.close()
        return

    params.append(persona_id)
    query = f"UPDATE personas SET {', '.join(campos)} WHERE id = ?"
    cursor.execute(query, params)

    conn.commit()
    conn.close()


def eliminar_usuario(persona_id, eliminar_embeddings=True):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    if eliminar_embeddings:
        cursor.execute("DELETE FROM embeddings WHERE persona_id = ?", (persona_id,))

    cursor.execute("DELETE FROM personas WHERE id = ?", (persona_id,))

    conn.commit()
    conn.close()


def guardar_embedding(persona_id, imagen_path, embedding):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    fecha = datetime.now().isoformat(timespec="seconds")
    embedding_json = json.dumps(embedding.tolist())

    cursor.execute("""
    INSERT INTO embeddings (persona_id, imagen_path, embedding_json, fecha_registro)
    VALUES (?, ?, ?, ?)
    """, (persona_id, imagen_path, embedding_json, fecha))

    conn.commit()
    conn.close()


def obtener_embeddings():
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    cursor.execute("""
    SELECT
        personas.id,
        personas.nombre,
        personas.codigo,
        embeddings.imagen_path,
        embeddings.embedding_json
    FROM embeddings
    INNER JOIN personas ON personas.id = embeddings.persona_id
    WHERE personas.activo = 1
    """)

    datos = cursor.fetchall()
    conn.close()
    return datos


def obtener_embeddings_con_categoria(categoria=None, codigo=None, nombre=None):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    query = """
    SELECT
        personas.id,
        personas.nombre,
        personas.codigo,
        COALESCE(grupos.nombre, personas.categoria) AS grupo_nombre,
        embeddings.imagen_path,
        embeddings.embedding_json
    FROM embeddings
    INNER JOIN personas ON personas.id = embeddings.persona_id
    LEFT JOIN grupos ON grupos.id = personas.grupo_id
    WHERE personas.activo = 1
    """
    params = []

    if categoria and categoria.upper() != "TODOS":
        cat = categoria.upper()

        if cat == "SOSPECHOSO":
            cat = "SOSPECHOSOS"

        query += " AND UPPER(COALESCE(grupos.nombre, personas.categoria)) = ?"
        params.append(cat)

    if codigo:
        query += " AND personas.codigo = ?"
        params.append(codigo)

    if nombre:
        query += " AND LOWER(personas.nombre) = ?"
        params.append(nombre.lower())

    cursor.execute(query, params)
    datos = cursor.fetchall()
    conn.close()
    return datos


def guardar_verificacion(imagen_path, persona_detectada, similitud, resultado):
    inicializar_bd()

    conn = conectar()
    cursor = conn.cursor()

    fecha = datetime.now().isoformat(timespec="seconds")

    cursor.execute("""
    INSERT INTO verificaciones (
        imagen_path,
        persona_detectada,
        similitud,
        resultado,
        fecha_verificacion
    )
    VALUES (?, ?, ?, ?, ?)
    """, (imagen_path, persona_detectada, similitud, resultado, fecha))

    verificacion_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return verificacion_id



def registrar_auditoria(accion, entidad=None, entidad_id=None, detalle=None, usuario_sistema="LOCAL_ADMIN"):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    fecha = datetime.now().isoformat(timespec="seconds")
    cursor.execute("""
    INSERT INTO auditoria_acciones (fecha, usuario_sistema, accion, entidad, entidad_id, detalle)
    VALUES (?, ?, ?, ?, ?, ?)
    """, (fecha, usuario_sistema or "LOCAL", accion, entidad, entidad_id, detalle))
    conn.commit()
    conn.close()


def obtener_auditoria(limit=200):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT id, fecha, usuario_sistema, accion, entidad, entidad_id, detalle
    FROM auditoria_acciones
    ORDER BY id DESC
    LIMIT ?
    """, (int(limit),))
    rows = cursor.fetchall()
    conn.close()
    return rows


def obtener_configuracion(clave, default=None):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    cursor.execute("SELECT valor FROM configuracion_sistema WHERE clave = ?", (clave,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else default


def guardar_configuracion(clave, valor):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    fecha = datetime.now().isoformat(timespec="seconds")
    cursor.execute("""
    INSERT INTO configuracion_sistema (clave, valor, fecha_actualizacion)
    VALUES (?, ?, ?)
    ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor, fecha_actualizacion = excluded.fecha_actualizacion
    """, (clave, str(valor), fecha))
    conn.commit()
    conn.close()
    registrar_auditoria("CONFIG_ACTUALIZADA", "configuracion_sistema", None, f"{clave}={valor}")


def dar_baja_usuario(persona_id, motivo="Baja lógica desde sistema"):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    fecha = datetime.now().isoformat(timespec="seconds")
    cursor.execute("""
    UPDATE personas
    SET activo = 0, eliminado_en = ?, fecha_actualizacion = ?
    WHERE id = ?
    """, (fecha, fecha, persona_id))
    conn.commit()
    conn.close()
    registrar_auditoria("USUARIO_DADO_DE_BAJA", "personas", persona_id, motivo)


def eliminar_usuario_definitivo(persona_id, eliminar_embeddings=True):
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    if eliminar_embeddings:
        cursor.execute("DELETE FROM embeddings WHERE persona_id = ?", (persona_id,))
    cursor.execute("DELETE FROM personas WHERE id = ?", (persona_id,))
    conn.commit()
    conn.close()
    registrar_auditoria("USUARIO_ELIMINADO_DEFINITIVO", "personas", persona_id, f"eliminar_embeddings={eliminar_embeddings}")


def crear_respaldo_bd():
    inicializar_bd()
    if not DB_PATH.exists():
        raise FileNotFoundError(f"No existe la base de datos: {DB_PATH}")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
    salida = BACKUP_DIR / f"rostros_backup_{fecha}.db"
    shutil.copy2(DB_PATH, salida)
    registrar_auditoria("BACKUP_BD", "database", None, str(salida))
    return salida


def limpiar_eventos_antiguos(dias_retencion=90, eliminar_archivos=True):
    from datetime import timedelta
    inicializar_bd()
    limite = datetime.now() - timedelta(days=int(dias_retencion))
    limite_txt = limite.isoformat(timespec="seconds")
    conn = conectar()
    cursor = conn.cursor()
    cursor.execute("SELECT id, imagen_path FROM verificaciones WHERE fecha_verificacion < ?", (limite_txt,))
    rows = cursor.fetchall()
    ids = [r[0] for r in rows]
    archivos_eliminados = 0
    if ids:
        cursor.executemany("DELETE FROM verificaciones WHERE id = ?", [(i,) for i in ids])
    conn.commit()
    conn.close()
    if eliminar_archivos:
        for _event_id, img in rows:
            try:
                p = Path(str(img))
                if not p.is_absolute():
                    p = Path.cwd() / p
                if p.exists() and p.is_file():
                    p.unlink()
                    archivos_eliminados += 1
            except Exception:
                pass
    detalle = f"retencion={dias_retencion} dias, eventos={len(ids)}, archivos={archivos_eliminados}"
    registrar_auditoria("LIMPIEZA_EVENTOS", "verificaciones", None, detalle)
    return {"eventos_eliminados": len(ids), "archivos_eliminados": archivos_eliminados}


def obtener_estado_sistema():
    inicializar_bd()
    conn = conectar()
    cursor = conn.cursor()
    def count(table, where="1=1"):
        try:
            cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}")
            return cursor.fetchone()[0]
        except sqlite3.Error:
            return 0
    estado = {
        "db_path": str(DB_PATH),
        "db_exists": DB_PATH.exists(),
        "db_size_mb": round(DB_PATH.stat().st_size / (1024*1024), 2) if DB_PATH.exists() else 0,
        "personas_activas": count("personas", "activo = 1"),
        "personas_inactivas": count("personas", "activo = 0"),
        "grupos": count("grupos"),
        "embeddings": count("embeddings"),
        "verificaciones": count("verificaciones"),
        "auditoria": count("auditoria_acciones"),
        "retention_days": obtener_configuracion("retention_days", "90"),
    }
    conn.close()
    return estado
