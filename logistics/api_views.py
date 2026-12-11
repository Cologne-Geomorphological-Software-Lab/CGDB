"""REST API ViewSets for the logistics app.

Storage locations belong to the institution, not to a project: like the
laboratory catalog, they are readable by every user whose role allows it,
without project scoping. The API is read-only; locations are edited in the
admin. It serves later label printing and field apps.
"""

from __future__ import annotations

from rest_framework.permissions import IsAuthenticated
from rest_framework.viewsets import ReadOnlyModelViewSet

from prototype.api_permissions import RoleModelPermission

from .models import StorageLocation
from .serializers import StorageLocationSerializer


class StorageLocationViewSet(ReadOnlyModelViewSet):
    """Read-only list of storage places and containers."""

    queryset = StorageLocation.objects.select_related("parent__parent__parent")
    serializer_class = StorageLocationSerializer
    permission_classes = [RoleModelPermission, IsAuthenticated]
    filterset_fields = ["kind", "active", "parent"]
    search_fields = ["code", "label"]
    ordering_fields = ["code", "label"]
    ordering = ["code"]
