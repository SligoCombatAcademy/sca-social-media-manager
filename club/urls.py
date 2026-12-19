from django.contrib.auth.views import LogoutView, PasswordChangeView
from django.urls import path

from social import api
from social import views as v

urlpatterns = [
    path(
        "password",
        PasswordChangeView.as_view(template_name="password.html", success_url="/"),
        name="password_change",
    ),
    path("login", v.Login.as_view()),
    path("logout", LogoutView.as_view()),
    path("health", v.health),
    path("asset/<str:key>", v.asset),
    path("preview/<str:kind>/<int:i>/<int:index>", v.preview),
    path("openapi.json", api.spec),
    path("mcp", api.api),
    path("api/<str:name>", api.api),
    path("site/events", api.inbound),
    path("", v.screen),
    path("<str:page>", v.screen),
    path("<str:page>/<int:i>", v.screen),
]
