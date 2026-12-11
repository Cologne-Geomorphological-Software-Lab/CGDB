"""DRF router for logistics API endpoints — merged into prototype.api_router."""

from rest_framework.routers import DefaultRouter

from .api_views import StorageLocationViewSet

router = DefaultRouter()
router.register(
    r"storage-locations", StorageLocationViewSet, basename="storagelocation"
)
