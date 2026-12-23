from unittest.mock import AsyncMock
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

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
from at_ontology_structure.apps.course_structure.exceptions import Conflict
from at_ontology_competencies.apps.competencies import service


def run(func, *args, **kwargs):
    return async_to_sync(func)(*args, **kwargs)


class CompetenceCopyServiceTestCase(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        load_standard_models_if_missing()
        cls.model = OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")

    def make_ontology(self, name="Course", user_id=None, is_public=True):
        return run(
            structure_service.create_ontology,
            {"name": name, "ontology_model_id": str(self.model.id), "is_public": is_public},
            user_id=user_id,
        )

    def create_competence(self, ontology_id, code, description="Описание", parent_id=None, user_id=None):
        data = {"code": code, "description": description}
        if parent_id is not None:
            data["parent_id"] = parent_id
        return run(service.create_competence, ontology_id, data, user_id)

    def competence_type(self):
        return VertexType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.vertex_types.Competence"
        )

    def code_definition(self):
        return VertexTypePropertyDefinition.objects.get(
            vertex_type=self.competence_type(), name="code"
        )

    def description_definition(self):
        return VertexTypePropertyDefinition.objects.get(
            vertex_type=self.competence_type(), name="description"
        )


class CompetenceUniquenessTest(CompetenceCopyServiceTestCase):
    def test_create_and_update_code_uniqueness_case_insensitive(self):
        ontology = self.make_ontology("UniqueCourse")
        created = self.create_competence(ontology["id"], "ПК-2", "Описание")
        for duplicate in ("пк-2", " ПК-2 ", "пк-2"):
            with self.assertRaises(ValidationError) as ctx:
                self.create_competence(ontology["id"], duplicate, "Другое описание")
            assert "code" in ctx.exception.detail

        other = self.create_competence(ontology["id"], "ОПК-3", "Другое")
        other_ontology = self.make_ontology("UniqueCourse2")
        self.create_competence(other_ontology["id"], "ПК-2", "В другой онтологии")

        with self.assertRaises(ValidationError) as ctx:
            run(service.update_competence, ontology["id"], other["id"], {"code": "пк-2"}, None)
        assert "code" in ctx.exception.detail

        unchanged = run(service.update_competence, ontology["id"], created["id"], {"code": "ПК-2"}, None)
        assert unchanged["code"] == "ПК-2"
        description_only = run(
            service.update_competence,
            ontology["id"],
            created["id"],
            {"description": "Новое описание"},
            None,
        )
        assert description_only["description"] == "Новое описание"


class CompetenceCopyTest(CompetenceCopyServiceTestCase):
    def test_copy_all_preserves_hierarchy_and_description(self):
        source = self.make_ontology("CopySource")
        target = self.make_ontology("CopyTarget")
        a = self.create_competence(source["id"], "A-1", "Описание A")
        b = self.create_competence(source["id"], "B-2", "Описание B", parent_id=a["id"])
        c = self.create_competence(source["id"], "C-3", "Описание C", parent_id=b["id"])
        d = self.create_competence(source["id"], "D-4", "Описание D")

        source_obj = Ontology.objects.get(pk=source["id"])
        element_type = VertexType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.vertex_types.Section"
        )
        element = Vertex.objects.create(
            ontology=source_obj, type=element_type, name="section_1", label="Раздел"
        )
        competence_to_element = RelationshipType.objects.get(
            ontology_model=self.model,
            name="CourceDiscipline.relationship_types.CompetenceToElement",
        )
        Relationship.objects.create(
            name="source_link",
            ontology=source_obj,
            type=competence_to_element,
            source_id=a["id"],
            target=element,
        )

        payload = {
            "source_ontology_id": source["id"],
            "competence_ids": [a["id"], b["id"], c["id"], d["id"]],
        }
        result = run(service.copy_competences, target["id"], payload, None)
        assert result["copied_count"] == 4
        by_code = {item["code"]: item for item in result["competencies"]}
        assert set(by_code) == {"A-1", "B-2", "C-3", "D-4"}
        assert by_code["A-1"]["description"] == "Описание A"
        assert by_code["B-2"]["parent_id"] == by_code["A-1"]["id"]
        assert by_code["C-3"]["parent_id"] == by_code["B-2"]["id"]
        assert by_code["D-4"]["parent_id"] is None
        assert len({item["id"] for item in result["competencies"]}) == 4

        target_tree = run(service.get_competence_structure, target["id"], None)["tree"]
        assert [node["code"] for node in target_tree] == ["A-1", "D-4"]
        assert target_tree[0]["children"][0]["code"] == "B-2"
        assert target_tree[0]["children"][0]["children"][0]["code"] == "C-3"

        target_obj = Ontology.objects.get(pk=target["id"])
        assert Vertex.objects.filter(ontology=target_obj, type=self.competence_type()).count() == 4
        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model,
            name="CourceDiscipline.relationship_types.CompetenceHierarchy",
        )
        assert Relationship.objects.filter(
            ontology=target_obj, type=hierarchy_type
        ).count() == 2
        assert Relationship.objects.filter(
            ontology=target_obj, type=competence_to_element
        ).count() == 0
        assert Vertex.objects.filter(ontology=source_obj).count() == 5
        assert Relationship.objects.filter(
            ontology=source_obj, type=competence_to_element
        ).count() == 1

    def test_copy_selected_competence_copies_ancestors(self):
        source = self.make_ontology("SelectSource")
        a = self.create_competence(source["id"], "A")
        b = self.create_competence(source["id"], "B", parent_id=a["id"])
        c = self.create_competence(source["id"], "C", parent_id=b["id"])
        self.create_competence(source["id"], "D")

        target = self.make_ontology("SelectTarget")
        result = run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [c["id"]]},
            None,
        )
        by_code = {item["code"]: item for item in result["competencies"]}
        assert result["copied_count"] == 3
        assert set(by_code) == {"A", "B", "C"}
        assert by_code["A"]["parent_id"] is None
        assert by_code["B"]["parent_id"] == by_code["A"]["id"]
        assert by_code["C"]["parent_id"] == by_code["B"]["id"]
        tree = run(service.get_competence_structure, target["id"], None)["tree"]
        assert [node["code"] for node in tree] == ["A"]
        assert [node["code"] for node in tree[0]["children"]] == ["B"]
        assert [node["code"] for node in tree[0]["children"][0]["children"]] == ["C"]

    def test_copy_reuses_existing_parent_and_links_hierarchy(self):
        source = self.make_ontology("ReuseParentSource")
        a = self.create_competence(source["id"], "A", "Описание A")
        b = self.create_competence(source["id"], "B", "Описание B", parent_id=a["id"])
        c = self.create_competence(source["id"], "C", "Описание C", parent_id=b["id"])

        target = self.make_ontology("ReuseParentTarget")
        existing_b = self.create_competence(target["id"], "B", "Существующая B")
        result = run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [c["id"]]},
            None,
        )
        by_code = {item["code"]: item for item in result["competencies"]}
        assert result["copied_count"] == 2
        assert set(by_code) == {"A", "C"}
        assert by_code["A"]["parent_id"] is None
        assert by_code["C"]["parent_id"] == existing_b["id"]
        tree = run(service.get_competence_structure, target["id"], None)["tree"]
        assert [node["code"] for node in tree] == ["A"]
        assert [node["code"] for node in tree[0]["children"]] == ["B"]
        assert tree[0]["children"][0]["description"] == "Существующая B"
        assert [node["code"] for node in tree[0]["children"][0]["children"]] == ["C"]
        target_obj = Ontology.objects.get(pk=target["id"])
        assert Vertex.objects.filter(ontology=target_obj, type=self.competence_type()).count() == 3

    def test_copy_links_existing_child_under_new_parent(self):
        source = self.make_ontology("ReuseChildSource")
        a = self.create_competence(source["id"], "A", "Описание A")
        self.create_competence(source["id"], "B", "Описание B", parent_id=a["id"])
        target = self.make_ontology("ReuseChildTarget")
        existing_b = self.create_competence(target["id"], "B", "Существующая B")

        result = run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [a["id"]]},
            None,
        )
        assert result["copied_count"] == 1
        assert [item["code"] for item in result["competencies"]] == ["A"]
        new_a_id = result["competencies"][0]["id"]
        assert {"parent_id": new_a_id, "child_id": existing_b["id"]} in result["links"]
        tree = run(service.get_competence_structure, target["id"], None)["tree"]
        assert [node["code"] for node in tree] == ["A"]
        assert [node["code"] for node in tree[0]["children"]] == ["B"]
        assert tree[0]["children"][0]["description"] == "Существующая B"
        target_obj = Ontology.objects.get(pk=target["id"])
        assert Vertex.objects.filter(ontology=target_obj, type=self.competence_type()).count() == 2

    def test_copy_does_not_add_second_parent_to_existing_child(self):
        source = self.make_ontology("OtherParentSource")
        a = self.create_competence(source["id"], "A")
        self.create_competence(source["id"], "B", parent_id=a["id"])
        target = self.make_ontology("OtherParentTarget")
        self.create_competence(target["id"], "X")
        existing_b = self.create_competence(target["id"], "B", "Существующая B", parent_id=None)
        target_tree = run(service.get_competence_structure, target["id"], None)["tree"]
        existing_x = next(node for node in target_tree if node["code"] == "X")
        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.relationship_types.CompetenceHierarchy"
        )
        target_obj = Ontology.objects.get(pk=target["id"])
        Relationship.objects.create(
            name="existing_x_b",
            ontology=target_obj,
            type=hierarchy_type,
            source_id=existing_x["id"],
            target_id=existing_b["id"],
        )

        result = run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [a["id"]]},
            None,
        )
        assert result["copied_count"] == 1
        assert result["links"] == []
        tree = run(service.get_competence_structure, target["id"], None)["tree"]
        assert [node["code"] for node in tree] == ["A", "X"]
        assert tree[0].get("children", []) == []
        assert [node["code"] for node in tree[1]["children"]] == ["B"]

    def test_copy_rejects_duplicate_target_selected_and_same_ontology(self):
        source = self.make_ontology("DupSource")
        a = self.create_competence(source["id"], "X-1", "Из источника")
        b = self.create_competence(source["id"], "Y-2", "Из источника")
        target = self.make_ontology("DupTarget")
        self.create_competence(target["id"], "x-1", "Другое описание в цели")

        with self.assertRaises(ValidationError) as ctx:
            run(
                service.copy_competences,
                target["id"],
                {"source_ontology_id": source["id"], "competence_ids": [a["id"]]},
                None,
            )
        assert "competence_ids" in ctx.exception.detail

        run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [b["id"]]},
            None,
        )
        with self.assertRaises(ValidationError):
            run(
                service.copy_competences,
                target["id"],
                {"source_ontology_id": source["id"], "competence_ids": [b["id"]]},
                None,
            )
        with self.assertRaises(ValidationError):
            run(
                service.copy_competences,
                target["id"],
                {"source_ontology_id": target["id"], "competence_ids": [a["id"]]},
                None,
            )

    def test_copy_rejects_duplicate_codes_inside_source_selection(self):
        source = self.make_ontology("LegacySource")
        source_obj = Ontology.objects.get(pk=source["id"])
        first = Vertex.objects.create(
            ontology=source_obj,
            type=self.competence_type(),
            name="legacy_dup_1",
            label="Z-1",
        )
        second = Vertex.objects.create(
            ontology=source_obj,
            type=self.competence_type(),
            name="legacy_dup_2",
            label="Z-1",
        )
        for vertex in (first, second):
            VertexPropertyAssignment.objects.create(
                vertex=vertex, definition=self.code_definition(), value="Z-1"
            )
            VertexPropertyAssignment.objects.create(
                vertex=vertex, definition=self.description_definition(), value="Legacy"
            )
        target = self.make_ontology("LegacyTarget")
        with self.assertRaises(ValidationError) as ctx:
            run(
                service.copy_competences,
                target["id"],
                {"source_ontology_id": source["id"], "competence_ids": [str(first.pk), str(second.pk)]},
                None,
            )
        assert "competence_ids" in ctx.exception.detail
        result = run(
            service.copy_competences,
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [str(first.pk)]},
            None,
        )
        assert result["copied_count"] == 1

    def test_copy_compensates_created_vertices_on_failure(self):
        source = self.make_ontology("FailSource")
        a = self.create_competence(source["id"], "A")
        b = self.create_competence(source["id"], "B", parent_id=a["id"])
        target = self.make_ontology("FailTarget")
        with patch.object(
            service,
            "_create_hierarchy_relationship",
            new=AsyncMock(side_effect=Conflict("fail")),
        ):
            with self.assertRaises(Conflict):
                run(
                    service.copy_competences,
                    target["id"],
                    {"source_ontology_id": source["id"], "competence_ids": [a["id"], b["id"]]},
                    None,
                )
        target_obj = Ontology.objects.get(pk=target["id"])
        assert Vertex.objects.filter(ontology=target_obj).count() == 0
        assert VertexPropertyAssignment.objects.filter(vertex__ontology=target_obj).count() == 0

    def test_copy_validation_and_errors(self):
        source = self.make_ontology("ErrorSource")
        a = self.create_competence(source["id"], "A")
        target = self.make_ontology("ErrorTarget")
        with self.assertRaises(ValidationError):
            run(service.copy_competences, target["id"], {"source_ontology_id": source["id"], "competence_ids": []}, None)
        with self.assertRaises(ValidationError):
            run(service.copy_competences, target["id"], {"competence_ids": [a["id"]]}, None)
        with self.assertRaises(NotFound):
            run(service.copy_competences, target["id"], {"source_ontology_id": "00000000-0000-0000-0000-000000000000", "competence_ids": [a["id"]]}, None)
        with self.assertRaises(NotFound):
            run(service.copy_competences, target["id"], {"source_ontology_id": source["id"], "competence_ids": ["00000000-0000-0000-0000-000000000000"]}, None)
        with self.assertRaises(NotFound):
            run(service.copy_competences, "00000000-0000-0000-0000-000000000000", {"source_ontology_id": source["id"], "competence_ids": [a["id"]]}, None)

        no_model = Ontology.objects.create(name="CopyNoModel")
        with self.assertRaises(Conflict):
            run(service.copy_competences, target["id"], {"source_ontology_id": str(no_model.pk), "competence_ids": [a["id"]]}, None)

    def test_copy_access_rules(self):
        public = self.make_ontology("CopyPublic")
        personal = self.make_ontology("CopyPersonal", user_id=42, is_public=False)
        competence = self.create_competence(personal["id"], "P-1", "Private", user_id=42)
        target_public = self.make_ontology("CopyTargetPublic")

        with self.assertRaises(NotFound):
            run(
                service.copy_competences,
                target_public["id"],
                {"source_ontology_id": personal["id"], "competence_ids": [competence["id"]]},
                None,
            )
        with self.assertRaises(NotFound):
            run(
                service.copy_competences,
                target_public["id"],
                {"source_ontology_id": personal["id"], "competence_ids": [competence["id"]]},
                7,
            )
        result = run(
            service.copy_competences,
            target_public["id"],
            {"source_ontology_id": personal["id"], "competence_ids": [competence["id"]]},
            42,
        )
        assert result["copied_count"] == 1

        source_competence = self.create_competence(public["id"], "O-1")
        target_personal = self.make_ontology("CopyTargetPersonal", user_id=42, is_public=False)
        with self.assertRaises(NotAuthenticated):
            run(
                service.copy_competences,
                target_personal["id"],
                {"source_ontology_id": public["id"], "competence_ids": [source_competence["id"]]},
                None,
            )
        with self.assertRaises(NotFound):
            run(
                service.copy_competences,
                target_personal["id"],
                {"source_ontology_id": public["id"], "competence_ids": [source_competence["id"]]},
                7,
            )
        result = run(
            service.copy_competences,
            target_personal["id"],
            {"source_ontology_id": public["id"], "competence_ids": [source_competence["id"]]},
            42,
        )
        assert result["copied_count"] == 1
