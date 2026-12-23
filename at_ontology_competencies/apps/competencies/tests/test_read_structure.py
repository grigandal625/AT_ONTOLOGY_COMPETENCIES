import os
from unittest.mock import patch

from django.test import TestCase
from rest_framework.exceptions import NotFound

from at_ontology.model_definitions import load_standard_models_if_missing
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology_structure.apps.course_structure import service as structure_service
from at_ontology_competencies.apps.competencies import service


class ReadStructureServiceTest(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        load_standard_models_if_missing()
        cls.model = OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")

    async def test_list_models_data_reports_compatibility(self):
        data = {m["name"]: m for m in await service.list_models_data()}
        assert data["applied-course-discipline-types-v20_12_2026"]["compatible"] is True
        assert data["normative-types"]["compatible"] is False

    async def test_list_ontologies_public_personal_and_default_models(self):
        public = await structure_service.create_ontology(
            {"name": "Public", "ontology_model_id": str(self.model.id), "is_public": True}, user_id=None
        )
        personal = await structure_service.create_ontology(
            {"name": "Personal", "ontology_model_id": str(self.model.id), "is_public": False}, user_id=42
        )
        result = await service.list_ontologies_data(None, model_names=[self.model.name])
        assert [o["id"] for o in result["public"]] == [public["id"]]
        assert result["personal"] == []
        with_auth = await service.list_ontologies_data(42, model_names=[self.model.name])
        assert [o["id"] for o in with_auth["personal"]] == [personal["id"]]
        with patch.dict(os.environ, {"AT_ONTOLOGY_COMPETENCIES_DEFAULT_MODELS": self.model.name}):
            default_result = await service.list_ontologies_data(None)
        assert [o["id"] for o in default_result["public"]] == [public["id"]]

    async def test_detail_and_access_rules(self):
        open_ontology = await structure_service.create_ontology(
            {"name": "Open", "ontology_model_id": str(self.model.id), "is_public": True}, user_id=None
        )
        secret = await structure_service.create_ontology(
            {"name": "Secret", "ontology_model_id": str(self.model.id), "is_public": False}, user_id=42
        )
        detail = await service.get_ontology_detail(open_ontology["id"], None)
        assert detail["id"] == open_ontology["id"]
        with self.assertRaises(NotFound):
            await service.get_ontology_detail(secret["id"], None)
        with self.assertRaises(NotFound):
            await service.get_ontology_detail(secret["id"], 7)
        own_detail = await service.get_ontology_detail(secret["id"], 42)
        assert own_detail["id"] == secret["id"]
