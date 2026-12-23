from unittest.mock import AsyncMock
from unittest.mock import patch

from django.test import TestCase
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient

from at_ontology_competencies.apps.competencies.tests.helpers import auth_as
from at_ontology_competencies.apps.competencies.tests.helpers import create_test_ontology
from at_ontology_competencies.apps.competencies.tests.helpers import load_test_models
from at_ontology_structure.apps.course_structure.exceptions import ServiceUnavailable


class CompetenceAPIAuthTest(TestCase):
    databases = {"default", "ontology", "structure"}

    @classmethod
    def setUpTestData(cls):
        cls.model = load_test_models()

    def setUp(self):
        self.client = APIClient()
        self.public = create_test_ontology("AuthPublic")
        self.personal = create_test_ontology("AuthPersonal", user_id=42, is_public=False)

    def test_invalid_token_401_and_unavailable_503(self):
        with patch(
            "at_ontology_competencies.apps.competencies.auth.get_component_from_request",
            return_value=object(),
        ), patch(
            "at_ontology_competencies.apps.competencies.auth.verify_token_with_component",
            new=AsyncMock(side_effect=AuthenticationFailed("bad")),
        ):
            response = self.client.get("/api/ontologies/", HTTP_AUTHORIZATION="Token bad")
        assert response.status_code == 401
        with patch(
            "at_ontology_competencies.apps.competencies.auth.get_component_from_request",
            return_value=object(),
        ), patch(
            "at_ontology_competencies.apps.competencies.auth.verify_token_with_component",
            new=AsyncMock(side_effect=ServiceUnavailable("down")),
        ):
            response = self.client.get("/api/ontologies/", HTTP_AUTHORIZATION="Token tok")
        assert response.status_code == 503

    def test_personal_ontology_access_matrix(self):
        base = f"/api/ontologies/{self.personal['id']}/competencies/"
        assert self.client.get(base).status_code == 404
        assert self.client.post(base, {"code": "P-1", "description": "D"}, format="json").status_code == 401
        with auth_as(7):
            assert self.client.get(base, HTTP_AUTHORIZATION="Token tok").status_code == 404
            assert (
                self.client.post(
                    base,
                    {"code": "P-1", "description": "D"},
                    format="json",
                    HTTP_AUTHORIZATION="Token tok",
                ).status_code
                == 404
            )
            assert (
                self.client.get(
                    f"/api/ontologies/{self.personal['id']}/", HTTP_AUTHORIZATION="Token tok"
                ).status_code
                == 404
            )
        with auth_as(42):
            response = self.client.post(
                base,
                {"code": "P-1", "description": "D"},
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
            assert response.status_code == 201
            created_id = response.json()["id"]
            detail_url = f"{base}{created_id}/"
            assert self.client.get(base, HTTP_AUTHORIZATION="Token tok").status_code == 200
            assert self.client.patch(detail_url, {"description": "D2"}, format="json").status_code == 401
            response = self.client.patch(
                detail_url,
                {"description": "D2"},
                format="json",
                HTTP_AUTHORIZATION="Token tok",
            )
            assert response.status_code == 200
            assert (
                self.client.delete(detail_url, HTTP_AUTHORIZATION="Token tok").status_code == 204
            )

    def test_public_ontology_accessible_anonymously(self):
        base = f"/api/ontologies/{self.public['id']}/competencies/"
        response = self.client.post(base, {"code": "O-1", "description": "D"}, format="json")
        assert response.status_code == 201
        created = response.json()
        detail_url = f"{base}{created['id']}/"
        response = self.client.patch(detail_url, {"code": "O-2"}, format="json")
        assert response.status_code == 200 and response.json()["code"] == "O-2"
        assert self.client.delete(detail_url).status_code == 204
