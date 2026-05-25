from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_DIR = DATA_DIR / "database"
DB_PATH = DATABASE_DIR / "rostros.db"
BACKUP_DIR = PROJECT_ROOT / "backups"
EVENTS_DIR = PROJECT_ROOT / "resultados" / "eventos"
REPORTS_DIR = PROJECT_ROOT / "resultados" / "reportes"
RECORDINGS_DIR = DATA_DIR / "grabaciones"
RETENTION_DAYS_DEFAULT = 90


def ensure_project_dirs():
    for folder in [DATA_DIR, DATABASE_DIR, BACKUP_DIR, EVENTS_DIR, REPORTS_DIR, RECORDINGS_DIR, DATA_DIR / "rostros_autorizados"]:
        folder.mkdir(parents=True, exist_ok=True)


def relative_to_project(path):
    if not path:
        return ""
    p = Path(str(path))
    try:
        return str(p.resolve().relative_to(PROJECT_ROOT.resolve()))
    except Exception:
        return str(path)
