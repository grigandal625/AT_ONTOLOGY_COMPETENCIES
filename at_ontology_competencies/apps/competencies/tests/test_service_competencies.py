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
from at_ontology_structure.apps.course_structure.models import OntologyModelSettings
from at_ontology_competencies.apps.competencies import service


def run(func, *args, **kwargs):
    return async_to_sync(func)(*args, **kwargs)


class CompetenceServiceTestCase(TestCase):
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

    def create_competence(self, ontology_id, code="ПК-1", description="Описание", parent_id=None, user_id=None):
        return run(
            service.create_competence,
            ontology_id,
            {"code": code, "description": description, "parent_id": parent_id},
            user_id,
        )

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


class CompetenceCrudTest(CompetenceServiceTestCase):
    def test_create_root_and_child_competence(self):
        ontology = self.make_ontology()
        root = self.create_competence(ontology["id"], code="ПК-2", description="Описание ПК")
        assert root["code"] == "ПК-2"
        assert root["description"] == "Описание ПК"
        assert root["parent_id"] is None
        assert root["label"] == "ПК-2"
        assert root["name"].startswith("competence_")
        assert len(root["name"]) == len("competence_") + 8
        vertex = Vertex.objects.get(pk=root["id"])
        assert vertex.type_id == self.competence_type().id
        code_assignment = VertexPropertyAssignment.objects.get(
            vertex_id=root["id"], definition_id=self.code_definition().id
        )
        assert code_assignment.value == "ПК-2"
        description_assignment = VertexPropertyAssignment.objects.get(
            vertex_id=root["id"], definition_id=self.description_definition().id
        )
        assert description_assignment.value == "Описание ПК"

        child = self.create_competence(
            ontology["id"], code="ПК-3", description="Дочерняя", parent_id=root["id"]
        )
        assert child["parent_id"] == root["id"]
        hierarchy_type = RelationshipType.objects.get(
            ontology_model=self.model, name="CourceDiscipline.relationship_types.CompetenceHierarchy"
        )
        relationship = Relationship.objects.get(
            ontology_id=ontology["id"], type=hierarchy_type, target_id=child["id"]
        )
        assert str(relationship.source_id) == root["id"]

        flat = run(service.list_competencies_flat, ontology["id"], None)
        by_id = {item["id"]: item for item in flat}
        assert by_id[root["id"]]["parent_id"] is None
        assert by_id[child["id"]]["parent_id"] == root["id"]

    def test_update_code_and_description_partial(self):
        ontology = self.make_ontology()
        created = self.create_competence(ontology["id"], code="ПК-1", description="Старое")
        updated = run(
            service.update_competence,
            ontology["id"],
            created["id"],
            {"code": "ПК-9"},
            None,
        )
        assert updated["code"] == "ПК-9"
        assert updated["description"] == "Старое"
        assert updated["label"] == "ПК-9"
        assert Vertex.objects.get(pk=created["id"]).label == "ПК-9"

        updated_description = run(
            service.update_competence,
            ontology["id"],
            created["id"],
            {"description": "Новое"},
            None,
        )
        assert updated_description["code"] == "ПК-9"
        assert updated_description["description"] == "Новое"

        with self.assertRaises(ValidationError):
            run(service.update_competence, ontology["id"], created["id"], {}, None)
        with self.assertRaises(ValidationError):
            run(service.update_competence, ontology["id"], created["id"], {"code": "  "}, None)
        with self.assertRaises(ValidationError):
            run(service.update_competence, ontology["id"], created["id"], {"description": ""}, None)
        with self.assertRaises(NotFound):
            run(service.update_competence, ontology["id"], "00000000-0000-0000-0000-000000000000", {"code": "X"}, None)

    def test_update_legacy_competence_creates_missing_assignments(self):
        ontology = self.make_ontology()
        legacy = Vertex.objects.create(
            ontology=Ontology.objects.get(pk=ontology["id"]),
            type=self.competence_type(),
            name="legacy_competence",
            label="Legacy",
        )
        updated = run(
            service.update_competence,
            ontology["id"],
            str(legacy.pk),
            {"description": "Появилось описание"},
            None,
        )
        assert updated["code"] == ""
        assert updated["description"] == "Появилось описание"
        assert VertexPropertyAssignment.objects.filter(
            vertex=legacy, definition=self.description_definition()
        ).count() == 1
        updated_code = run(
            service.update_competence,
            ontology["id"],
            str(legacy.pk),
            {"code": "ПК-77"},
            None,
        )
        assert updated_code["code"] == "ПК-77"
        assert updated_code["label"] == "ПК-77"
        assert VertexPropertyAssignment.objects.filter(
            vertex=legacy, definition=self.code_definition(), value="ПК-77"
        ).count() == 1

    def test_validation_errors_and_get_errors(self):
        ontology = self.make_ontology()
        with self.assertRaises(ValidationError) as ctx:
            self.create_competence(ontology["id"], code=" ", description="Desc")
        assert "code" in ctx.exception.detail
        with self.assertRaises(ValidationError) as ctx:
            self.create_competence(ontology["id"], code="CO1", description=" ")
        assert "description" in ctx.exception.detail
        with self.assertRaises(NotFound):
            self.create_competence(
                ontology["id"],
                code="CO1",
                description="Desc",
                parent_id="00000000-0000-0000-0000-000000000000",
            )
        created = self.create_competence(ontology["id"], code="CO2", description="Desc")
        fetched = run(service.get_competence, ontology["id"], created["id"], None)
        assert fetched["id"] == created["id"]
        with self.assertRaises(NotFound):
            run(service.get_competence, ontology["id"], "00000000-0000-0000-0000-000000000000", None)

    def test_read_normalization_of_legacy_values(self):
        ontology = self.make_ontology()
        vertex = Vertex.objects.create(
            ontology=Ontology.objects.get(pk=ontology["id"]),
            type=self.competence_type(),
            name="legacy_norm",
            label="Legacy norm",
        )
        data = run(service.get_competence_structure, ontology["id"], None)
        node = data["tree"][0]
        assert node["id"] == str(vertex.pk)
        assert node["code"] == ""
        assert node["description"] == ""

        VertexPropertyAssignment.objects.create(
            vertex=vertex,
            definition=self.code_definition(),
            value={"code": "ПК-7"},
        )
        VertexPropertyAssignment.objects.create(
            vertex=vertex,
            definition=self.description_definition(),
            value=123,
        )
        node = run(service.get_competence_structure, ontology["id"], None)["tree"][0]
        assert node["code"] == "ПК-7"
        assert node["description"] == ""


class CompetenceSettingsAndAccessTest(CompetenceServiceTestCase):
    def _create_custom_types(self):
        custom_competence = VertexType.objects.create(
            ontology_model=self.model, name="Test.CustomCompetence", label="Custom"
        )
        VertexTypePropertyDefinition.objects.create(
            vertex_type=custom_competence, name="custom_code", allows_multiple=False
        )
        VertexTypePropertyDefinition.objects.create(
            vertex_type=custom_competence, name="custom_description", allows_multiple=False
        )
        RelationshipType.objects.create(
            ontology_model=self.model, name="Test.CustomCompetenceHierarchy"
        )
        return custom_competence

    def test_settings_driven_resolution(self):
        custom_type = self._create_custom_types()
        OntologyModelSettings.objects.create(
            ontology_model_name=self.model.name,
            competence_type_name="Test.CustomCompetence",
            competence_code_field_name="custom_code",
            competence_description_field_name="custom_description",
            competence_hierarchy_relationship_type_name="Test.CustomCompetenceHierarchy",
        )
        ontology = self.make_ontology()
        root = self.create_competence(ontology["id"], code="C-1", description="Описание 1")
        vertex = Vertex.objects.get(pk=root["id"])
        assert vertex.type_id == custom_type.id
        assert VertexPropertyAssignment.objects.filter(
            vertex=vertex, definition__name="custom_code", value="C-1"
        ).exists()
        child = self.create_competence(
            ontology["id"], code="C-2", description="Описание 2", parent_id=root["id"]
        )
        relationship = Relationship.objects.get(
            ontology_id=ontology["id"],
            type__name="Test.CustomCompetenceHierarchy",
            target_id=child["id"],
        )
        assert str(relationship.source_id) == root["id"]

    def test_missing_configured_type_or_property_conflict(self):
        OntologyModelSettings.objects.create(ontology_model_name=self.model.name)
        ontology = self.make_ontology()
        created = self.create_competence(ontology["id"], code="C-1", description="Desc")
        settings = OntologyModelSettings.objects.get(ontology_model_name=self.model.name)
        settings.competence_hierarchy_relationship_type_name = "Missing.Hierarchy"
        settings.save(update_fields=["competence_hierarchy_relationship_type_name"])
        with self.assertRaises(Conflict):
            run(service.create_competence, ontology["id"], {"code": "C-2", "description": "D"}, None)
        with self.assertRaises(Conflict):
            run(service.create_competence, ontology["id"], {"code": "C-2", "description": "D", "parent_id": created["id"]}, None)

    def test_access_rules(self):
        open_ontology = self.make_ontology(name="Open", user_id=None, is_public=True)
        created = self.create_competence(open_ontology["id"], code="O-1", description="Open")
        run(service.update_competence, open_ontology["id"], created["id"], {"description": "Changed"}, None)
        run(service.delete_competence, open_ontology["id"], created["id"], None)

        personal = self.make_ontology(name="Personal", user_id=42, is_public=False)
        own = self.create_competence(personal["id"], code="P-1", description="Private", user_id=42)
        with self.assertRaises(NotFound):
            run(service.get_competence_structure, personal["id"], None)
        with self.assertRaises(NotFound):
            run(service.get_competence_structure, personal["id"], 7)
        with self.assertRaises(NotAuthenticated):
            run(
                service.create_competence,
                personal["id"],
                {"code": "P-2", "description": "Private"},
                None,
            )
        with self.assertRaises(NotFound):
            run(
                service.create_competence,
                personal["id"],
                {"code": "P-2", "description": "Private"},
                7,
            )
        data = run(service.get_competence_structure, personal["id"], 42)
        assert [node["id"] for node in data["tree"]] == [own["id"]]
        run(service.update_competence, personal["id"], own["id"], {"description": "Updated"}, 42)
        run(service.delete_competence, personal["id"], own["id"], 42)
