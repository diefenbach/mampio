"""REST API routes and the OpenAPI schema and Swagger UI."""

from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny
from rest_framework.routers import DefaultRouter

from .app_views import AccountDeleteView, AccountView, DeviceTokenView, SyncChangesView
from .chatgpt_schema import ChatGPTSchemaView
from .views import ArticleViewSet, DepartmentViewSet, MealPlanViewSet, RecipeViewSet, ShoppingItemViewSet, ShoppingListViewSet

router = DefaultRouter()
router.register("departments", DepartmentViewSet, basename="department")
router.register("articles", ArticleViewSet, basename="article")
router.register("shopping-items", ShoppingItemViewSet, basename="shopping-item")
router.register("shopping-lists", ShoppingListViewSet, basename="shopping-list")
router.register("recipes", RecipeViewSet, basename="recipe")
router.register("meal-planner", MealPlanViewSet, basename="meal-plan")
resource_urls = [url for url in router.urls if getattr(url, "name", None) != "api-root"]
urlpatterns = [
    path("schema/chatgpt/", ChatGPTSchemaView.as_view(), name="api-schema-chatgpt"),
    path("schema/", SpectacularAPIView.as_view(permission_classes=[AllowAny]), name="api-schema"),
    path("", SpectacularSwaggerView.as_view(url_name="api-schema", permission_classes=[AllowAny]), name="swagger-ui"),
    path("auth/token/", DeviceTokenView.as_view(), name="device-token"),
    path("account/", AccountView.as_view(), name="account"),
    path("account/delete/", AccountDeleteView.as_view(), name="account-delete"),
    path("sync/changes/", SyncChangesView.as_view(), name="sync-changes"),
    *resource_urls,
]
