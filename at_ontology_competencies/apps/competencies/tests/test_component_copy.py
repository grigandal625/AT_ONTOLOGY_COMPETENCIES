import asyncio

from asgiref.sync import async_to_sync
from at_queue.core.session import ConnectionParameters
from django.test import TransactionTestCase

from at_ontology_competencies.apps.competencies import service
from at_ontology_competencies.apps.competencies.tests.helpers import create_test_ontology
from at_ontology_competencies.apps.competencies.tests.helpers import load_test_models
from at_ontology_competencies.core.component import ATOntologyCompetencies


class ComponentCopyTest(TransactionTestCase):
    databases = {"default", "ontology", "structure"}

    def setUp(self):
        self.model = load_test_models()

    def test_copy_competences_method(self):
        source = create_test_ontology("CompCopySource")
        target = create_test_ontology("CompCopyTarget")
        competence = async_to_sync(service.create_competence)(
            source["id"], {"code": "A-1", "description": "Описание"}, None
        )

        async def scenario(component):
            result = await component.copy_competences(
                target["id"],
                {
                    "source_ontology_id": source["id"],
                    "competence_ids": [competence["id"]],
                },
            )
            assert result["copied_count"] == 1
            assert result["competencies"][0]["code"] == "A-1"

        async def runner():
            component = ATOntologyCompetencies(ConnectionParameters())
            await scenario(component)

        asyncio.run(runner())
