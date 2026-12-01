import os
from pathlib import Path

import django
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.urls import resolve


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
django.setup()


def test_auth_routes_resolve():
    assert resolve("/auth/login/").url_name == "login"
    assert resolve("/auth/signup/").url_name == "signup"
    assert resolve("/auth/logout/").url_name == "logout"


def test_auth_templates_exist():
    template_root = (
        Path(__file__).resolve().parents[2] / "nomina" / "templates" / "auth"
    )

    assert (template_root / "login.html").is_file()
    assert (template_root / "signup.html").is_file()


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_login_page_renders():
    response = Client().get("/auth/login/")

    assert response.status_code == 200
    html = response.content.decode()
    assert "Ingresar" in html
    assert "Entrá al dashboard" in html


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_signup_page_renders(db):
    response = Client().get("/auth/signup/")
    assert response.status_code == 200
    assert "Crear cuenta" in response.content.decode()


@override_settings(ALLOWED_HOSTS=["testserver"])
def test_login_page_authenticates_existing_user(db):
    user = get_user_model().objects.create_user(
        username="existing_user", password="StrongTestPass123"
    )

    response = Client().post(
        "/auth/login/",
        data={"username": user.username, "password": "StrongTestPass123"},
        follow=True,
    )

    assert response.status_code == 200
    assert response.wsgi_request.user.is_authenticated
