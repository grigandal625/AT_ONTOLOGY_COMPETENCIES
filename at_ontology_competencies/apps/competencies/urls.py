from adrf.routers import DefaultRouter
from django.urls import include
from django.urls import path

from at_ontology_competencies.apps.competencies.views import CompetenceViewSet
from at_ontology_competencies.apps.competencies.views import OntologyModelSettingsViewSet
from at_ontology_competencies.apps.competencies.views import OntologyModelViewSet
from at_ontology_competencies.apps.competencies.views import OntologyViewSet

router = DefaultRouter()
router.register(r"ontology-models", OntologyModelViewSet, basename="ontology-models")
router.register(r"ontologies", OntologyViewSet, basename="ontologies")
router.register(
    r"ontology-model-settings",
    OntologyModelSettingsViewSet,
    basename="ontology-model-settings",
)

competence_list_view = CompetenceViewSet.as_view({"get": "alist", "post": "acreate"})
competence_copy_view = CompetenceViewSet.as_view({"post": "acopy"})
competence_detail_view = CompetenceViewSet.as_view(
    {"get": "aretrieve", "patch": "partial_aupdate", "delete": "adestroy"}
)

urlpatterns = [
    path(
        "ontologies/<uuid:ontology_pk>/competencies/",
        competence_list_view,
        name="ontology-competencies",
    ),
    path(
        "ontologies/<uuid:ontology_pk>/competencies/copy/",
        competence_copy_view,
        name="ontology-competencies-copy",
    ),
    path(
        "ontologies/<uuid:ontology_pk>/competencies/<uuid:pk>/",
        competence_detail_view,
        name="ontology-competence-detail",
    ),
    path("", include(router.urls)),
]
