import csv
import hashlib
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path


class DatabaseService:
    def __init__(self, project_root: Path):
        self.project_root = project_root
        self.db_path = project_root / "data" / "database" / "rostros.db"
        self.backup_dir = project_root / "backups"
        self.events_dir = project_root / "resultados" / "eventos"
        self.reports_dir = project_root / "resultados" / "reportes"
        self.recordings_dir = project_root / "data" / "grabaciones"

    def exists(self):
        return self.db_path.exists()

    def connect(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def ensure_schema(self):
        if str(self.project_root) not in sys.path:
            sys.path.insert(0, str(self.project_root))
        app_path = self.project_root / "app"
        if str(app_path) not in sys.path:
            sys.path.insert(0, str(app_path))
        from db import inicializar_bd
        inicializar_bd()

    def audit(self, accion, entidad=None, entidad_id=None, detalle=None, usuario_sistema="LOCAL_ADMIN"):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        fecha = datetime.now().isoformat(timespec="seconds")
        cur.execute("""
        INSERT INTO auditoria_acciones (fecha, usuario_sistema, accion, entidad, entidad_id, detalle)
        VALUES (?, ?, ?, ?, ?, ?)
        """, (fecha, usuario_sistema or "LOCAL", accion, entidad, entidad_id, detalle))
        conn.commit()
        conn.close()

    def hash_pin(self, pin):
        return hashlib.sha256(str(pin).encode("utf-8")).hexdigest()

    def authenticate_user(self, usuario, pin):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT id, usuario, rol, activo, pin_hash
        FROM usuarios_sistema
        WHERE UPPER(usuario) = UPPER(?) AND activo = 1
        """, (usuario.strip(),))
        row = cur.fetchone()
        conn.close()
        if not row:
            return None
        user_id, user_name, rol, activo, pin_hash = row
        if not pin_hash or pin_hash == self.hash_pin(pin):
            self.audit("LOGIN_OK", "usuarios_sistema", user_id, f"rol={rol}", usuario_sistema=user_name)
            return {"id": user_id, "usuario": user_name, "rol": rol}
        self.audit("LOGIN_FALLIDO", "usuarios_sistema", user_id, user_name, usuario_sistema="LOCAL")
        return None

    def list_system_users(self):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT id, usuario, rol, activo, fecha_registro
        FROM usuarios_sistema
        ORDER BY usuario ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return rows

    def create_system_user(self, usuario, rol="OPERADOR", pin="1234"):
        self.ensure_schema()
        usuario = usuario.strip().upper()
        rol = rol.strip().upper()
        if rol not in {"ADMIN", "OPERADOR", "CONSULTA"}:
            raise ValueError("Rol inválido.")
        fecha = datetime.now().isoformat(timespec="seconds")
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        INSERT INTO usuarios_sistema (usuario, rol, activo, fecha_registro, pin_hash)
        VALUES (?, ?, 1, ?, ?)
        """, (usuario, rol, fecha, self.hash_pin(pin)))
        new_id = cur.lastrowid
        conn.commit()
        conn.close()
        self.audit("USUARIO_SISTEMA_CREADO", "usuarios_sistema", new_id, f"usuario={usuario}; rol={rol}")
        return new_id

    def set_system_user_pin(self, usuario, pin):
        self.ensure_schema()
        fecha = datetime.now().isoformat(timespec="seconds")
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        UPDATE usuarios_sistema
        SET pin_hash = ?, fecha_actualizacion = ?
        WHERE UPPER(usuario) = UPPER(?)
        """, (self.hash_pin(pin), fecha, usuario.strip()))
        conn.commit()
        conn.close()
        self.audit("PIN_USUARIO_SISTEMA_CAMBIADO", "usuarios_sistema", None, usuario.strip())

    def get_config(self):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT clave, valor FROM configuracion_sistema")
        data = {k: v for k, v in cur.fetchall()}
        conn.close()
        return data

    def get_config_value(self, clave, default=None):
        return self.get_config().get(clave, default)

    def set_config_value(self, clave, valor):
        self.ensure_schema()
        fecha = datetime.now().isoformat(timespec="seconds")
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        INSERT INTO configuracion_sistema (clave, valor, fecha_actualizacion)
        VALUES (?, ?, ?)
        ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor, fecha_actualizacion = excluded.fecha_actualizacion
        """, (clave, str(valor), fecha))
        conn.commit()
        conn.close()
        self.audit("CONFIG_ACTUALIZADA", "configuracion_sistema", None, f"{clave}={valor}")

    def set_many_config(self, data):
        for clave, valor in data.items():
            self.set_config_value(clave, valor)

    def get_counts(self):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()

        def count(table, where="1=1"):
            try:
                cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}")
                return cur.fetchone()[0]
            except sqlite3.Error:
                return 0

        data = {
            "usuarios_activos": count("personas", "activo = 1"),
            "usuarios_inactivos": count("personas", "activo = 0"),
            "grupos": count("grupos"),
            "embeddings": count("embeddings"),
            "verificaciones": count("verificaciones"),
            "auditoria": count("auditoria_acciones"),
        }
        conn.close()
        return data

    def get_system_status(self):
        counts = self.get_counts()
        status = {
            "Base de datos": str(self.db_path),
            "Existe BD": "Sí" if self.db_path.exists() else "No",
            "Tamaño BD MB": f"{self.db_path.stat().st_size / (1024 * 1024):.2f}" if self.db_path.exists() else "0.00",
            "Capturas eventos": str(self.events_dir),
            "Reportes": str(self.reports_dir),
            "Backups": str(self.backup_dir),
            **counts,
        }
        try:
            import onnxruntime as ort
            status["ONNX providers"] = ", ".join(ort.get_available_providers())
            status["CUDA disponible"] = "Sí" if "CUDAExecutionProvider" in ort.get_available_providers() else "No"
        except Exception as exc:
            status["ONNX/CUDA"] = f"No verificado: {exc}"
        return status

    def get_grupos(self):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT id, nombre, descripcion, activo, fecha_registro
        FROM grupos
        ORDER BY nombre ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return rows

    def create_group(self, nombre, descripcion=""):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        fecha = datetime.now().isoformat(timespec="seconds")
        nombre = nombre.strip().upper()
        cur.execute("""
        INSERT OR IGNORE INTO grupos (nombre, descripcion, activo, fecha_registro)
        VALUES (?, ?, 1, ?)
        """, (nombre, descripcion, fecha))
        grupo_id = cur.lastrowid
        conn.commit()
        conn.close()
        self.audit("GRUPO_CREADO", "grupos", grupo_id or None, nombre)

    def delete_group(self, grupo_id):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM personas WHERE grupo_id = ?", (grupo_id,))
        total = cur.fetchone()[0]
        if total > 0:
            conn.close()
            raise ValueError("No se puede eliminar: el grupo tiene usuarios asignados.")
        cur.execute("DELETE FROM grupos WHERE id = ?", (grupo_id,))
        conn.commit()
        conn.close()
        self.audit("GRUPO_ELIMINADO", "grupos", grupo_id, None)

    def get_personas(self):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT
            personas.id,
            personas.nombre,
            personas.codigo,
            COALESCE(grupos.nombre, personas.categoria) AS grupo,
            personas.activo,
            personas.observacion,
            personas.fecha_registro,
            personas.carpeta_path,
            COUNT(embeddings.id) AS total_embeddings
        FROM personas
        LEFT JOIN embeddings ON embeddings.persona_id = personas.id
        LEFT JOIN grupos ON grupos.id = personas.grupo_id
        GROUP BY personas.id
        ORDER BY personas.id ASC
        """)
        rows = cur.fetchall()
        conn.close()
        return rows

    def update_user_group(self, persona_id, grupo_nombre):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT id FROM grupos WHERE UPPER(nombre) = ?", (grupo_nombre.upper(),))
        row = cur.fetchone()
        if not row:
            conn.close()
            raise ValueError("Grupo no encontrado.")
        grupo_id = row[0]
        fecha = datetime.now().isoformat(timespec="seconds")
        cur.execute("""
        UPDATE personas
        SET grupo_id = ?, categoria = ?, fecha_actualizacion = ?
        WHERE id = ?
        """, (grupo_id, grupo_nombre.upper(), fecha, persona_id))
        conn.commit()
        conn.close()
        self.audit("USUARIO_CAMBIO_GRUPO", "personas", persona_id, grupo_nombre.upper())

    def set_user_active(self, persona_id, activo):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        fecha = datetime.now().isoformat(timespec="seconds")
        cur.execute("""
        UPDATE personas
        SET activo = ?, eliminado_en = CASE WHEN ? = 0 THEN ? ELSE NULL END, fecha_actualizacion = ?
        WHERE id = ?
        """, (1 if activo else 0, 1 if activo else 0, fecha, fecha, persona_id))
        conn.commit()
        conn.close()
        self.audit("USUARIO_ACTIVADO" if activo else "USUARIO_DESACTIVADO", "personas", persona_id, None)

    def delete_user(self, persona_id, delete_embeddings=True, hard_delete=False):
        self.ensure_schema()
        if not hard_delete:
            self.set_user_active(persona_id, False)
            self.audit("USUARIO_BAJA_LOGICA", "personas", persona_id, "No se eliminó físicamente; conserva trazabilidad.")
            return
        conn = self.connect()
        cur = conn.cursor()
        if delete_embeddings:
            cur.execute("DELETE FROM embeddings WHERE persona_id = ?", (persona_id,))
        cur.execute("DELETE FROM personas WHERE id = ?", (persona_id,))
        conn.commit()
        conn.close()
        self.audit("USUARIO_ELIMINADO_DEFINITIVO", "personas", persona_id, f"delete_embeddings={delete_embeddings}")

    def delete_user_embeddings(self, persona_id):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("DELETE FROM embeddings WHERE persona_id = ?", (persona_id,))
        conn.commit()
        conn.close()
        self.audit("EMBEDDINGS_ELIMINADOS", "personas", persona_id, None)


    def get_personas_for_group(self, grupo_nombre=None, activos_solo=True):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        query = """
        SELECT personas.id, personas.nombre, personas.codigo, COALESCE(grupos.nombre, personas.categoria) AS grupo
        FROM personas
        LEFT JOIN grupos ON grupos.id = personas.grupo_id
        WHERE 1=1
        """
        params = []
        if activos_solo:
            query += " AND personas.activo = 1"
        if grupo_nombre and str(grupo_nombre).upper() != "TODOS":
            query += " AND UPPER(COALESCE(grupos.nombre, personas.categoria)) = ?"
            params.append(str(grupo_nombre).upper())
        query += " ORDER BY personas.nombre ASC"
        cur.execute(query, params)
        rows = cur.fetchall()
        conn.close()
        return rows

    def get_eventos(self, limit=100):
        return self.get_eventos_filtered(limit=limit)

    def get_evento_by_id(self, event_id):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT id, fecha_verificacion, persona_detectada, similitud, resultado, imagen_path
        FROM verificaciones
        WHERE id = ?
        """, (int(event_id),))
        row = cur.fetchone()
        conn.close()
        return row

    def get_eventos_filtered(self, fecha_desde=None, fecha_hasta=None, usuario=None, resultado=None, estado_revision=None, order_by="fecha_verificacion", order_dir="DESC", limit=300):
        self.ensure_schema()
        allowed_order = {
            "id": "id",
            "fecha": "fecha_verificacion",
            "usuario": "persona_detectada",
            "similitud": "similitud",
            "resultado": "resultado",
        }
        order_column = allowed_order.get(order_by, "fecha_verificacion")
        order_dir = "ASC" if str(order_dir).upper() == "ASC" else "DESC"
        query = """
        SELECT id, fecha_verificacion, persona_detectada, similitud, resultado, imagen_path, COALESCE(estado_revision, 'PENDIENTE')
        FROM verificaciones
        WHERE 1=1
        """
        params = []
        if fecha_desde:
            query += " AND date(fecha_verificacion) >= date(?)"
            params.append(fecha_desde)
        if fecha_hasta:
            query += " AND date(fecha_verificacion) <= date(?)"
            params.append(fecha_hasta)
        if usuario:
            query += " AND LOWER(COALESCE(persona_detectada, '')) LIKE ?"
            params.append(f"%{usuario.lower()}%")
        if resultado:
            query += " AND LOWER(COALESCE(resultado, '')) LIKE ?"
            params.append(f"%{resultado.lower()}%")
        if estado_revision:
            query += " AND UPPER(COALESCE(estado_revision, 'PENDIENTE')) = ?"
            params.append(str(estado_revision).upper())
        query += f" ORDER BY {order_column} {order_dir} LIMIT ?"
        params.append(int(limit))
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(query, params)
        rows = cur.fetchall()
        conn.close()
        return rows

    def get_auditoria(self, limit=200):
        self.ensure_schema()
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        SELECT id, fecha, usuario_sistema, accion, entidad, entidad_id, detalle
        FROM auditoria_acciones
        ORDER BY id DESC
        LIMIT ?
        """, (int(limit),))
        rows = cur.fetchall()
        conn.close()
        return rows

    def update_event_review_status(self, event_id, estado, nota=None, usuario_sistema="LOCAL_ADMIN"):
        self.ensure_schema()
        estado = str(estado).upper().strip()
        if estado not in {"PENDIENTE", "CONFIRMADO", "FALSO_POSITIVO", "DESCARTADO"}:
            raise ValueError("Estado de revisión inválido.")
        fecha = datetime.now().isoformat(timespec="seconds")
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("""
        UPDATE verificaciones
        SET estado_revision = ?, revisado_por = ?, fecha_revision = ?, nota_revision = ?
        WHERE id = ?
        """, (estado, usuario_sistema, fecha, nota, int(event_id)))
        conn.commit()
        conn.close()
        self.audit("EVENTO_REVISION", "verificaciones", int(event_id), f"estado={estado}; nota={nota}", usuario_sistema=usuario_sistema)

    def generate_thesis_report_csv(self, fecha_desde=None, fecha_hasta=None):
        self.ensure_schema()
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        fecha_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = self.reports_dir / f"reporte_tesis_eventos_{fecha_tag}.csv"
        query = """
        SELECT id, fecha_verificacion, persona_detectada, similitud, resultado,
               COALESCE(estado_revision, 'PENDIENTE') AS estado_revision,
               imagen_path
        FROM verificaciones
        WHERE 1=1
        """
        params = []
        if fecha_desde:
            query += " AND date(fecha_verificacion) >= date(?)"
            params.append(fecha_desde)
        if fecha_hasta:
            query += " AND date(fecha_verificacion) <= date(?)"
            params.append(fecha_hasta)
        query += " ORDER BY fecha_verificacion DESC"
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(query, params)
        rows = cur.fetchall()
        conn.close()
        with out.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "fecha", "persona", "similitud", "resultado", "estado_revision", "imagen"])
            writer.writerows(rows)
            writer.writerow([])
            writer.writerow(["RESUMEN"])
            writer.writerow(["total_eventos", len(rows)])
            writer.writerow(["confirmados", sum(1 for r in rows if r[5] == "CONFIRMADO")])
            writer.writerow(["falsos_positivos", sum(1 for r in rows if r[5] == "FALSO_POSITIVO")])
            writer.writerow(["pendientes", sum(1 for r in rows if r[5] == "PENDIENTE")])
        self.audit("REPORTE_TESIS_GENERADO", "reportes", None, str(out))
        return out

    def cleanup_old_recordings(self, retention_days=180):
        self.ensure_schema()
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        retention_days = int(retention_days)
        cutoff = datetime.now() - timedelta(days=retention_days)
        deleted = 0
        video_exts = {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".webm"}
        for p in self.recordings_dir.rglob("*"):
            try:
                if p.is_file() and p.suffix.lower() in video_exts and datetime.fromtimestamp(p.stat().st_mtime) < cutoff:
                    p.unlink()
                    deleted += 1
            except Exception:
                pass
        self.audit("LIMPIEZA_GRABACIONES", "grabaciones", None, f"retencion={retention_days}; archivos={deleted}")
        return deleted

    def backup_database(self):
        self.ensure_schema()
        if not self.db_path.exists():
            raise FileNotFoundError("No existe la base de datos para respaldar.")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = self.backup_dir / f"rostros_backup_{fecha}.db"
        shutil.copy2(self.db_path, target)
        self.audit("BACKUP_BD", "database", None, str(target))
        return target

    def cleanup_old_events(self, retention_days=90, delete_files=True):
        self.ensure_schema()
        retention_days = int(retention_days)
        limite = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT id, imagen_path FROM verificaciones WHERE fecha_verificacion < ?", (limite,))
        rows = cur.fetchall()
        if rows:
            cur.executemany("DELETE FROM verificaciones WHERE id = ?", [(r[0],) for r in rows])
        conn.commit()
        conn.close()
        deleted_files = 0
        if delete_files:
            for _id, image_path in rows:
                try:
                    p = Path(str(image_path))
                    if not p.is_absolute():
                        p = self.project_root / p
                    if p.exists() and p.is_file():
                        p.unlink()
                        deleted_files += 1
                except Exception:
                    pass
        self.audit("LIMPIEZA_EVENTOS", "verificaciones", None, f"retencion={retention_days}; eventos={len(rows)}; archivos={deleted_files}")
        return len(rows), deleted_files
