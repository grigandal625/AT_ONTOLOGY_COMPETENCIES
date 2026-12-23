from contextlib import contextmanager
from unittest.mock import AsyncMock
from unittest.mock import patch

from asgiref.sync import async_to_sync

from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.model_definitions import load_standard_models_if_missing
from at_ontology_structure.apps.course_structure import service as structure_service


def load_test_models():
    load_standard_models_if_missing()
    return OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")


def create_test_ontology(name="Course", *, model=None, user_id=None, is_public=True):
    if model is None:
        model = OntologyModel.objects.get(name="applied-course-discipline-types-v20_12_2026")
    return async_to_sync(structure_service.create_ontology)(
        {"name": name, "ontology_model_id": str(model.id), "is_public": is_public},
        user_id=user_id,
    )


@contextmanager
def auth_as(user_id: int, *, username: str = "test", is_superuser: bool = False):
    from at_ontology_competencies.apps.competencies import auth

    fake_component = object()
    user_data = {"id": user_id, "username": username, "is_superuser": is_superuser}
    with patch.object(auth, "get_component_from_request", return_value=fake_component), patch.object(
        auth, "verify_token_with_component", new=AsyncMock(return_value=user_id)
    ), patch.object(auth, "get_user_data_with_component", new=AsyncMock(return_value=user_data)):
        yield
