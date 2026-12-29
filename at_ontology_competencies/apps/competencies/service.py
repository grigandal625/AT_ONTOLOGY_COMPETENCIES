import os
import uuid

from django.db import IntegrityError
from rest_framework.exceptions import NotAuthenticated
from rest_framework.exceptions import NotFound
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Ontology
from at_ontology.apps.ontology.models import Relationship
from at_ontology.apps.ontology.models import Vertex
from at_ontology.apps.ontology.models import VertexPropertyAssignment
from at_ontology.apps.ontology_model.family import (
    find_relationship_type_in_family,
)
from at_ontology.apps.ontology_model.family import find_vertex_type_in_family
from at_ontology.apps.ontology_model.models import OntologyModel
from at_ontology.apps.ontology_model.models import RelationshipType
from at_ontology.apps.ontology_model.models import VertexType
from at_ontology.apps.ontology_model.models import VertexTypePropertyDefinition
from at_ontology_structure.apps.course_structure import service as structure_service
from at_ontology_structure.apps.course_structure.compatibility import find_course_model_for_ontology
from at_ontology_structure.apps.course_structure.compatibility import get_compatible_models
from at_ontology_structure.apps.course_structure.compatibility import get_effective_settings
from at_ontology_structure.apps.course_structure.exceptions import Conflict


def _default_model_names() -> list[str]:
    env_names = [
        name.strip()
        for name in os.getenv("AT_ONTOLOGY_COMPETENCIES_DEFAULT_MODELS", "").split(",")
        if name.strip()
    ]
    return env_names


async def list_models_data() -> list[dict]:
    return await structure_service.list_models_data()


async def list_ontologies_data(user_id: int | None, model_names: list[str] | None = None) -> dict:
    if not model_names:
        env_names = _default_model_names()
        if env_names:
            model_names = env_names
        else:
            compatible_models = await get_compatible_models()
            model_names = [ontology_model.name for ontology_model in compatible_models]
    return await structure_service.list_ontologies_data(user_id, model_names=model_names)


async def get_ontology_detail(ontology_id: str, user_id: int | None) -> dict:
    return await structure_service.get_ontology_detail(ontology_id, user_id)


async def get_model_vertex_type_names(ontology_model_id) -> list[str]:
    return await structure_service.get_model_vertex_type_names(ontology_model_id)


async def get_model_relationship_type_names(ontology_model_id) -> list[str]:
    return await structure_service.get_model_relationship_type_names(ontology_model_id)


async def get_model_type_property_names(ontology_model_id, type_name: str) -> list[str]:
    return await structure_service.get_model_type_property_names(ontology_model_id, type_name)


def _parse_uuid_or_not_found(value, message: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise NotFound(message) from exc


def _parse_uuid_field(value, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError({field: "Некорректный идентификатор"}) from exc


async def _get_ontology_or_404(ontology_id) -> Ontology:
    looked_up_id = _parse_uuid_or_not_found(ontology_id, "Онтология не найдена")
    ontology = await Ontology.objects.filter(pk=looked_up_id).afirst()
    if ontology is None:
        raise NotFound("Онтология не найдена")
    return ontology


def _check_read_access(ontology: Ontology, user_id: int | None) -> None:
    if ontology.user_id is not None and ontology.user_id != user_id:
        raise NotFound("Онтология не найдена")


def _check_write_access(ontology: Ontology, user_id: int | None) -> None:
    if ontology.user_id is None:
        return
    if user_id is None:
        raise NotAuthenticated("Требуется авторизация")
    _check_read_access(ontology, user_id)


async def _get_course_model(ontology: Ontology) -> OntologyModel:
    ontology_model = await find_course_model_for_ontology(ontology)
    if ontology_model is None:
        raise Conflict("Для онтологии не найдена совместимая модель")
    return ontology_model


async def _find_property_definition(type_obj: VertexType, field_name: str):
    visited = set()
    current = type_obj
    while current is not None and current.pk not in visited:
        visited.add(current.pk)
        definition = await VertexTypePropertyDefinition.objects.filter(
            vertex_type_id=current.pk, name=field_name
        ).afirst()
        if definition is not None:
            return definition
        if current.derived_from_id is None:
            break
        current = await VertexType.objects.filter(pk=current.derived_from_id).afirst()
    return None


async def _resolve_competence_types(ontology_model: OntologyModel, settings: dict):
    competence_type_name = settings["competence_type_name"]
    competence_type = await find_vertex_type_in_family(
        ontology_model.id, competence_type_name
    )
    if competence_type is None:
        raise Conflict(
            "В модели онтологии или её импортах отсутствует тип вершины "
            f"компетенции: {competence_type_name}"
        )

    code_field_name = settings["competence_code_field_name"]
    code_definition = await _find_property_definition(competence_type, code_field_name)
    if code_definition is None:
        raise Conflict(
            f"Свойство кода компетенции «{code_field_name}» не настроено для типа {competence_type_name}"
        )

    description_field_name = settings["competence_description_field_name"]
    description_definition = await _find_property_definition(competence_type, description_field_name)
    if description_definition is None:
        raise Conflict(
            "Свойство описания компетенции "
            f"«{description_field_name}» не настроено для типа {competence_type_name}"
        )

    hierarchy_type_name = settings["competence_hierarchy_relationship_type_name"]
    hierarchy_type = await find_relationship_type_in_family(
        ontology_model.id, hierarchy_type_name
    )
    if hierarchy_type is None:
        raise Conflict(
            "В модели онтологии или её импортах отсутствует тип иерархической "
            f"связи компетенций: {hierarchy_type_name}"
        )
    return competence_type, code_definition, description_definition, hierarchy_type


def _normalize_field_value(value, field_name: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        raw_value = value.get(field_name)
        if isinstance(raw_value, str):
            return raw_value
    return ""


async def _load_field_values(vertices, code_definition, description_definition) -> dict:
    vertex_ids = [vertex.pk for vertex in vertices]
    if not vertex_ids:
        return {}
    definition_meta = {
        code_definition.pk: ("code", code_definition.name),
        description_definition.pk: ("description", description_definition.name),
    }
    values = {}
    async for assignment in VertexPropertyAssignment.objects.filter(
        vertex_id__in=vertex_ids,
        definition_id__in=set(definition_meta),
    ).order_by("id"):
        slot, field_name = definition_meta[assignment.definition_id]
        key = (assignment.vertex_id, slot)
        if key in values:
            continue
        values[key] = _normalize_field_value(assignment.value, field_name)
    return values


def _sort_key(vertex: Vertex, values: dict) -> tuple:
    code = values.get((vertex.pk, "code"), "")
    return (code.lower(), (vertex.name or "").lower(), str(vertex.pk))


async def _set_field_value(vertex: Vertex, definition, value: str) -> None:
    assignment = (
        await VertexPropertyAssignment.objects.filter(vertex=vertex, definition=definition)
        .order_by("id")
        .afirst()
    )
    if assignment is None:
        await VertexPropertyAssignment.objects.acreate(vertex=vertex, definition=definition, value=value)
    else:
        assignment.value = value
        await assignment.asave(update_fields=["value"])


async def _get_competence_vertex(ontology: Ontology, competence_type: VertexType, competence_id) -> Vertex:
    looked_up_id = _parse_uuid_or_not_found(competence_id, "Компетенция не найдена")
    vertex = (
        await Vertex.objects.filter(pk=looked_up_id, ontology=ontology, type=competence_type)
        .select_related("type", "type__ontology_model", "ontology")
        .afirst()
    )
    if vertex is None:
        raise NotFound("Компетенция не найдена")
    return vertex


async def _load_competence_snapshot(ontology: Ontology, ontology_model: OntologyModel):
    settings = await get_effective_settings(ontology_model.name)
    (
        competence_type,
        code_definition,
        description_definition,
        hierarchy_type,
    ) = await _resolve_competence_types(ontology_model, settings)
    vertices = [
        vertex
        async for vertex in Vertex.objects.filter(
            ontology=ontology, type=competence_type
        ).select_related("type")
    ]
    vertices_by_id = {vertex.pk: vertex for vertex in vertices}
    values = await _load_field_values(vertices, code_definition, description_definition)
    relationships = [
        pair
        async for pair in Relationship.objects.filter(
            ontology=ontology,
            type=hierarchy_type,
            source_id__in=vertices_by_id.keys(),
            target_id__in=vertices_by_id.keys(),
        ).values_list("source_id", "target_id")
    ]
    parents_by_child = {vertex_id: [] for vertex_id in vertices_by_id}
    for source_id, target_id in relationships:
        parents_by_child[target_id].append(source_id)
    chosen_parent = {}
    for child_id, parent_ids in parents_by_child.items():
        unique_parent_ids = sorted(
            set(parent_ids), key=lambda parent_id: _sort_key(vertices_by_id[parent_id], values)
        )
        if unique_parent_ids:
            chosen_parent[child_id] = unique_parent_ids[0]
    return {
        "settings": settings,
        "competence_type": competence_type,
        "code_definition": code_definition,
        "description_definition": description_definition,
        "hierarchy_type": hierarchy_type,
        "vertices": vertices_by_id,
        "values": values,
        "chosen_parent": chosen_parent,
    }


def _node_dict(vertex: Vertex, values: dict, parent_id=None, children=None) -> dict:
    node = {
        "id": str(vertex.pk),
        "name": vertex.name,
        "label": vertex.label,
        "code": values.get((vertex.pk, "code"), ""),
        "description": values.get((vertex.pk, "description"), ""),
        "parent_id": str(parent_id) if parent_id is not None else None,
    }
    if children is not None:
        node["children"] = children
    return node


async def _parent_for_vertex(
    ontology: Ontology,
    vertex: Vertex,
    hierarchy_type: RelationshipType,
    code_definition,
    description_definition,
) -> Vertex | None:
    relationships = [
        relationship
        async for relationship in Relationship.objects.filter(
            ontology=ontology, type=hierarchy_type, target=vertex
        ).select_related("source")
    ]
    if not relationships:
        return None
    source_ids = {relationship.source_id for relationship in relationships}
    sources = [
        source
        async for source in Vertex.objects.filter(pk__in=source_ids).select_related("type")
    ]
    sources_by_id = {source.pk: source for source in sources}
    values = await _load_field_values(sources, code_definition, description_definition)
    candidates = [sources_by_id[relationship.source_id] for relationship in relationships]
    return sorted(candidates, key=lambda source: _sort_key(source, values))[0]


def _validate_competence_payload(payload, *, partial: bool) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError({"detail": "Некорректные данные компетенции"})
    if partial and not payload:
        raise ValidationError({"detail": "Не переданы поля для изменения"})
    errors = {}
    cleaned = {}
    if not partial or "code" in payload:
        code = payload.get("code")
        if not isinstance(code, str) or not code.strip():
            errors["code"] = "Обязательное поле"
        else:
            cleaned["code"] = code.strip()
    if not partial or "description" in payload:
        description = payload.get("description")
        if not isinstance(description, str) or not description.strip():
            errors["description"] = "Обязательное поле"
        else:
            cleaned["description"] = description.strip()
    if errors:
        raise ValidationError(errors)
    return cleaned


async def _generate_competence_name(ontology: Ontology) -> str:
    for _ in range(5):
        name = f"competence_{uuid.uuid4().hex[:8]}"
        if not await Vertex.objects.filter(ontology=ontology, name=name).aexists():
            return name
    raise Conflict("Не удалось сгенерировать уникальное имя компетенции")


def _normalize_code_key(code: str) -> str:
    return code.strip().casefold()


async def _ensure_code_unique(
    ontology: Ontology,
    ontology_model: OntologyModel,
    code: str,
    exclude_competence_id=None,
) -> None:
    snapshot = await _load_competence_snapshot(ontology, ontology_model)
    key = _normalize_code_key(code)
    exclude = str(exclude_competence_id) if exclude_competence_id is not None else None
    for vertex_id in snapshot["vertices"]:
        if exclude is not None and str(vertex_id) == exclude:
            continue
        existing_code = snapshot["values"].get((vertex_id, "code"), "")
        if existing_code.strip() and _normalize_code_key(existing_code) == key:
            raise ValidationError({"code": "Компетенция с таким кодом уже существует в онтологии"})


async def _create_hierarchy_relationship(
    ontology: Ontology, hierarchy_type: RelationshipType, parent_id, child_id
) -> Relationship:
    last_error = None
    for _ in range(5):
        name = f"competence_hierarchy_{uuid.uuid4().hex[:8]}"
        if await Relationship.objects.filter(ontology=ontology, name=name).aexists():
            continue
        try:
            return await Relationship.objects.acreate(
                name=name,
                ontology=ontology,
                type=hierarchy_type,
                source_id=parent_id,
                target_id=child_id,
            )
        except IntegrityError as exc:
            last_error = exc
    raise Conflict("Не удалось создать связь иерархии компетенций") from last_error


async def get_competence_structure(ontology_id: str, user_id: int | None) -> dict:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_read_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    snapshot = await _load_competence_snapshot(ontology, ontology_model)
    vertices = snapshot["vertices"]
    values = snapshot["values"]
    chosen_parent = snapshot["chosen_parent"]

    children_by_parent = {vertex_id: [] for vertex_id in vertices}
    for child_id, parent_id in chosen_parent.items():
        children_by_parent[parent_id].append(child_id)

    visited = set()

    def build(vertex_id, parent_id):
        visited.add(vertex_id)
        child_ids = sorted(
            (child_id for child_id in children_by_parent[vertex_id] if child_id not in visited),
            key=lambda child_id: _sort_key(vertices[child_id], values),
        )
        children = [build(child_id, vertex_id) for child_id in child_ids]
        return _node_dict(vertices[vertex_id], values, parent_id=parent_id, children=children)

    root_ids = sorted(
        (vertex_id for vertex_id in vertices if vertex_id not in chosen_parent),
        key=lambda vertex_id: _sort_key(vertices[vertex_id], values),
    )
    roots = [build(vertex_id, None) for vertex_id in root_ids]
    for vertex_id in sorted(vertices, key=lambda vid: _sort_key(vertices[vid], values)):
        if vertex_id not in visited:
            roots.append(build(vertex_id, None))

    return {
        "ontology": {
            "id": str(ontology.id),
            "name": ontology.name,
            "label": ontology.label,
            "description": ontology.description,
            "user_id": ontology.user_id,
        },
        "tree": roots,
    }


async def list_competencies_flat(ontology_id: str, user_id: int | None) -> list[dict]:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_read_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    snapshot = await _load_competence_snapshot(ontology, ontology_model)
    vertices = snapshot["vertices"]
    values = snapshot["values"]
    chosen_parent = snapshot["chosen_parent"]
    return [
        _node_dict(vertices[vertex_id], values, parent_id=chosen_parent.get(vertex_id))
        for vertex_id in sorted(vertices, key=lambda vid: _sort_key(vertices[vid], values))
    ]


async def get_competence(ontology_id: str, competence_id: str, user_id: int | None) -> dict:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_read_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    settings = await get_effective_settings(ontology_model.name)
    competence_type, code_definition, description_definition, hierarchy_type = (
        await _resolve_competence_types(ontology_model, settings)
    )
    vertex = await _get_competence_vertex(ontology, competence_type, competence_id)
    values = await _load_field_values([vertex], code_definition, description_definition)
    parent = await _parent_for_vertex(
        ontology, vertex, hierarchy_type, code_definition, description_definition
    )
    return _node_dict(vertex, values, parent_id=parent.pk if parent is not None else None)


async def create_competence(ontology_id: str, data: dict, user_id: int | None) -> dict:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_write_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    settings = await get_effective_settings(ontology_model.name)
    competence_type, code_definition, description_definition, hierarchy_type = (
        await _resolve_competence_types(ontology_model, settings)
    )
    cleaned = _validate_competence_payload(data, partial=False)
    await _ensure_code_unique(ontology, ontology_model, cleaned["code"])

    parent = None
    parent_id = (data or {}).get("parent_id")
    if parent_id is not None:
        parent = await _get_competence_vertex(ontology, competence_type, parent_id)

    name = await _generate_competence_name(ontology)
    vertex = None
    try:
        vertex = await Vertex.objects.acreate(
            ontology=ontology,
            type=competence_type,
            name=name,
            label=cleaned["code"],
        )
        await _set_field_value(vertex, code_definition, cleaned["code"])
        await _set_field_value(vertex, description_definition, cleaned["description"])
        if parent is not None:
            await _create_hierarchy_relationship(ontology, hierarchy_type, parent.pk, vertex.pk)
    except IntegrityError as exc:
        if vertex is not None:
            await vertex.adelete()
        raise ValidationError({"name": "Компетенция с таким именем уже существует в онтологии"}) from exc
    except Exception:
        if vertex is not None:
            await vertex.adelete()
        raise

    values = {
        (vertex.pk, "code"): cleaned["code"],
        (vertex.pk, "description"): cleaned["description"],
    }
    return _node_dict(vertex, values, parent_id=parent.pk if parent is not None else None)


async def update_competence(ontology_id: str, competence_id: str, data: dict, user_id: int | None) -> dict:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_write_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    settings = await get_effective_settings(ontology_model.name)
    competence_type, code_definition, description_definition, hierarchy_type = (
        await _resolve_competence_types(ontology_model, settings)
    )
    vertex = await _get_competence_vertex(ontology, competence_type, competence_id)
    cleaned = _validate_competence_payload(data, partial=True)
    if "code" in cleaned:
        await _ensure_code_unique(
            ontology, ontology_model, cleaned["code"], exclude_competence_id=vertex.pk
        )

    if "code" in cleaned:
        await _set_field_value(vertex, code_definition, cleaned["code"])
        vertex.label = cleaned["code"]
        await vertex.asave(update_fields=["label"])
    if "description" in cleaned:
        await _set_field_value(vertex, description_definition, cleaned["description"])

    values = await _load_field_values([vertex], code_definition, description_definition)
    parent = await _parent_for_vertex(
        ontology, vertex, hierarchy_type, code_definition, description_definition
    )
    return _node_dict(vertex, values, parent_id=parent.pk if parent is not None else None)


async def delete_competence(ontology_id: str, competence_id: str, user_id: int | None) -> None:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_write_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    snapshot = await _load_competence_snapshot(ontology, ontology_model)
    vertices = snapshot["vertices"]
    chosen_parent = snapshot["chosen_parent"]
    hierarchy_type = snapshot["hierarchy_type"]

    looked_up_id = _parse_uuid_or_not_found(competence_id, "Компетенция не найдена")
    vertex = vertices.get(looked_up_id)
    if vertex is None:
        raise NotFound("Компетенция не найдена")

    parent_id = chosen_parent.get(vertex.pk)
    if parent_id == vertex.pk:
        parent_id = None

    child_ids = set()
    async for target_id in Relationship.objects.filter(
        ontology=ontology, type=hierarchy_type, source=vertex
    ).values_list("target_id", flat=True):
        if target_id in vertices and target_id != vertex.pk:
            child_ids.add(target_id)

    created_relationships = []
    try:
        for child_id in sorted(child_ids, key=lambda cid: _sort_key(vertices[cid], snapshot["values"])):
            if parent_id is not None:
                exists = await Relationship.objects.filter(
                    ontology=ontology,
                    type=hierarchy_type,
                    source_id=parent_id,
                    target_id=child_id,
                ).aexists()
                if not exists:
                    created_relationships.append(
                        await _create_hierarchy_relationship(
                            ontology, hierarchy_type, parent_id, child_id
                        )
                    )
        await vertex.adelete()
    except Exception:
        for relationship in created_relationships:
            await relationship.adelete()
        raise


async def copy_competences(ontology_id: str, payload: dict, user_id: int | None) -> dict:
    ontology = await _get_ontology_or_404(ontology_id)
    _check_write_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    payload = payload if isinstance(payload, dict) else {}

    source_raw = payload.get("source_ontology_id")
    if not source_raw:
        raise ValidationError({"source_ontology_id": "Обязательное поле"})
    source_uuid = _parse_uuid_field(source_raw, "source_ontology_id")
    source = await _get_ontology_or_404(str(source_uuid))
    if source.pk == ontology.pk:
        raise ValidationError(
            {"source_ontology_id": "Нельзя копировать компетенции из той же онтологии"}
        )
    _check_read_access(source, user_id)

    raw_ids = payload.get("competence_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ValidationError({"competence_ids": "Выберите компетенции для копирования"})
    selected_ids = []
    seen_ids = set()
    for raw_id in raw_ids:
        parsed_id = _parse_uuid_field(raw_id, "competence_ids")
        if parsed_id not in seen_ids:
            seen_ids.add(parsed_id)
            selected_ids.append(parsed_id)

    source_model = await _get_course_model(source)
    source_snapshot = await _load_competence_snapshot(source, source_model)
    source_vertices = source_snapshot["vertices"]
    source_values = source_snapshot["values"]
    source_parents = source_snapshot["chosen_parent"]
    for selected_id in selected_ids:
        if selected_id not in source_vertices:
            raise NotFound("Компетенция не найдена")

    target_snapshot = await _load_competence_snapshot(ontology, ontology_model)
    target_vertices = target_snapshot["vertices"]
    target_values = target_snapshot["values"]
    existing_by_key = {}
    for vertex_id in sorted(
        target_vertices, key=lambda item: _sort_key(target_vertices[item], target_values)
    ):
        existing_code = target_values.get((vertex_id, "code"), "")
        key = _normalize_code_key(existing_code)
        if key and key not in existing_by_key:
            existing_by_key[key] = target_vertices[vertex_id]

    selected_codes = set()
    for selected_id in selected_ids:
        code = source_values.get((selected_id, "code"), "")
        key = _normalize_code_key(code)
        if not key:
            raise ValidationError(
                {"competence_ids": "У выбранной компетенции отсутствует код"}
            )
        existing_vertex = existing_by_key.get(key)
        if existing_vertex is not None:
            existing_code = target_values.get((existing_vertex.pk, "code"), code)
            raise ValidationError(
                {
                    "competence_ids": (
                        f"Компетенция с кодом «{existing_code}» уже существует "
                        "в целевой онтологии"
                    )
                }
            )
        if key in selected_codes:
            raise ValidationError(
                {"competence_ids": f"Выбраны компетенции с повторяющимся кодом «{code}»"}
            )
        selected_codes.add(key)

    closure = set(selected_ids)
    for selected_id in list(selected_ids):
        parent_id = source_parents.get(selected_id)
        visited = {selected_id}
        while parent_id is not None and parent_id not in visited:
            visited.add(parent_id)
            if parent_id not in source_vertices:
                break
            closure.add(parent_id)
            parent_id = source_parents.get(parent_id)

    closure_codes = {}
    for source_id in closure:
        code = source_values.get((source_id, "code"), "")
        key = _normalize_code_key(code)
        if not key:
            raise ValidationError(
                {"competence_ids": "У родительской компетенции отсутствует код"}
            )
        closure_codes[source_id] = key

    target_by_source = {}
    for source_id in closure:
        existing_vertex = existing_by_key.get(closure_codes[source_id])
        if existing_vertex is not None:
            target_by_source[source_id] = existing_vertex
    new_source_ids = closure - set(target_by_source)

    ordered_new_ids = []
    visit_state = {}

    def visit(source_id):
        if source_id in target_by_source:
            return
        state = visit_state.get(source_id)
        if state in (1, 2):
            return
        visit_state[source_id] = 1
        parent_id = source_parents.get(source_id)
        if parent_id in new_source_ids:
            visit(parent_id)
        visit_state[source_id] = 2
        ordered_new_ids.append(source_id)

    for source_id in sorted(
        new_source_ids, key=lambda item: _sort_key(source_vertices[item], source_values)
    ):
        visit(source_id)

    target_type = target_snapshot["competence_type"]
    target_code_definition = target_snapshot["code_definition"]
    target_description_definition = target_snapshot["description_definition"]
    target_hierarchy_type = target_snapshot["hierarchy_type"]

    links_created = []
    created_vertices = []
    result_nodes = []

    async def ensure_hierarchy_link(
        parent_vertex: Vertex | None,
        child_vertex: Vertex | None,
        *,
        child_is_new: bool,
    ) -> None:
        if parent_vertex is None or child_vertex is None or parent_vertex.pk == child_vertex.pk:
            return
        exists = await Relationship.objects.filter(
            ontology=ontology,
            type=target_hierarchy_type,
            source_id=parent_vertex.pk,
            target_id=child_vertex.pk,
        ).aexists()
        if exists:
            return
        if not child_is_new:
            has_parent = await Relationship.objects.filter(
                ontology=ontology,
                type=target_hierarchy_type,
                target_id=child_vertex.pk,
            ).aexists()
            if has_parent:
                return
        await _create_hierarchy_relationship(
            ontology, target_hierarchy_type, parent_vertex.pk, child_vertex.pk
        )
        links_created.append(
            {"parent_id": str(parent_vertex.pk), "child_id": str(child_vertex.pk)}
        )

    try:
        for source_id in ordered_new_ids:
            code = source_values.get((source_id, "code"), "")
            description = source_values.get((source_id, "description"), "")
            name = await _generate_competence_name(ontology)
            vertex = await Vertex.objects.acreate(
                ontology=ontology,
                type=target_type,
                name=name,
                label=code,
            )
            created_vertices.append(vertex)
            await _set_field_value(vertex, target_code_definition, code)
            await _set_field_value(vertex, target_description_definition, description)
            target_by_source[source_id] = vertex
            parent_source_id = source_parents.get(source_id)
            parent_vertex = (
                target_by_source.get(parent_source_id)
                if parent_source_id in closure
                else None
            )
            if parent_vertex is not None:
                await ensure_hierarchy_link(parent_vertex, vertex, child_is_new=True)
            result_nodes.append(
                _node_dict(
                    vertex,
                    {
                        (vertex.pk, "code"): code,
                        (vertex.pk, "description"): description,
                    },
                    parent_id=parent_vertex.pk if parent_vertex is not None else None,
                )
            )

        for child_source_id in sorted(
            closure,
            key=lambda item: _sort_key(source_vertices[item], source_values),
        ):
            if child_source_id in new_source_ids:
                continue
            child_vertex = target_by_source.get(child_source_id)
            parent_source_id = source_parents.get(child_source_id)
            if child_vertex is None or parent_source_id not in closure:
                continue
            if parent_source_id not in new_source_ids:
                continue
            parent_vertex = target_by_source.get(parent_source_id)
            if parent_vertex is not None:
                await ensure_hierarchy_link(parent_vertex, child_vertex, child_is_new=False)

        for child_source_id in sorted(
            source_vertices,
            key=lambda item: _sort_key(source_vertices[item], source_values),
        ):
            if child_source_id in closure:
                continue
            parent_source_id = source_parents.get(child_source_id)
            if parent_source_id not in closure or parent_source_id not in new_source_ids:
                continue
            code = source_values.get((child_source_id, "code"), "")
            key = _normalize_code_key(code)
            if not key:
                continue
            child_vertex = existing_by_key.get(key)
            parent_vertex = target_by_source.get(parent_source_id)
            if child_vertex is not None and parent_vertex is not None:
                await ensure_hierarchy_link(parent_vertex, child_vertex, child_is_new=False)
    except Exception:
        for vertex in reversed(created_vertices):
            await vertex.adelete()
        raise

    return {
        "copied_count": len(result_nodes),
        "competencies": result_nodes,
        "links": links_created,
    }


async def get_competence_queryset(ontology_id: str, user_id: int | None, *, check_access: bool = True):
    ontology = await _get_ontology_or_404(ontology_id)
    if check_access:
        _check_read_access(ontology, user_id)
    ontology_model = await _get_course_model(ontology)
    settings = await get_effective_settings(ontology_model.name)
    competence_type, _, _, _ = await _resolve_competence_types(ontology_model, settings)
    return Vertex.objects.filter(ontology=ontology, type=competence_type).select_related(
        "ontology", "type", "type__ontology_model"
    )


async def get_competence_by_id(competence_id: str) -> Vertex:
    looked_up_id = _parse_uuid_or_not_found(competence_id, "Компетенция не найдена")
    vertex = (
        await Vertex.objects.filter(pk=looked_up_id)
        .select_related("ontology", "type", "type__ontology_model")
        .afirst()
    )
    if vertex is None:
        raise NotFound("Компетенция не найдена")
    return vertex


async def serialize_competence_instance(vertex: Vertex) -> dict:
    ontology = vertex.ontology
    ontology_model = await _get_course_model(ontology)
    snapshot = await _load_competence_snapshot(ontology, ontology_model)
    stored_vertex = snapshot["vertices"].get(vertex.pk)
    if stored_vertex is None:
        raise NotFound("Компетенция не найдена")
    values = snapshot["values"]
    parent_id = snapshot["chosen_parent"].get(vertex.pk)
    return _node_dict(stored_vertex, values, parent_id=parent_id)
