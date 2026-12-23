from adrf import fields
from adrf import serializers
from rest_framework.exceptions import ValidationError

from at_ontology.apps.ontology.models import Vertex
from at_ontology_competencies.apps.competencies import service


class AsyncUUIDField(fields.UUIDField):
    async def ato_internal_value(self, data):
        return self.to_internal_value(data)

    async def ato_representation(self, value):
        return self.to_representation(value)


class CopyCompetencesSerializer(serializers.Serializer):
    source_ontology_id = fields.CharField()
    competence_ids = fields.ListField(child=fields.CharField(), allow_empty=False)


class CompetenceSerializer(serializers.ModelSerializer):
    id = AsyncUUIDField(read_only=True)
    name = fields.CharField(read_only=True)
    label = fields.CharField(read_only=True, allow_null=True)
    code = fields.CharField(max_length=255)
    description = fields.CharField(max_length=10000)
    parent_id = AsyncUUIDField(required=False, allow_null=True, default=None)

    class Meta:
        model = Vertex
        fields = ("id", "name", "label", "code", "description", "parent_id")

    def validate_code(self, value):
        if not value.strip():
            raise ValidationError("Код компетенции не должен быть пустым")
        return value.strip()

    def validate_description(self, value):
        if not value.strip():
            raise ValidationError("Описание компетенции не должно быть пустым")
        return value.strip()

    def _user_id(self):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is not None and getattr(user, "is_authenticated", False):
            return int(user.pk)
        return None

    async def ato_representation(self, instance):
        return await service.serialize_competence_instance(instance)

    async def acreate(self, validated_data):
        data = {
            "code": validated_data["code"],
            "description": validated_data["description"],
        }
        parent_id = validated_data.get("parent_id")
        if parent_id is not None:
            data["parent_id"] = str(parent_id)
        result = await service.create_competence(
            str(self.context.get("ontology_id")),
            data,
            user_id=self._user_id(),
        )
        return await service.get_competence_by_id(result["id"])

    async def aupdate(self, instance, validated_data):
        data = {}
        for field in ("code", "description"):
            if field in validated_data:
                data[field] = validated_data[field]
        result = await service.update_competence(
            str(self.context.get("ontology_id")),
            str(instance.pk),
            data,
            user_id=self._user_id(),
        )
        return await service.get_competence_by_id(result["id"])
