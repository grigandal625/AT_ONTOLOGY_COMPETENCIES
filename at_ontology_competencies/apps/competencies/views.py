from adrf import mixins
from adrf import viewsets
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology_competencies.apps.competencies import service
from at_ontology_competencies.apps.competencies.serializers import CompetenceSerializer
from at_ontology_competencies.apps.competencies.serializers import CopyCompetencesSerializer
from at_ontology_competencies.utils.mixins import ComponentMixin
from at_ontology_structure.apps.course_structure.compatibility import default_model_settings
from at_ontology_structure.apps.course_structure.models import OntologyModelSettings
from at_ontology_structure.apps.course_structure.serializers import OntologyModelSerializer
from at_ontology_structure.apps.course_structure.serializers import OntologyModelSettingsSerializer
from at_ontology_structure.apps.course_structure.serializers import OntologySerializer


def request_user_id(request) -> int | None:
    user = request.user
    if getattr(user, "is_authenticated", False):
        return int(user.pk)
    return None


def require_superuser(request) -> None:
    user = request.user
    if not getattr(user, "is_authenticated", False):
        raise NotAuthenticated("Требуется авторизация")
    if not getattr(user, "is_superuser", False):
        raise PermissionDenied("Требуются права суперпользователя")


class OntologyModelViewSet(viewsets.GenericViewSet, mixins.ListModelMixin, ComponentMixin):
    component_name = "ATOntologyCompetencies"
    queryset = OntologyModel.objects.all().order_by("name")
    serializer_class = OntologyModelSerializer
    http_method_names = ["get", "head", "options"]

    async def alist(self, request, *args, **kwargs):
        models = [model async for model in OntologyModel.objects.all().order_by("name")]
        data = await self.get_serializer(models, many=True).adata
        if request.query_params.get("compatible") == "true":
            data = [item for item in data if item["compatible"]]
        return Response(data)

    @action(methods=["GET"], detail=True, url_path="vertex-types")
    async def vertex_types(self, request, pk=None):
        return Response(await service.get_model_vertex_type_names(pk))

    @action(methods=["GET"], detail=True, url_path="relationship-types")
    async def relationship_types(self, request, pk=None):
        return Response(await service.get_model_relationship_type_names(pk))

    @action(methods=["GET"], detail=True, url_path="properties")
    async def properties(self, request, pk=None):
        type_name = request.query_params.get("type_name")
        if not type_name:
            raise ValidationError({"type_name": "Обязательное поле"})
        return Response(await service.get_model_type_property_names(pk, type_name))


class OntologyViewSet(
    viewsets.GenericViewSet,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    ComponentMixin,
):
    component_name = "ATOntologyCompetencies"
    queryset = Ontology.objects.all()
    serializer_class = OntologySerializer
    http_method_names = ["get", "head", "options"]

    async def alist(self, request, *args, **kwargs):
        raw_values = request.query_params.getlist("models")
        model_names = [
            name.strip()
            for raw_value in raw_values
            for name in raw_value.split(",")
            if name.strip()
        ] or None
        data = await service.list_ontologies_data(request_user_id(request), model_names=model_names)
        return Response(data)

    async def aretrieve(self, request, pk=None):
        data = await service.get_ontology_detail(str(pk), request_user_id(request))
        return Response(data)


class CompetenceViewSet(viewsets.ModelViewSet, ComponentMixin):
    component_name = "ATOntologyCompetencies"
    queryset = Vertex.objects.all()
    serializer_class = CompetenceSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["ontology_id"] = str(self.kwargs.get("ontology_pk"))
        return context

    async def aget_queryset(self):
        return await service.get_competence_queryset(
            str(self.kwargs.get("ontology_pk")),
            request_user_id(self.request),
            check_access=False,
        )

    async def alist(self, request, *args, **kwargs):
        data = await service.get_competence_structure(
            str(self.kwargs.get("ontology_pk")),
            request_user_id(request),
        )
        return Response(data)

    async def aretrieve(self, request, pk=None, ontology_pk=None):
        data = await service.get_competence(
            str(self.kwargs.get("ontology_pk")),
            str(pk),
            request_user_id(request),
        )
        return Response(data)

    async def perform_adestroy(self, instance):
        await service.delete_competence(
            str(self.kwargs.get("ontology_pk")),
            str(instance.pk),
            request_user_id(self.request),
        )

    async def acopy(self, request, ontology_pk=None, **kwargs):
        serializer = CopyCompetencesSerializer(data=request.data)
        await serializer.ais_valid(raise_exception=True)
        result = await service.copy_competences(
            str(ontology_pk),
            serializer.validated_data,
            request_user_id(request),
        )
        return Response(result, status=status.HTTP_201_CREATED)


class OntologyModelSettingsViewSet(viewsets.ModelViewSet, ComponentMixin):
    component_name = "ATOntologyCompetencies"
    queryset = OntologyModelSettings.objects.all().order_by("ontology_model_name")
    serializer_class = OntologyModelSettingsSerializer

    async def alist(self, request, *args, **kwargs):
        settings = [
            item async for item in OntologyModelSettings.objects.all().order_by(
                "ontology_model_name"
            )
        ]
        data = await self.get_serializer(settings, many=True).adata
        return Response(data)

    async def perform_acreate(self, serializer):
        require_superuser(self.request)
        await serializer.asave()

    async def perform_aupdate(self, serializer):
        require_superuser(self.request)
        await serializer.asave()

    async def perform_adestroy(self, instance):
        require_superuser(self.request)
        await instance.adelete()

    @action(methods=["GET"], detail=False, url_path="defaults")
    async def defaults(self, request):
        return Response(default_model_settings())
