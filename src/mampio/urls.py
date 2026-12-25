"""Web UI URLs: lists, articles, departments, recipes, the meal planner, and import/export."""

from django.urls import path
from . import account_views, passkey_views, planner_views, recipe_views, settings_views, views

app_name = "mampio"
urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("passkeys/new/", passkey_views.PasskeyCreateView.as_view(), name="passkey-create"),
    path("passkey-hint/dismiss/", views.PasskeyHintDismissView.as_view(), name="passkey-hint-dismiss"),
    path("lists/", views.ShoppingListListView.as_view(), name="list"),
    path("planner/", planner_views.MealPlanView.as_view(), name="planner"),
    path("planner/assign/", planner_views.MealPlanAssignView.as_view(), name="planner-assign"),
    path(
        "planner/<str:day>/clear/",
        planner_views.MealPlanClearView.as_view(),
        name="planner-clear",
    ),
    path(
        "planner/add-to-list/",
        planner_views.MealPlanAddToListView.as_view(),
        name="planner-add-to-list",
    ),
    path("recipes/", recipe_views.RecipeListView.as_view(), name="recipes"),
    path("recipes/reorder/", recipe_views.RecipeReorderView.as_view(), name="recipe-reorder"),
    path("recipes/new/", recipe_views.RecipeCreateView.as_view(), name="recipe-create"),
    path("settings/", settings_views.SettingsView.as_view(), name="settings"),
    path("settings/api-token/", settings_views.ApiTokenView.as_view(), name="settings-api-token"),
    path(
        "settings/devices/<int:pk>/sign-out/",
        settings_views.DeviceSignOutView.as_view(),
        name="settings-device-sign-out",
    ),
    path("help/", settings_views.HelpView.as_view(), name="help"),
    path("account/delete/", account_views.AccountDeleteView.as_view(), name="account-delete"),
    path("import/", views.ImportView.as_view(), name="import-json"),
    path("export/", views.ExportView.as_view(), name="export-json"),
    path("recipes/<int:pk>/", recipe_views.RecipeDetailView.as_view(), name="recipe-detail"),
    path("recipes/<int:pk>/favorite/", recipe_views.RecipeFavoriteView.as_view(), name="recipe-favorite"),
    path(
        "recipes/<int:pk>/add-to-planner/",
        recipe_views.RecipeAddToPlannerView.as_view(),
        name="recipe-add-to-planner",
    ),
    path("recipes/<int:pk>/generate-picture/", recipe_views.RecipeGeneratePictureView.as_view(), name="recipe-generate-picture"),
    path("recipes/<int:pk>/share/", recipe_views.RecipeShareView.as_view(), name="recipe-share"),
    path("recipes/<int:pk>/cook/", recipe_views.RecipeCookView.as_view(), name="recipe-cook"),
    path("recipes/<int:pk>/pdf/", recipe_views.RecipePdfView.as_view(), name="recipe-pdf"),
    path("recipes/<int:pk>/edit/", recipe_views.RecipeUpdateView.as_view(), name="recipe-update"),
    path("recipes/<int:pk>/delete/", recipe_views.RecipeDeleteView.as_view(), name="recipe-delete"),
    path("recipes/<int:pk>/add-to-list/", recipe_views.RecipeAddToListView.as_view(), name="recipe-add-to-list"),
    path("departments/", views.DepartmentListView.as_view(), name="departments"),
    path("articles/", views.ArticleListView.as_view(), name="articles"),
    path("articles/<int:pk>/", views.ArticleUpdateView.as_view(), name="article-update"),
    path("articles/<int:pk>/delete/", views.ArticleDeleteView.as_view(), name="article-delete"),
    path("lists/reorder/", views.ShoppingListReorderView.as_view(), name="list-reorder"),
    path("lists/new/", views.ShoppingListCreateView.as_view(), name="create"),
    path("lists/<int:pk>/", views.ShoppingListDetailView.as_view(), name="detail"),
    path(
        "lists/<int:pk>/hide-completed/",
        views.ListHideCompletedView.as_view(),
        name="list-hide-completed",
    ),
    path("lists/<int:pk>/edit/", views.ShoppingListUpdateView.as_view(), name="update"),
    path("lists/<int:pk>/delete/", views.ShoppingListDeleteView.as_view(), name="delete"),
    path("lists/<int:list_pk>/items/", views.ItemCreateView.as_view(), name="item-create"),
    path(
        "lists/<int:list_pk>/items/delete-completed/",
        views.ItemsDeleteCompletedView.as_view(),
        name="items-delete-completed",
    ),
    path(
        "lists/<int:list_pk>/items/<int:pk>/toggle/",
        views.ItemToggleView.as_view(),
        name="item-toggle",
    ),
]
