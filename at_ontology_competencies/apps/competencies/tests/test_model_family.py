import uuid

from django.test import TestCase

from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology_structure.apps.course_structure import service as structure_service
from at_ontology_competencies.apps.competencies import service
from at_ontology_competencies.apps.competencies.tests.helpers import load_test_models


class ModelFamilyCompetenciesTest(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        cls.model = load_test_models()
        cls.child_model = OntologyModel.objects.create(
            name="competencies-family-child-model"
        )
        cls.child_model.imports.add(cls.model)

    async def _create_ontology(self, prefix="competencies-family"):
        return await structure_service.create_ontology(
            {
                "name": f"{prefix}-{uuid.uuid4().hex[:8]}",
                "ontology_model_id": str(self.child_model.id),
                "is_public": True,
            },
            user_id=None,
        )

    async def test_competencies_crud_uses_types_from_imported_model(self):
        ontology = await self._create_ontology()
        created = await service.create_competence(
            ontology["id"],
            {"code": "FAM-1", "description": "Компетенция из импортируемого типа"},
            user_id=None,
        )
        assert created["code"] == "FAM-1"

        tree = await service.get_competence_structure(ontology["id"], user_id=None)
        assert [node["code"] for node in tree["tree"]] == ["FAM-1"]
        flat = await service.list_competencies_flat(ontology["id"], user_id=None)
        assert [node["code"] for node in flat] == ["FAM-1"]
        got = await service.get_competence(
            ontology["id"], created["id"], user_id=None
        )
        assert got["code"] == "FAM-1"
        updated = await service.update_competence(
            ontology["id"],
            created["id"],
            {"code": "FAM-2", "description": "Обновлено"},
            user_id=None,
        )
        assert updated["code"] == "FAM-2"

        child = await service.create_competence(
            ontology["id"],
            {
                "code": "FAM-CHILD",
                "description": "Дочерняя",
                "parent_id": created["id"],
            },
            user_id=None,
        )
        assert child["parent_id"] == created["id"]

        await service.delete_competence(ontology["id"], created["id"], user_id=None)
        remaining = await service.list_competencies_flat(ontology["id"], user_id=None)
        assert [node["code"] for node in remaining] == ["FAM-CHILD"]

    async def test_copy_competences_between_family_ontologies(self):
        source = await self._create_ontology("competencies-family-source")
        target = await self._create_ontology("competencies-family-target")
        created = await service.create_competence(
            source["id"],
            {"code": "COPY-1", "description": "Копируемая компетенция"},
            user_id=None,
        )
        result = await service.copy_competences(
            target["id"],
            {"source_ontology_id": source["id"], "competence_ids": [created["id"]]},
            user_id=None,
        )
        assert result["copied_count"] == 1
        target_tree = await service.get_competence_structure(target["id"], user_id=None)
        assert [node["code"] for node in target_tree["tree"]] == ["COPY-1"]

    async def test_foreign_model_competence_vertex_is_not_in_tree(self):
        ontology = await self._create_ontology()
        foreign_model = await OntologyModel.objects.acreate(
            name=f"competencies-foreign-model-{uuid.uuid4().hex[:8]}"
        )
        foreign_type = await VertexType.objects.acreate(
            ontology_model=foreign_model,
            name="CourceDiscipline.vertex_types.Competence",
        )
        foreign_vertex = await Vertex.objects.acreate(
            ontology_id=ontology["id"],
            type=foreign_type,
            name="foreign-competence",
        )
        assert foreign_vertex.pk is not None
        tree = await service.get_competence_structure(ontology["id"], user_id=None)
        assert tree["tree"] == []
