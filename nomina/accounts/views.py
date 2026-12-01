from django.contrib.auth import login
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import reverse_lazy
from django.views.generic.edit import FormView

from nomina.accounts.forms import ProductAuthenticationForm, SignupForm


class ProductLoginView(LoginView):
    template_name = "auth/login.html"
    authentication_form = ProductAuthenticationForm
    redirect_authenticated_user = True


class ProductSignupView(FormView):
    form_class = SignupForm
    template_name = "auth/signup.html"
    success_url = reverse_lazy("dashboard")

    def form_valid(self, form):
        user = form.save()
        login(self.request, user)
        response = super().form_valid(form)
        return response


class ProductLogoutView(LogoutView):
    next_page = reverse_lazy("login")
