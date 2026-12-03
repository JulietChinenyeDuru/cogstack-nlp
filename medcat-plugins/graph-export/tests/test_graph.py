import csv
import os
import tempfile
import unittest
from unittest.mock import MagicMock

from medcat_graph_export import (
    CONCEPT,
    DOCUMENT,
    HAS_DOCUMENT,
    IS_A,
    MENTIONS,
    PATIENT,
    build_graph,
    export_neo4j_csv,
    node_id,
    patients_with_concepts,
)


def _ent(cui: str, start: int, end: int, acc: float = 1.0,
         negated: bool = False) -> dict:
    return {
        "cui": cui, "pretty_name": cui, "source_value": cui, "start": start,
        "end": end, "acc": acc, "type_ids": [],
        "meta_anns": {"Presence": {
            "value": "Negated" if negated else "True", "confidence": 0.9,
            "name": "Presence"}},
    }


def _make_cdb() -> MagicMock:
    cdb = MagicMock()
    cdb.cui2info = {
        "C01": {"type_ids": {"T1"}}, "C02": {"type_ids": set()},
        "C03": {"type_ids": set()}, "C00": {"type_ids": set()},
    }
    t1 = MagicMock()
    t1.name = "Disorder"
    cdb.type_id2info = {"T1": t1}
    cdb.get_name.side_effect = lambda cui: f"name of {cui}"
    # C00 is the parent of C01 and C02
    cdb.addl_info = {"pt2ch": {"C00": {"C01", "C02"}}}
    return cdb


DOCS = {
    "d1": {"entities": {0: _ent("C01", 0, 5), 1: _ent("C02", 10, 15)},
           "tokens": [], "relations": [], "text": None},
    "d2": {"entities": {0: _ent("C01", 0, 5, negated=True),
                        1: _ent("C03", 7, 9, acc=0.1)},
           "tokens": [], "relations": [], "text": None},
}
DOC2PT = {"d1": "p1", "d2": "p2"}


class BuildGraphTests(unittest.TestCase):

    def setUp(self) -> None:
        self.cdb = _make_cdb()
        self.graph = build_graph(DOCS, self.cdb, doc2patient=DOC2PT,
                                 doc_properties={"d1": {"time": "2020"}})

    def test_has_all_node_types(self):
        labels = {d["label"] for _, d in self.graph.nodes(data=True)}
        self.assertEqual(labels, {PATIENT, DOCUMENT, CONCEPT})

    def test_concept_node_has_name_and_types(self):
        node = self.graph.nodes[node_id(CONCEPT, "C01")]
        self.assertEqual(node["name"], "name of C01")
        self.assertEqual(node["types"], ["Disorder"])

    def test_document_properties_kept(self):
        self.assertEqual(
            self.graph.nodes[node_id(DOCUMENT, "d1")]["time"], "2020")

    def test_patient_links_to_document(self):
        self.assertTrue(self.graph.has_edge(
            node_id(PATIENT, "p1"), node_id(DOCUMENT, "d1"),
            key=HAS_DOCUMENT))

    def test_mention_keeps_span_and_meta_anns(self):
        edges = self.graph.get_edge_data(
            node_id(DOCUMENT, "d2"), node_id(CONCEPT, "C01"))
        (data,) = edges.values()
        self.assertEqual(data["type"], MENTIONS)
        self.assertEqual((data["start"], data["end"]), (0, 5))
        self.assertEqual(data["meta_Presence"], "Negated")

    def test_hierarchy_only_links_mentioned_concepts(self):
        # C00 was never mentioned, so it is not added by default
        self.assertNotIn(node_id(CONCEPT, "C00"), self.graph)

    def test_full_hierarchy(self):
        graph = build_graph(DOCS, self.cdb, include_hierarchy=False)
        from medcat_graph_export import add_concept_hierarchy
        added = add_concept_hierarchy(graph, self.cdb, only_existing=False)
        self.assertEqual(added, 2)
        self.assertTrue(graph.has_edge(
            node_id(CONCEPT, "C01"), node_id(CONCEPT, "C00"), key=IS_A))

    def test_min_acc_filters_entities(self):
        graph = build_graph(DOCS, self.cdb, min_acc=0.5)
        self.assertNotIn(node_id(CONCEPT, "C03"), graph)

    def test_entity_filter_can_drop_negated(self):
        graph = build_graph(
            DOCS, self.cdb, doc2patient=DOC2PT,
            entity_filter=lambda e: e["meta_anns"]["Presence"]["value"]
            != "Negated")
        self.assertEqual(patients_with_concepts(graph, ["C01"]), {"p1"})

    def test_patients_with_all_concepts(self):
        self.assertEqual(
            patients_with_concepts(self.graph, ["C01"]), {"p1", "p2"})
        self.assertEqual(
            patients_with_concepts(self.graph, ["C01", "C02"]), {"p1"})
        self.assertEqual(patients_with_concepts(self.graph, ["CXX"]), set())

    def test_no_patients_without_mapping(self):
        graph = build_graph(DOCS, self.cdb)
        labels = {d["label"] for _, d in graph.nodes(data=True)}
        self.assertNotIn(PATIENT, labels)


class ExportNeo4jTests(unittest.TestCase):

    def test_writes_csvs_and_script(self):
        graph = build_graph(DOCS, _make_cdb(), doc2patient=DOC2PT)
        with tempfile.TemporaryDirectory() as out:
            script = export_neo4j_csv(graph, out)
            files = set(os.listdir(out))
            self.assertIn("nodes_concept.csv", files)
            self.assertIn("rels_mentions.csv", files)
            self.assertIn("rels_has_document.csv", files)
            with open(script, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("MERGE (n:Concept {id: row.id})", text)
            self.assertIn("CREATE (a)-[r:MENTIONS]->(b)", text)
            with open(os.path.join(out, "rels_mentions.csv"),
                      encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 4)
            self.assertIn("meta_Presence", rows[0])


if __name__ == "__main__":
    unittest.main()
