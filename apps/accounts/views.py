"""Registration, sign-in, recovery, email change and Google sign-in (Figures 2A, 3A, 3B)."""

import secrets
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.http import require_GET, require_POST

from apps.cards.services import create_card
from apps.core.emails import send_email, subject_text
from apps.core.models import AuditLog
from apps.core.utils import clear_rate_limit, client_ip, rate_limited, safe_next

from . import services
from .decorators import customer_required
from .forms import (
    EmailChangeForm, LoginForm, OneTimePasswordForm, PasswordChangeForm, RecoveryRequestForm, RecoveryVerifyForm,
    RegisterForm,
)
from .models import EMAIL_FIX_WINDOW, OneTimeCode, User
from django.utils.translation import gettext as _, ngettext

BACKEND = "django.contrib.auth.backends.ModelBackend"


def _after_login(request, user):
    target = safe_next(request.POST.get("next") or request.GET.get("next"))
    if user.is_staff:
        return redirect("staff:two_factor")
    return redirect(target or "dashboard:home")


# --------------------------------------------------------------------------
# Registration (REG-01, REG-09)
# --------------------------------------------------------------------------


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    if request.GET.get("plan"):
        request.session["intended_plan"] = request.GET["plan"][:32]
        if request.GET.get("seats", "").isdigit():
            request.session["intended_seats"] = int(request.GET["seats"][:6])
    form = RegisterForm(request.POST or None)
    if request.method == "POST":
        if rate_limited(f"register:{client_ip(request)}", 10, 3600):
            messages.error(request, _("Too many sign-ups from this connection. Try again in an hour."))
        elif form.is_valid():
            data = form.cleaned_data
            with transaction.atomic():
                user = User.objects.create_user(
                    email=data["email"],
                    password=data["password"],
                    full_name=data["full_name"].strip(),
                    phone=data["phone"],
                    accepted_terms_at=timezone.now(),
                )
                create_card(user, data["full_name"].strip(), email=data["email"])
            login(request, user, backend=BACKEND)
            send_email(
                to=user.email, subject=subject_text("Welcome to AD Smart Business Cards"), template="welcome",
                context={"user": user}, user=user, kind="welcome", dedupe_key=f"welcome:{user.pk}",
            )
            messages.success(request, _("Your account is ready. Build your card, preview it, then choose a plan."))
            return redirect("dashboard:editor")
    return render(request, "accounts/register.html", {"form": form, "google_enabled": services.google_configured()})


# --------------------------------------------------------------------------
# Sign in and out (REG-03, SEC-04)
# --------------------------------------------------------------------------


def login_view(request):
    if request.user.is_authenticated:
        return redirect("staff:home" if request.user.is_staff else "dashboard:home")
    form = LoginForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        key = f"login:{client_ip(request)}:{email}"
        if rate_limited(key, 5, 15 * 60):
            messages.error(request, _("Too many attempts. Wait 15 minutes, or reset your password."))
            status = 429
        else:
            user = User.objects.filter(email__iexact=email).first()
            if user is None or not user.check_password(form.cleaned_data["password"]) or not user.is_active:
                messages.error(request, _("That email and password do not match."))
                status = 401
            elif user.password_temp_until:  # a one-time password from support is for its own page only
                messages.error(
                    request, _("That is a one-time password from support. Use it on the one-time password page, linked under this form.")
                )
                status = 403
            elif user.is_suspended:
                messages.error(request, _("This account is suspended. Contact support."))
                status = 403
            else:
                clear_rate_limit(key)
                login(request, user, backend=BACKEND)
                if not form.cleaned_data.get("remember"):
                    request.session.set_expiry(0)
                return _after_login(request, user)
    return render(
        request,
        "accounts/login.html",
        {"form": form, "google_enabled": services.google_configured(), "next": request.GET.get("next", "")},
        status=status,
    )


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, _("You are signed out."))
    return redirect("marketing:home")


# --------------------------------------------------------------------------
# Password recovery by emailed code (REG-05..08, Figure 3B)
# --------------------------------------------------------------------------

GENERIC = "If an account uses that email, we have sent it a 6-digit code. It expires in 15 minutes."


def forgot_password(request):
    form = RecoveryRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        if rate_limited(f"reset-request:{client_ip(request)}", 5, 3600):
            messages.error(request, _("Too many requests. Try again in an hour."))
            return redirect("accounts:forgot_password")
        user = User.objects.filter(email__iexact=email, is_active=True, is_suspended=False).first()
        if user and not services.issue_reset_code(user):
            messages.warning(request, _("A code was sent less than a minute ago. Check your inbox before asking again."))
        request.session["reset_email"] = email
        messages.info(request, GENERIC)
        return redirect("accounts:reset_password")
    return render(request, "accounts/forgot_password.html", {"form": form})


def reset_password(request):
    email = request.session.get("reset_email")
    if not email:
        return redirect("accounts:forgot_password")
    form = RecoveryVerifyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if rate_limited(f"reset-verify:{client_ip(request)}", 20, 3600):
            messages.error(request, _("Too many attempts from this connection. Try again later."))
            return redirect("accounts:reset_password")
        user = User.objects.filter(email__iexact=email).first()
        otp = (
            user.one_time_codes.filter(purpose=OneTimeCode.PURPOSE_PASSWORD_RESET).first() if user else None
        )
        if otp is None or not otp.is_usable:
            messages.error(request, _("That code has expired or was used too many times. Ask for a new one."))
        elif otp.check_code(form.cleaned_data["code"].strip()):
            otp.used_at = timezone.now()
            otp.save()
            user.set_password(form.cleaned_data["password"])
            user.password_temp_until = None
            user.save(update_fields=["password", "password_temp_until"])
            request.session.pop("reset_email", None)
            send_email(
                to=user.email, subject=subject_text("Your password was changed"), template="password_changed",
                context={"user": user}, user=user, kind="password_changed",
            )
            login(request, user, backend=BACKEND)
            messages.success(request, _("Your password has been reset."))
            return _after_login(request, user)
        else:
            otp.save()
            left = OneTimeCode.MAX_ATTEMPTS - otp.attempts
            if left > 0:
                messages.error(request, ngettext(
                    "That code is not right. %(left)d attempt left.",
                    "That code is not right. %(left)d attempts left.", left,
                ) % {"left": left})
            else:
                messages.error(request, _("Too many wrong codes. Ask for a new one."))
    return render(request, "accounts/reset_password.html", {"form": form, "email": email})


@login_required
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        request.user.set_password(form.cleaned_data["password"])
        request.user.password_temp_until = None
        request.user.save(update_fields=["password", "password_temp_until"])
        update_session_auth_hash(request, request.user)
        send_email(
            to=request.user.email, subject=subject_text("Your password was changed"), template="password_changed",
            context={"user": request.user}, user=request.user, kind="password_changed",
        )
        messages.success(request, _("Password updated."))
        return redirect("dashboard:settings")
    return render(request, "accounts/change_password.html", {"form": form})


@require_GET
def check_email(request):
    """The live check beside every email box: one short answer per pause in typing."""
    if rate_limited(f"emailcheck:{client_ip(request)}", 120, 3600):
        return JsonResponse({"status": "none", "message": ""}, status=429)
    email = request.GET.get("email", "")
    user = request.user if request.user.is_authenticated else None
    problem = services.email_problem(email, user)
    if problem:
        data = {"status": "error", "message": problem}
    elif suggestion := services.email_suggestion(email):
        data = {
            "status": "warn", "message": _("Did you mean %(email)s?") % {"email": suggestion},
            "suggestion": suggestion, "use": _("Use it"),
        }
    else:
        data = {"status": "ok", "message": _("This address looks good.")}
    response = JsonResponse(data)
    response["Cache-Control"] = "no-store"
    return response


@customer_required
def change_email(request):
    """A customer changes the email they sign in with: password required, old address told, other devices signed out."""
    user = request.user
    form = EmailChangeForm(user, request.POST or None)
    if request.method == "POST":
        if not user.can_change_email:
            messages.error(
                request,
                _("You changed your email recently. You can change it again on %(date)s. Contact support if you cannot wait.")
                % {"date": date_format(user.next_email_change, "j F Y")},
            )
        elif rate_limited(f"email-change:{user.pk}", 5, 3600):
            messages.error(request, _("Too many attempts. Try again in an hour."))
        elif form.is_valid():
            old, new = user.email, form.cleaned_data["email"]
            # A correction inside the first 24 hours keeps the original time, so it cannot be chained into endless changes.
            fixing_a_slip = bool(user.email_changed_at) and timezone.now() - user.email_changed_at < timedelta(hours=EMAIL_FIX_WINDOW)
            try:
                with transaction.atomic():
                    user.email = new
                    if not fixing_a_slip:
                        user.email_changed_at = timezone.now()
                    user.set_password(form.cleaned_data["current_password"])  # a new salt signs out every other device
                    user.save(update_fields=["email", "email_changed_at", "password"])
                    AuditLog.record(user, "email_changed", user, old=old, new=new)
            except IntegrityError:
                form.add_error("email", _("That email belongs to another account."))
            else:
                update_session_auth_hash(request, user)
                send_email(
                    to=old, subject=subject_text("The email on your AD Smart account was changed"), template="email_changed",
                    context={"user": user, "new": new}, user=user, kind="email_changed",
                )
                messages.success(request, _("Your email is now %(email)s. Use it the next time you log in.") % {"email": new})
                return redirect("dashboard:settings")
    return render(request, "accounts/change_email.html", {"form": form})


def one_time_password(request):
    """A customer who lost their email: phone number plus the one-time password support gave them, then a new password."""
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = OneTimePasswordForm(request.POST or None)
    status = 200
    if request.method == "POST" and form.is_valid():
        phone = form.cleaned_data["phone"]
        if rate_limited(f"otp-ip:{client_ip(request)}", 20, 3600) or rate_limited(f"otp-phone:{phone}", 5, 15 * 60):
            messages.error(request, _("Too many attempts. Wait 15 minutes, or ask support for a new one-time password."))
            status = 429
        else:
            # Several accounts may share a number: the one-time password says which of them this is.
            waiting = User.objects.filter(
                phone=phone, is_staff=False, is_active=True, password_temp_until__gt=timezone.now(),
            )
            user = next((u for u in waiting if u.check_password(form.cleaned_data["code"])), None)
            if user is None:
                messages.error(request, _("That phone number and one-time password do not match, or the password has expired. Ask support for a new one."))
                status = 400
            elif user.is_suspended:
                messages.error(request, _("This account is suspended. Contact support."))
                status = 403
            else:
                user.set_password(form.cleaned_data["password"])  # the one-time password is gone with the old hash
                user.password_temp_until = None
                user.save(update_fields=["password", "password_temp_until"])
                send_email(
                    to=user.email, subject=subject_text("Your password was changed"), template="password_changed",
                    context={"user": user}, user=user, kind="password_changed",
                )
                login(request, user, backend=BACKEND)
                messages.success(request, _("Your password is saved. Next time, sign in with %(email)s.") % {"email": user.email})
                return redirect("dashboard:home")
    return render(request, "accounts/one_time_password.html", {"form": form}, status=status)


# --------------------------------------------------------------------------
# Google
# --------------------------------------------------------------------------


def google_start(request):
    if not services.google_configured():
        messages.warning(request, _("Google sign-in is not available yet."))
        return redirect("accounts:login")
    state = secrets.token_urlsafe(32)
    request.session["google_state"] = state
    request.session["google_next"] = safe_next(request.GET.get("next")) or ""
    return redirect(services.google_authorization_url(state))


def google_callback(request):
    expected = request.session.pop("google_state", None)
    target = request.session.pop("google_next", "") or None
    if request.GET.get("error"):
        messages.info(request, _("Google sign-in was cancelled."))
        return redirect("accounts:login")
    received = request.GET.get("state", "")
    if not expected or not secrets.compare_digest(received, expected):
        messages.error(request, _("Your Google sign-in session expired. Try again."))
        return redirect("accounts:login")
    profile, error = services.google_user_from_code(request.GET.get("code", ""))
    if error:
        messages.error(request, error)
        return redirect("accounts:login")

    user = User.objects.filter(google_sub=profile["sub"]).first()
    if user is None:
        user = User.objects.filter(email__iexact=profile["email"]).first()
        if user is not None:
            user.google_sub = profile["sub"]
            user.save(update_fields=["google_sub"])
    if user is None:
        with transaction.atomic():
            user = User.objects.create_user(
                email=profile["email"],
                password=None,
                full_name=profile["name"],
                google_sub=profile["sub"],
                accepted_terms_at=timezone.now(),
            )
            create_card(user, profile["name"], email=profile["email"])
        send_email(
            to=user.email, subject=subject_text("Welcome to AD Smart Business Cards"), template="welcome",
            context={"user": user}, user=user, kind="welcome", dedupe_key=f"welcome:{user.pk}",
        )
    if user.is_suspended or not user.is_active:
        messages.error(request, _("This account is suspended. Contact support."))
        return redirect("accounts:login")
    login(request, user, backend=BACKEND)
    if user.is_staff:
        return redirect("staff:two_factor")
    if not user.phone:
        messages.info(request, _("Add your mobile number so we can reach you about orders and delivery."))
        return redirect("dashboard:settings")
    return redirect(target or reverse("dashboard:home"))
