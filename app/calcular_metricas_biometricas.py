"""
Calcula métricas biométricas desde un CSV de evaluación manual.

Formato esperado del CSV de entrada:
    esperado,detectado,similitud
    JOEL,JOEL,0.72
    JOEL,NO_IDENTIFICADO,0.21
    DESCONOCIDO,PEDRO,0.55

Reglas:
- esperado = identidad real observada por revisión humana.
- detectado = identidad reportada por el sistema, o NO_IDENTIFICADO.
- DESCONOCIDO representa una persona que no debería estar en la base.

Uso:
    python -m app.calcular_metricas_biometricas --csv data/evaluacion_manual.csv --umbral 0.35
"""
import argparse
import csv
from pathlib import Path
from datetime import datetime

try:
    from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, confusion_matrix, classification_report
except Exception as exc:  # pragma: no cover
    raise SystemExit(f"Falta scikit-learn para calcular métricas: {exc}")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORTS_DIR = PROJECT_ROOT / "resultados" / "reportes"


def normalizar(valor):
    return (valor or "").strip().upper() or "NO_IDENTIFICADO"


def cargar_csv(path: Path, umbral: float):
    esperados = []
    detectados = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            esperado = normalizar(row.get("esperado"))
            detectado = normalizar(row.get("detectado"))
            similitud_txt = row.get("similitud", "")
            try:
                similitud = float(similitud_txt) if similitud_txt not in (None, "") else 0.0
            except ValueError:
                similitud = 0.0
            if similitud < umbral:
                detectado = "NO_IDENTIFICADO"
            esperados.append(esperado)
            detectados.append(detectado)
    return esperados, detectados


def calcular(esperados, detectados):
    labels = sorted(set(esperados) | set(detectados))
    return {
        "total_muestras": len(esperados),
        "accuracy": accuracy_score(esperados, detectados),
        "precision_macro": precision_score(esperados, detectados, average="macro", zero_division=0),
        "recall_macro": recall_score(esperados, detectados, average="macro", zero_division=0),
        "f1_macro": f1_score(esperados, detectados, average="macro", zero_division=0),
        "labels": labels,
        "confusion_matrix": confusion_matrix(esperados, detectados, labels=labels),
        "classification_report": classification_report(esperados, detectados, labels=labels, zero_division=0),
    }


def guardar_reporte(resultados, salida: Path):
    with open(salida, "w", encoding="utf-8") as f:
        f.write("REPORTE DE MÉTRICAS BIOMÉTRICAS\n")
        f.write("================================\n\n")
        f.write(f"Total muestras: {resultados['total_muestras']}\n")
        f.write(f"Accuracy: {resultados['accuracy']:.4f}\n")
        f.write(f"Precision macro: {resultados['precision_macro']:.4f}\n")
        f.write(f"Recall macro: {resultados['recall_macro']:.4f}\n")
        f.write(f"F1 macro: {resultados['f1_macro']:.4f}\n\n")
        f.write("Etiquetas:\n")
        f.write(", ".join(resultados["labels"]) + "\n\n")
        f.write("Matriz de confusión:\n")
        f.write(str(resultados["confusion_matrix"]) + "\n\n")
        f.write("Reporte de clasificación:\n")
        f.write(resultados["classification_report"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", required=True, help="CSV de evaluación manual con columnas esperado,detectado,similitud")
    parser.add_argument("--umbral", type=float, default=0.35, help="Umbral de similitud usado para decidir reconocimiento")
    args = parser.parse_args()

    entrada = Path(args.csv)
    if not entrada.exists():
        raise SystemExit(f"No existe el archivo: {entrada}")

    esperados, detectados = cargar_csv(entrada, args.umbral)
    if not esperados:
        raise SystemExit("El CSV no tiene filas evaluables.")

    resultados = calcular(esperados, detectados)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    salida = REPORTS_DIR / f"metricas_biometricas_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    guardar_reporte(resultados, salida)

    print(f"Total muestras: {resultados['total_muestras']}")
    print(f"Accuracy: {resultados['accuracy']:.4f}")
    print(f"Precision macro: {resultados['precision_macro']:.4f}")
    print(f"Recall macro: {resultados['recall_macro']:.4f}")
    print(f"F1 macro: {resultados['f1_macro']:.4f}")
    print("Reporte:", salida)


if __name__ == "__main__":
    main()
