from at_queue.core.at_component import ATComponent
from at_queue.utils.decorators import component_method

from at_ontology_competencies.apps.competencies import service
from at_ontology_structure.apps.course_structure.auth import verify_token_with_component


class ATOntologyCompetencies(ATComponent):
    async def _resolve_user_id(self, auth_token: str | None) -> int | None:
        if not auth_token:
            return None
        return await verify_token_with_component(self, auth_token)

    @component_method
    async def list_ontology_models(self, auth_token: str = None) -> list[dict]:
        await self._resolve_user_id(auth_token)
        return await service.list_models_data()

    @component_method
    async def list_ontologies(self, model_names: list[str] = None, auth_token: str = None) -> dict:
        user_id = await self._resolve_user_id(auth_token)
        return await service.list_ontologies_data(user_id, model_names=model_names)

    @component_method
    async def get_competence_structure(self, ontology_id: str, auth_token: str = None) -> list[dict]:
        user_id = await self._resolve_user_id(auth_token)
        data = await service.get_competence_structure(ontology_id, user_id)
        return data["tree"]

    @component_method
    async def get_competences(self, ontology_id: str, auth_token: str = None) -> list[dict]:
        user_id = await self._resolve_user_id(auth_token)
        return await service.list_competencies_flat(ontology_id, user_id)

    @component_method
    async def get_competence(
        self, ontology_id: str, competence_id: str, auth_token: str = None
    ) -> dict:
        user_id = await self._resolve_user_id(auth_token)
        return await service.get_competence(ontology_id, competence_id, user_id)

    @component_method
    async def create_competence(
        self, ontology_id: str, data: dict, auth_token: str = None
    ) -> dict:
        user_id = await self._resolve_user_id(auth_token)
        return await service.create_competence(ontology_id, data, user_id)

    @component_method
    async def update_competence(
        self,
        ontology_id: str,
        competence_id: str,
        data: dict,
        auth_token: str = None,
    ) -> dict:
        user_id = await self._resolve_user_id(auth_token)
        return await service.update_competence(ontology_id, competence_id, data, user_id)

    @component_method
    async def delete_competence(
        self, ontology_id: str, competence_id: str, auth_token: str = None
    ) -> None:
        user_id = await self._resolve_user_id(auth_token)
        await service.delete_competence(ontology_id, competence_id, user_id)

    @component_method
    async def copy_competences(
        self, ontology_id: str, data: dict, auth_token: str = None
    ) -> dict:
        user_id = await self._resolve_user_id(auth_token)
        return await service.copy_competences(ontology_id, data, user_id)
