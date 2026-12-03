import os
import unittest

from medcat.cat import CAT

from medcat_graph_export import (
    build_graph, patients_with_concepts, node_id, CONCEPT)


MODEL_PACK = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "medcat-test-models",
    "mct2_model_pack.zip")


@unittest.skipUnless(os.path.exists(MODEL_PACK), "test model pack missing")
class RealModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls.cat = CAT.load_model_pack(os.path.abspath(MODEL_PACK))
        texts = {
            "d1": "Patient has kidney failure and fever.",
            "d2": "Admitted with a seizure and fever.",
        }
        cls.docs = {k: cls.cat.get_entities(v) for k, v in texts.items()}
        cls.graph = build_graph(
            cls.docs, cls.cat.cdb, doc2patient={"d1": "p1", "d2": "p2"})

    def test_concepts_found(self):
        self.assertIn(node_id(CONCEPT, "C01"), self.graph)
        self.assertIn(node_id(CONCEPT, "C03"), self.graph)

    def test_query_by_concept(self):
        self.assertEqual(
            patients_with_concepts(self.graph, ["C03"]), {"p1", "p2"})


if __name__ == "__main__":
    unittest.main()
