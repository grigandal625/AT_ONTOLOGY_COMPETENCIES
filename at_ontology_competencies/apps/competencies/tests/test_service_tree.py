from asgiref.sync import async_to_sync
from django.test import TestCase

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology.model_definitions import load_standard_models_if_missing
from at_ontology_structure.apps.course_structure import service as structure_service
from at_ontology_competencies.apps.competencies import service


def run(func, *args, **kwargs):
    return async_to_sync(func)(*args, **kwargs)


class CompetenceTreeServiceTest(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        load_standard_models_if_missing()
        cls.model = OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")

    def make_ontology(self, name="Course"):
        return run(
            structure_service.create_ontology,
            {"name": name, "ontology_model_id": str(self.model.id), "is_public": True},
            user_id=None,
        )

    def create_competence(self, ontology_id, code, description="Desc", parent_id=None):
        return run(
            service.create_competence,
            ontology_id,
            {"code": code, "description": description, "parent_id": parent_id},
            None,
        )

    def test_tree_structure_and_ordering(self):
        ontology = self.make_ontology()
        root = self.create_competence(ontology["id"], "ОПК-2")
        child_a = self.create_competence(ontology["id"], "ПК-3", parent_id=root["id"])
        child_b = self.create_competence(ontology["id"], "ПК-1", parent_id=root["id"])
        child_c = self.create_competence(ontology["id"], "ОПК-3", parent_id=root["id"])
        data = run(service.get_competence_structure, ontology["id"], None)
        assert data["ontology"]["id"] == ontology["id"]
        assert [node["id"] for node in data["tree"]] == [root["id"]]
        assert [node["id"] for node in data["tree"][0]["children"]] == [
            child_c["id"],
            child_b["id"],
            child_a["id"],
        ]
        for child in data["tree"][0]["children"]:
            assert child["parent_id"] == root["id"]

    def test_delete_middle_lifts_children_to_parent(self):
        ontology = self.make_ontology()
        a = self.create_competence(ontology["id"], "A")
        b = self.create_competence(ontology["id"], "B", parent_id=a["id"])
        c = self.create_competence(ontology["id"], "C", parent_id=b["id"])
        d = self.create_competence(ontology["id"], "D", parent_id=b["id"])
        run(service.delete_competence, ontology["id"], b["id"], None)

        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.relationship_types.CompetenceHierarchy"
        )
        assert not Vertex.objects.filter(pk=b["id"]).exists()
        assert not VertexPropertyAssignment.objects.filter(vertex_id=b["id"]).exists()
        assert not Relationship.objects.filter(ontology_id=ontology["id"], source_id=b["id"]).exists()
        assert not Relationship.objects.filter(ontology_id=ontology["id"], target_id=b["id"]).exists()
        for child in (c, d):
            relationships = Relationship.objects.filter(
                ontology_id=ontology["id"], type=hierarchy_type, target_id=child["id"]
            )
            assert relationships.count() == 1
            assert str(relationships.get().source_id) == a["id"]

    def test_delete_root_lifts_children_to_roots(self):
        ontology = self.make_ontology()
        root = self.create_competence(ontology["id"], "Root")
        child = self.create_competence(ontology["id"], "Child", parent_id=root["id"])
        run(service.delete_competence, ontology["id"], root["id"], None)
        data = run(service.get_competence_structure, ontology["id"], None)
        assert [node["id"] for node in data["tree"]] == [child["id"]]
        assert data["tree"][0]["parent_id"] is None

    def test_delete_does_not_duplicate_existing_parent_link(self):
        ontology = self.make_ontology()
        a = self.create_competence(ontology["id"], "A")
        b = self.create_competence(ontology["id"], "B", parent_id=a["id"])
        c = self.create_competence(ontology["id"], "C", parent_id=b["id"])
        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.relationship_types.CompetenceHierarchy"
        )
        Relationship.objects.create(
            name="legacy_duplicate_link",
            ontology_id=ontology["id"],
            type=hierarchy_type,
            source_id=a["id"],
            target_id=c["id"],
        )
        run(service.delete_competence, ontology["id"], b["id"], None)
        links = Relationship.objects.filter(
            ontology_id=ontology["id"], type=hierarchy_type, source_id=a["id"], target_id=c["id"]
        )
        assert links.count() == 1

    def test_malformed_tree_includes_all_vertices_without_infinite_loop(self):
        ontology = self.make_ontology()
        ontology_obj = Ontology.objects.get(pk=ontology["id"])
        competence_type = VertexType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.vertex_types.Competence"
        )
        code_def = VertexTypePropertyDefinition.objects.get(vertex_type=competence_type, name="code")
        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.relationship_types.CompetenceHierarchy"
        )

        def make_vertex(name, code):
            vertex = Vertex.objects.create(
                ontology=ontology_obj, type=competence_type, name=name, label=code
            )
            VertexPropertyAssignment.objects.create(vertex=vertex, definition=code_def, value=code)
            return vertex

        a = make_vertex("v_a", "A")
        b = make_vertex("v_b", "B")
        c = make_vertex("v_c", "C")
        d = make_vertex("v_d", "D")
        e = make_vertex("v_e", "E")
        f = make_vertex("v_f", "F")

        relationships = [
            (b, a),
            (c, a),
            (a, d),
            (d, a),
            (e, f),
            (f, e),
        ]
        for index, (source, target) in enumerate(relationships):
            Relationship.objects.create(
                name=f"legacy_rel_{index}",
                ontology=ontology_obj,
                type=hierarchy_type,
                source=source,
                target=target,
            )

        data = run(service.get_competence_structure, ontology["id"], None)
        collected = []

        def walk(nodes):
            for node in nodes:
                collected.append(node["id"])
                walk(node.get("children", []))

        walk(data["tree"])
        assert set(collected) == {str(v.pk) for v in (a, b, c, d, e, f)}
        assert len(collected) == 6
        flat = run(service.list_competencies_flat, ontology["id"], None)
        assert {item["id"] for item in flat} == {str(v.pk) for v in (a, b, c, d, e, f)}
