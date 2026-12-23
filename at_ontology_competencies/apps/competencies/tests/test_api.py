from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology_competencies.apps.competencies.tests.helpers import auth_as
from at_ontology_competencies.apps.competencies.tests.helpers import create_test_ontology
from at_ontology_competencies.apps.competencies.tests.helpers import load_test_models


class CompetenceAPITestCase(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        cls.model = load_test_models()

    def setUp(self):
        self.client = APIClient()
        self.ontology = create_test_ontology("ApiCourse")

    def _create(self, code="ПК-1", description="Описание", parent_id=None):
        payload = {"code": code, "description": description}
        if parent_id is not None:
            payload["parent_id"] = parent_id
        return self.client.post(
            f"/api/ontologies/{self.ontology['id']}/competencies/", payload, format="json"
        )

    def test_models_ontologies_listing_and_detail(self):
        response = self.client.get("/api/ontology-models/?compatible=true")
        assert response.status_code == 200
        assert [item["name"] for item in response.json()] == [self.model.name]
        personal = create_test_ontology("ApiPersonal", user_id=42, is_public=False)
        response = self.client.get(f"/api/ontologies/?models={self.model.name}")
        assert response.status_code == 200
        body = response.json()
        assert [item["id"] for item in body["public"]] == [self.ontology["id"]]
        assert body["personal"] == []
        with auth_as(42):
            response = self.client.get(
                f"/api/ontologies/?models={self.model.name}", HTTP_AUTHORIZATION="Token tok"
            )
        assert [item["id"] for item in response.json()["personal"]] == [personal["id"]]
        detail = self.client.get(f"/api/ontologies/{self.ontology['id']}/")
        assert detail.status_code == 200 and detail.json()["id"] == self.ontology["id"]

    def test_competence_crud_tree_and_lifting_delete(self):
        root_response = self._create("ПК-2", "Корневая")
        assert root_response.status_code == 201, root_response.content
        root = root_response.json()
        assert set(root) == {"id", "name", "label", "code", "description", "parent_id"}
        assert root["code"] == "ПК-2" and root["label"] == "ПК-2" and root["parent_id"] is None

        child_response = self._create("ПК-3", "Дочерняя", parent_id=root["id"])
        assert child_response.status_code == 201, child_response.content
        child = child_response.json()
        assert child["parent_id"] == root["id"]

        tree_response = self.client.get(f"/api/ontologies/{self.ontology['id']}/competencies/")
        assert tree_response.status_code == 200
        body = tree_response.json()
        assert body["ontology"]["id"] == self.ontology["id"]
        assert [node["id"] for node in body["tree"]] == [root["id"]]
        assert [node["id"] for node in body["tree"][0]["children"]] == [child["id"]]

        detail_url = f"/api/ontologies/{self.ontology['id']}/competencies/{root['id']}/"
        assert self.client.get(detail_url).json()["code"] == "ПК-2"
        response = self.client.patch(detail_url, {"code": "ПК-9", "description": "Новое"}, format="json")
        assert response.status_code == 200, response.content
        assert response.json()["code"] == "ПК-9"
        assert response.json()["description"] == "Новое"
        assert response.json()["label"] == "ПК-9"
        assert response.json()["parent_id"] is None

        grandchild = self._create("ПК-4", "Внучка", parent_id=child["id"]).json()
        response = self.client.delete(
            f"/api/ontologies/{self.ontology['id']}/competencies/{child['id']}/"
        )
        assert response.status_code == 204
        tree = self.client.get(f"/api/ontologies/{self.ontology['id']}/competencies/").json()["tree"]
        assert [node["id"] for node in tree] == [root["id"]]
        assert [node["id"] for node in tree[0]["children"]] == [grandchild["id"]]
        assert tree[0]["children"][0]["parent_id"] == root["id"]

    def test_validation_and_errors(self):
        assert self._create(code=" ", description="Desc").status_code == 400
        assert self._create(code="CO1", description="").status_code == 400
        response = self._create(code="CO2", description="Desc", parent_id="00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404
        created = self._create(code="CO3", description="Desc").json()
        detail_url = f"/api/ontologies/{self.ontology['id']}/competencies/{created['id']}/"
        assert self.client.patch(detail_url, {}, format="json").status_code == 400
        assert self.client.patch(detail_url, {"code": "  "}, format="json").status_code == 400
        assert self.client.patch(detail_url, {"code": "X"}, format="json").status_code == 200
        assert self.client.put(detail_url, {"code": "Y"}, format="json").status_code == 405
        assert (
            self.client.get(
                f"/api/ontologies/{self.ontology['id']}/competencies/00000000-0000-0000-0000-000000000000/"
            ).status_code
            == 404
        )

    def test_missing_compatible_model_returns_409(self):
        no_model = Ontology.objects.create(name="NoModel")
        response = self.client.get(f"/api/ontologies/{no_model.pk}/competencies/")
        assert response.status_code == 409, response.content
        response = self.client.post(
            f"/api/ontologies/{no_model.pk}/competencies/",
            {"code": "X", "description": "Y"},
            format="json",
        )
        assert response.status_code == 409

        old_model = OntologyModel.objects.get(name="normative-types")
        old_ontology = Ontology.objects.create(name="OldModel")
        old_ontology.imports.add(old_model)
        response = self.client.get(f"/api/ontologies/{old_ontology.pk}/competencies/")
        assert response.status_code == 409

    def test_schema_endpoints(self):
        assert self.client.get("/api/schema/").status_code == 200
        assert self.client.get("/api/swagger/").status_code == 200
        assert self.client.get("/api/redoc/").status_code == 200
