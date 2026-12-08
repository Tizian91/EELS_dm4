"""Git-Clean-Filter: entfernt Ausgaben/Zaehler aus Jupyter-Notebooks.

Liest ein Notebook von stdin und schreibt es ohne Ausgaben nach stdout, damit
keine aus Messdaten erzeugten Ergebnisse (Plots, Statistiken) ins Repo gelangen.
Die lokale Datei bleibt unveraendert.

Einrichtung (einmalig je Klon):
    git config filter.nbstrip.clean "python tools/nbstrip.py"
    git config filter.nbstrip.smudge cat
"""
import json
import sys


def main():
    raw = sys.stdin.buffer.read().decode("utf-8")
    nb = json.loads(raw)
    for cell in nb.get("cells", []):
        if cell.get("cell_type") == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    nb.get("metadata", {}).pop("widgets", None)
    out = json.dumps(nb, indent=1, ensure_ascii=False) + "\n"
    sys.stdout.buffer.write(out.encode("utf-8"))


if __name__ == "__main__":
    main()
