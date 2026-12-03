"""Build a patient - document - concept knowledge graph from MedCAT output."""
from typing import Any, Callable, Iterable, Mapping, Optional, Union

import networkx as nx
from medcat.cdb import CDB
from medcat.data.entities import Entities, Entity


# node labels
PATIENT = "Patient"
DOCUMENT = "Document"
CONCEPT = "Concept"

# relationship types
HAS_DOCUMENT = "HAS_DOCUMENT"
MENTIONS = "MENTIONS"
IS_A = "IS_A"

EntityFilter = Callable[[Entity], bool]
DocId = Union[str, int]


def node_id(label: str, key: DocId) -> str:
    """Returns the unique graph node ID for a given label and key.

    Args:
        label (str): The node label (e.g Patient, Document, Concept).
        key (DocId): The ID within that label (e.g a CUI).

    Returns:
        str: The node ID in the format `<label>:<key>`.
    """
    return f"{label}:{key}"


def _flatten_meta_anns(ent: Entity) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for task, meta_ann in ent.get("meta_anns", {}).items():
        out[f"meta_{task}"] = meta_ann["value"]
        out[f"meta_{task}_confidence"] = meta_ann["confidence"]
    return out


def _add_concept(graph: nx.MultiDiGraph, cdb: CDB, cui: str) -> str:
    nid = node_id(CONCEPT, cui)
    if nid not in graph:
        cui_info = cdb.cui2info.get(cui)
        type_ids = sorted(cui_info["type_ids"]) if cui_info else []
        type_names = [
            cdb.type_id2info[tid].name if tid in cdb.type_id2info else tid
            for tid in type_ids]
        graph.add_node(nid, label=CONCEPT, cui=cui,
                       name=cdb.get_name(cui) if cui_info else cui,
                       type_ids=type_ids, types=type_names)
    return nid


def add_concept_hierarchy(graph: nx.MultiDiGraph, cdb: CDB,
                          only_existing: bool = True) -> int:
    """Adds IS_A (child -> parent) edges from the CDB's concept hierarchy.

    The hierarchy is read from `cdb.addl_info['pt2ch']` (parent to children)
    if the model provides it. Models without it get no hierarchy edges.

    Args:
        graph (nx.MultiDiGraph): The graph to add the edges to.
        cdb (CDB): The concept database.
        only_existing (bool): If True, only link concepts that are already
            in the graph (i.e were mentioned in a document). Otherwise the
            full ontology is added. Defaults to True.

    Returns:
        int: The number of IS_A edges added.
    """
    pt2ch: Mapping[str, Iterable[str]] = cdb.addl_info.get("pt2ch", {})
    added = 0
    for parent, children in pt2ch.items():
        for child in children:
            if child == parent:
                continue
            p_id, c_id = node_id(CONCEPT, parent), node_id(CONCEPT, child)
            if only_existing and (p_id not in graph or c_id not in graph):
                continue
            _add_concept(graph, cdb, parent)
            _add_concept(graph, cdb, child)
            if not graph.has_edge(c_id, p_id, key=IS_A):
                graph.add_edge(c_id, p_id, key=IS_A, type=IS_A)
                added += 1
    return added


def build_graph(docs: Mapping[DocId, Entities], cdb: CDB,
                doc2patient: Optional[Mapping[DocId, DocId]] = None,
                doc_properties: Optional[
                    Mapping[DocId, Mapping[str, Any]]] = None,
                min_acc: float = 0.0,
                entity_filter: Optional[EntityFilter] = None,
                include_hierarchy: bool = True,
                ) -> nx.MultiDiGraph:
    """Builds a knowledge graph from MedCAT annotations.

    The graph has Patient, Document and Concept nodes, with
    Patient -HAS_DOCUMENT-> Document, Document -MENTIONS-> Concept
    and Concept -IS_A-> Concept edges. Each MENTIONS edge keeps the span,
    the detected text, the accuracy and any meta annotations
    (e.g negation or experiencer) so they can be filtered on later.

    Args:
        docs (Mapping[DocId, Entities]): Document ID to the output of
            `CAT.get_entities` for that document.
        cdb (CDB): The concept database of the model that made the
            annotations.
        doc2patient (Optional[Mapping[DocId, DocId]]): Document ID to
            patient ID. If not given, no patient nodes are created.
        doc_properties (Optional[Mapping[DocId, Mapping[str, Any]]]):
            Extra properties (e.g a timestamp) to set on each document node.
        min_acc (float): Skip entities with an accuracy below this.
            Defaults to 0.0.
        entity_filter (Optional[EntityFilter]): If given, only entities
            for which this returns True are added.
        include_hierarchy (bool): Whether to add IS_A edges between the
            mentioned concepts. Defaults to True.

    Returns:
        nx.MultiDiGraph: The knowledge graph.
    """
    graph: nx.MultiDiGraph = nx.MultiDiGraph()
    for doc_id, doc in docs.items():
        d_id = node_id(DOCUMENT, doc_id)
        props = dict(doc_properties.get(doc_id, {})) if doc_properties else {}
        graph.add_node(d_id, label=DOCUMENT, document_id=str(doc_id), **props)
        if doc2patient is not None and doc_id in doc2patient:
            pt = doc2patient[doc_id]
            p_id = node_id(PATIENT, pt)
            graph.add_node(p_id, label=PATIENT, patient_id=str(pt))
            graph.add_edge(p_id, d_id, key=HAS_DOCUMENT, type=HAS_DOCUMENT)
        for ent_num, ent in doc["entities"].items():
            if ent.get("acc", 1.0) < min_acc:
                continue
            if entity_filter is not None and not entity_filter(ent):
                continue
            c_id = _add_concept(graph, cdb, ent["cui"])
            graph.add_edge(
                d_id, c_id, key=f"{MENTIONS}:{ent_num}", type=MENTIONS,
                start=ent.get("start"), end=ent.get("end"),
                source_value=ent.get("source_value"),
                acc=ent.get("acc"), **_flatten_meta_anns(ent))
    if include_hierarchy:
        add_concept_hierarchy(graph, cdb, only_existing=True)
    return graph


def patients_with_concepts(graph: nx.MultiDiGraph,
                           cuis: Iterable[str]) -> set[str]:
    """Finds the patients that have all of the given concepts mentioned.

    Args:
        graph (nx.MultiDiGraph): A graph made by `build_graph`.
        cuis (Iterable[str]): The concept IDs to look for.

    Returns:
        set[str]: The matching patient IDs.
    """
    result: Optional[set[str]] = None
    for cui in cuis:
        c_id = node_id(CONCEPT, cui)
        pts: set[str] = set()
        if c_id in graph:
            for d_id in graph.predecessors(c_id):
                for p_id in graph.predecessors(d_id):
                    if graph.nodes[p_id].get("label") == PATIENT:
                        pts.add(graph.nodes[p_id]["patient_id"])
        result = pts if result is None else result & pts
    return result or set()
