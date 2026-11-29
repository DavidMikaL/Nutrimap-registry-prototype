# Nutrimap-registry-prototype

**KI-generierter Code.**

Das ist die Verknüpfungsschicht aus meinem Vorläuferprojekt.
Mir sind mehrere fachliche Fehler in diesem Auszug aufgefallen. Ich teile ihn als Proof of Concept, um zu zeigen, dass ich nicht bei null anfange.

![Zutaten-Tab](docs/ingredients.png)

![Quellen-Tab](docs/sources.png)

## Ausprobieren

Das Repository enthält **keine Daten**. Welche Dateien wohin gehören, steht in
[data/README.md](data/README.md).

```
python -m venv .venv && source .venv/bin/activate
pip install -e ".[gui,dev]"
python scripts/build_db.py
python -m nutrimap_registry_prototype.gui
```

Getestet mit Python 3.14. Tests: `pytest`

## Datenquellen

Die Daten behalten ihre eigenen Lizenzen. Die Screenshots zeigen Einträge aus dem BLS.

- Max Rubner-Institut (2025): Bundeslebensmittelschlüssel (BLS), Version 4.0 -
  Deutsche Nährstoffdatenbank. Karlsruhe. DOI: 10.25826/Data20251217-134202-0.
  Lizenz: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). https://blsdb.de/
- U.S. Department of Agriculture, Agricultural Research Service. FoodData Central:
  Foundation Foods und SR Legacy. Public Domain (CC0 1.0). https://fdc.nal.usda.gov/
