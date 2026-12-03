## MedCAT graph export

Turns MedCAT annotations into a knowledge graph of patients, documents and
concepts, and exports it to [networkx](https://networkx.org/) or
[Neo4j](https://neo4j.com/).

This brings back, for MedCAT v2, what the v1 `medcat.neo` helpers and the
"MedCAT & Neo4j" tutorial did.

### Graph schema

| From | Relationship | To | Properties |
|------|--------------|----|------------|
| Patient | `HAS_DOCUMENT` | Document | |
| Document | `MENTIONS` | Concept | `start`, `end`, `source_value`, `acc`, `meta_<task>` (e.g `meta_Presence`) |
| Concept | `IS_A` | Concept | child to parent, from `cdb.addl_info['pt2ch']` if the model has it |

Concept nodes carry `cui`, `name`, `type_ids` and `types`.
Meta annotations (e.g negation from MetaCAT) are kept on each `MENTIONS`
edge, so a negated mention is not mistaken for a diagnosis.

### How to install

```
pip install medcat-graph-export
```

### How to use

```python
from medcat.cat import CAT
from medcat_graph_export import (
    build_graph, patients_with_concepts, export_neo4j_csv)

cat = CAT.load_model_pack("<path to model pack>")
texts = {"doc1": "Patient has kidney failure and fever.",
         "doc2": "Admitted with a seizure."}
docs = {doc_id: cat.get_entities(text) for doc_id, text in texts.items()}

graph = build_graph(
    docs, cat.cdb,
    doc2patient={"doc1": "patient1", "doc2": "patient2"},
    min_acc=0.3,
    # e.g leave out negated mentions if the model has a Presence MetaCAT
    entity_filter=lambda ent: ent.get("meta_anns", {}).get(
        "Presence", {}).get("value") != "Negated",
)

# networkx: query in memory
print(patients_with_concepts(graph, ["<CUI 1>", "<CUI 2>"]))

# Neo4j: write CSVs and an import script
script = export_neo4j_csv(graph, "neo4j_import")
# copy the CSVs into Neo4j's import folder, then:
#   cypher-shell -f neo4j_import/import.cypher
```
