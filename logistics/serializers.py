"""DRF serializers for the logistics app."""

from rest_framework import serializers

from .models import StorageLocation


class StorageLocationSerializer(serializers.ModelSerializer):
    """A storage place or container with its full path of labels."""

    path = serializers.CharField(source="__str__", read_only=True)

    class Meta:
        """Serializer metadata."""

        model = StorageLocation
        fields = [
            "id",
            "code",
            "label",
            "kind",
            "parent",
            "path",
            "conditions",
            "active",
        ]
