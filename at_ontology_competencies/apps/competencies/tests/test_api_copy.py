from asgiref.sync import async_to_sync
from django.test import TestCase
from rest_framework.test import APIClient

from at_ontology_competencies.apps.competencies import service
from at_ontology_competencies.apps.competencies.tests.helpers import auth_as
from at_ontology_competencies.apps.competencies.tests.helpers import create_test_ontology
from at_ontology_competencies.apps.competencies.tests.helpers import load_test_models


class CompetenceCopyAPITestCase(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        cls.model = load_test_models()

    def setUp(self):
        self.client = APIClient()
        self.source = create_test_ontology("CopyApiSource")
        self.target = create_test_ontology("CopyApiTarget")

    def _create_competence(self, ontology_id, code, description="Описание", parent_id=None, user_id=None):
        data = {"code": code, "description": description}
        if parent_id is not None:
            data["parent_id"] = parent_id
        return async_to_sync(service.create_competence)(ontology_id, data, user_id)

    def test_code_uniqueness_via_api(self):
        base = f"/api/ontologies/{self.target['id']}/competencies/"
        created = self.client.post(base, {"code": "ПК-1", "description": "Описание"}, format="json")
        assert created.status_code == 201
        duplicate = self.client.post(
            base, {"code": "пк-1", "description": "Другое описание"}, format="json"
        )
        assert duplicate.status_code == 400
        assert "code" in duplicate.json()

        another = self.client.post(
            base, {"code": "ПК-2", "description": "Описание"}, format="json"
        ).json()
        detail_url = f"{base}{another['id']}/"
        update = self.client.patch(detail_url, {"code": "пк-1"}, format="json")
        assert update.status_code == 400
        assert "code" in update.json()

    def test_copy_endpoint(self):
        a = self._create_competence(self.source["id"], "A-1", "Описание A")
        b = self._create_competence(self.source["id"], "B-2", "Описание B", parent_id=a["id"])
        response = self.client.post(
            f"/api/ontologies/{self.target['id']}/competencies/copy/",
            {
                "source_ontology_id": self.source["id"],
                "competence_ids": [a["id"], b["id"]],
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        body = response.json()
        assert body["copied_count"] == 2
        assert {item["code"] for item in body["competencies"]} == {"A-1", "B-2"}
        by_code = {item["code"]: item for item in body["competencies"]}
        assert by_code["B-2"]["parent_id"] == by_code["A-1"]["id"]

        tree = self.client.get(
            f"/api/ontologies/{self.target['id']}/competencies/"
        ).json()["tree"]
        assert [node["code"] for node in tree] == ["A-1"]
        assert [node["code"] for node in tree[0]["children"]] == ["B-2"]

        duplicate = self.client.post(
            f"/api/ontologies/{self.target['id']}/competencies/copy/",
            {
                "source_ontology_id": self.source["id"],
                "competence_ids": [a["id"]],
            },
            format="json",
        )
        assert duplicate.status_code == 400
        assert "competence_ids" in duplicate.json()

        invalid = self.client.post(
            f"/api/ontologies/{self.target['id']}/competencies/copy/",
            {"source_ontology_id": self.source["id"], "competence_ids": []},
            format="json",
        )
        assert invalid.status_code == 400
        same = self.client.post(
            f"/api/ontologies/{self.target['id']}/competencies/copy/",
            {"source_ontology_id": self.target["id"], "competence_ids": [a["id"]]},
            format="json",
        )
        assert same.status_code == 400

    def test_copy_endpoint_access_rules(self):
        personal_source = create_test_ontology("CopyApiPersonal", user_id=42, is_public=False)
        competence = self._create_competence(
            personal_source["id"], "P-1", "Private", user_id=42
        )
        url = f"/api/ontologies/{self.target['id']}/competencies/copy/"
        payload = {
            "source_ontology_id": personal_source["id"],
            "competence_ids": [competence["id"]],
        }
        assert self.client.post(url, payload, format="json").status_code == 404
        with auth_as(7):
            assert (
                self.client.post(url, payload, format="json", HTTP_AUTHORIZATION="Token tok").status_code
                == 404
            )
        with auth_as(42):
            response = self.client.post(url, payload, format="json", HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 201

        personal_target = create_test_ontology("CopyApiTargetPersonal", user_id=42, is_public=False)
        public_competence = self._create_competence(self.source["id"], "O-1")
        target_url = f"/api/ontologies/{personal_target['id']}/competencies/copy/"
        public_payload = {
            "source_ontology_id": self.source["id"],
            "competence_ids": [public_competence["id"]],
        }
        assert self.client.post(target_url, public_payload, format="json").status_code == 401
        with auth_as(7):
            assert (
                self.client.post(
                    target_url, public_payload, format="json", HTTP_AUTHORIZATION="Token tok"
                ).status_code
                == 404
            )
        with auth_as(42):
            assert (
                self.client.post(
                    target_url, public_payload, format="json", HTTP_AUTHORIZATION="Token tok"
                ).status_code
                == 201
            )
