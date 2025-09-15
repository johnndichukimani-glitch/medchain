import datetime
import os

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.shortcuts import render, redirect
from django.contrib.auth import login, authenticate, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.urls import reverse, NoReverseMatch
from django.utils.encoding import force_bytes, force_str
from django.template.loader import render_to_string
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.core.mail import send_mail
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from records.blockchain.web3_utils import create_ethereum_account
from records.forms import AccessRequestForm
from records.models import MedicalRecord, AccessRequest, AccessLog, AccessControl, RecordTypes, PrescriptionStatus
from .forms import UserRegistrationForm, PatientProfileForm, DoctorProfileForm, InsuranceProfileForm, UserSettingsForm, CustomPasswordChangeForm
from .models import User, PatientProfile, DoctorProfile

import logging

logger = logging.getLogger(__name__)

def register(request):
    if request.method == 'POST':
        user_form = UserRegistrationForm(request.POST)
        #Check if the email already exists
        email = request.POST.get('email')
        if User.objects.filter(email=email).exists():
            messages.error(request, 'An account with this email already exists.')

        # Determine which profile form to use based on the selected role
        role = request.POST.get('role')

        # Initialize profile forms
        patient_form = None
        doctor_form = None
        insurance_form = None

        # Create only the relevant profile form with POST data
        if role == 'PATIENT':
            patient_form = PatientProfileForm(request.POST)
            profile_form = patient_form
        elif role == 'DOCTOR':
            doctor_form = DoctorProfileForm(request.POST)
            profile_form = doctor_form
        elif role == 'INSURANCE':
            insurance_form = InsuranceProfileForm(request.POST)
            profile_form = insurance_form
        else:
            profile_form = None

        # Check if forms are valid
        user_form_valid = user_form.is_valid()
        profile_form_valid = profile_form is not None and profile_form.is_valid()

        if user_form_valid and (profile_form_valid or role not in ['DOCTOR', 'INSURANCE', 'PATIENT']):
            # Create the user
            user = user_form.save(commit=False)

            account = create_ethereum_account()

            user.eth_address = account['address']
            user.eth_private_key = account['private_key']

            # Set approval status based on role
            user.is_approved = (role == 'PATIENT')

            # Save the user
            user.role = role
            user.save()

            # Create profile if needed
            if profile_form and profile_form_valid:
                profile = profile_form.save(commit=False)
                profile.user = user
                profile.save()

            # Handle successful registration
            if role == 'PATIENT':
                user.backend = 'django.contrib.auth.backends.ModelBackend'
                login(request, user)
                return render(request, 'accounts/blockchain_keys.html', {
                    'public_key': account['address'],
                    'private_key': account['private_key']
                })
            else:
                messages.success(request, 'Registration successful! Please wait for admin approval.')
                return redirect(reverse('accounts:login'))
        else:
            # Clear existing messages
            storage = messages.get_messages(request)
            for message in storage:
                pass  # Clearing the messages

            # Add form errors to messages
            if not user_form_valid:
                for field, errors in user_form.errors.items():
                    for error in errors:
                        messages.error(request, f"Error in {field}: {error}")

            if profile_form and not profile_form_valid:
                for field, errors in profile_form.errors.items():
                    for error in errors:
                        messages.error(request, f"Error in profile {field}: {error}")
    else:
        # GET request - initialize empty forms
        user_form = UserRegistrationForm()
        patient_form = PatientProfileForm()
        doctor_form = DoctorProfileForm()
        insurance_form = InsuranceProfileForm()
        role = None

    # Create empty forms if they weren't created above
    if patient_form is None:
        patient_form = PatientProfileForm()
    if doctor_form is None:
        doctor_form = DoctorProfileForm()
    if insurance_form is None:
        insurance_form = InsuranceProfileForm()

    return render(request, 'accounts/register.html', {
        'user_form': user_form,
        'patient_form': patient_form,
        'doctor_form': doctor_form,
        'insurance_form': insurance_form,
        'selected_role': role
    })


def get_dashboard_redirect(user):
    role_redirects = {
        'PATIENT': 'records:patient_dashboard',
        'DOCTOR': 'records:doctor_dashboard',
        'HEALTHCARE_PROVIDER': 'records:doctor_dashboard',
        'INSURANCE': 'records:insurance_dashboard',
        'ADMIN': 'records:admin_dashboard'
    }

    role = getattr(user, 'role', '').strip().upper()

    if not role:
        print(f'WARNING: User {user.username} has no role assigned! Defaulting to home page.')

    print(f'User role from get_dashboard_redirect: {role}')

    return role_redirects.get(role, 'core:home')


def check_user_approval(user):
    approval_required_roles = ['DOCTOR', 'HEALTHCARE_PROVIDER', 'INSURANCE']
    return user.role in approval_required_roles and not user.is_approved


@csrf_protect
@require_http_methods(["GET", "POST"])
def login_view(request):
    global dashboard_url
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        address = request.POST.get('address', '').strip()
        signature = request.POST.get('signature', '').strip()

        print(f'Login attempt - Username: {username}, Address: {address}')

        user = None

        if username and password:
            user = authenticate(request, username=username, password=password)
        elif address and signature:
            user = authenticate(request, address=address, signature=signature)

        if user is not None:
            print(f'User authenticated: {vars(user)}')

            # Ensure role exists
            if not getattr(user, 'role', None):
                print(f'WARNING: Role missing for user {user.username}. Assigning default role...')
                user.role = 'PATIENT'  # Set a sensible default role if missing

            print(f'User role before approval check: {user.role}')

            if check_user_approval(user):
                print(f'User not approved: {user.username}')
                messages.warning(request, 'Your account is pending approval')
                return render(request, 'accounts/waiting_approval.html')

            login(request, user)
            request.session.save()
            print(f'User logged in: {user.username}, Role: {user.role}')


            try:
                dashboard_url = reverse(get_dashboard_redirect(user))
                print(f'Redirecting to: {dashboard_url}')
            except NoReverseMatch as e:
                print(f'Url resolution failed: {e}')

            messages.success(request, f'Welcome back, {user.username or user.role}!')
            return redirect(dashboard_url)

        print('Invalid credentials')
        messages.error(request, 'Invalid username or password')
        return render(request, 'accounts/login.html')

    return render(request, 'accounts/login.html')

def logout_view(request):
    logout(request)
    # You might want to add a success message here
    return render(request, 'accounts/logout.html')


def password_reset_view(request):
    """
    View for initiating the password reset process by sending an email.
    """
    if request.method == 'POST':
        email = request.POST.get('email', '')

        # Check if user with this email exists
        user = User.objects.filter(email=email).first()

        # Always show success message even if email doesn't exist
        # This is a security measure to prevent user enumeration
        messages.success(request, "we've sent password reset instructions.")

        if user:
            try:
                # Generate token and UID
                token = default_token_generator.make_token(user)
                uid = urlsafe_base64_encode(force_bytes(user.pk))

                # Verify that uid and token are not empty
                if not uid or not token:
                    raise ValueError("Failed to generate valid reset token")

                # Build reset URL
                reset_url = request.build_absolute_uri(
                    reverse('accounts:password_reset_confirm', kwargs={'uidb64': uid, 'token': token})
                )

                # Create email content
                site_name = getattr(settings, 'SITE_NAME', 'My Site')
                subject = f"Password Reset for {site_name}"
                email_template = 'accounts/password_reset_email.html'
                email_context = {
                    'user': user,
                    'protocol': 'https' if request.is_secure() else 'http',
                    'domain': request.get_host(),
                    'uid': uid,
                    'token': token,
                    'site_name': site_name,
                }
                email_content = render_to_string(email_template, email_context)

                # Send email
                from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@example.com')
                send_mail(
                    subject=subject,
                    message=email_content,
                    from_email=from_email,
                    recipient_list=[user.email],
                    html_message=email_content,
                    fail_silently=False
                )
            except Exception as e:
                # Log the error but don't expose it to the user
                print(f"Password reset error: {str(e)}")
                # Still redirect as if everything worked - security measure

        # Redirect to done page
        return redirect('accounts:password_reset_done')

    return render(request, 'accounts/password_reset.html')


def password_reset_done_view(request):
    """
    View to show after password reset email has been sent.
    """
    return render(request, 'accounts/password_reset_done.html')


def password_reset_confirm_view(request, uidb64, token):
    """
    View to handle the password reset confirmation and password change.
    """
    try:
        # Decode the UID from the URL
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)

        # Validate the token
        if not default_token_generator.check_token(user, token):
            messages.error(request, "The password reset link is invalid or has expired.")
            return render(request, 'accounts/password_reset_confirm.html', {'validlink': False})

        if request.method == 'POST':
            new_password1 = request.POST.get('new_password1', '')
            new_password2 = request.POST.get('new_password2', '')

            # Validate passwords
            if new_password1 != new_password2:
                messages.error(request, "The two password fields didn't match.")
                return render(request, 'accounts/password_reset_confirm.html', {'validlink': True})

            if len(new_password1) < 8:
                messages.error(request, "Password must be at least 8 characters long.")
                return render(request, 'accounts/password_reset_confirm.html', {'validlink': True})

            # Set the new password
            user.set_password(new_password1)
            user.save()

            messages.success(request, "Your password has been changed successfully!")
            return redirect('accounts:password_reset_complete')  # Add the 'accounts:' namespace

        return render(request, 'accounts/password_reset_confirm.html', {'validlink': True})

    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        messages.error(request, "The password reset link is invalid or has expired.")
        return render(request, 'accounts/password_reset_confirm.html', {'validlink': False})


def password_reset_complete_view(request):
    """
    View to show after successful password reset.
    """
    return render(request, 'accounts/password_reset_complete.html')


@login_required
@require_http_methods(["GET", "POST"])
def settings_view(request):

    # Configuration for role-specific forms
    ROLE_FORMS = {
        'PATIENT': {
            'profile_form': PatientProfileForm,
            'profile_instance_attr': 'patient_profile',
            'context_key': 'patient_profile_form'
        },
        'DOCTOR': {
            'profile_form': DoctorProfileForm,
            'profile_instance_attr': 'doctor_profile',
            'context_key': 'doctor_profile_form'
        },
        'INSURANCE': {
            'profile_form': InsuranceProfileForm,
            'profile_instance_attr': 'insurance_profile',
            'context_key': 'insurance_profile_form'
        }
    }

    # Initialize forms
    context = {
        'profile_form': None,
        'password_change_form': CustomPasswordChangeForm(request.user),
        'patient_profile_form': None,
        'doctor_profile_form': None,
        'insurance_profile_form': None
    }

    # Get role-specific configuration
    role_config = ROLE_FORMS.get(request.user.role, {})

    if request.method == 'POST':
        try:
            with transaction.atomic():
                # Profile Update
                if 'update_profile' in request.POST:
                    settings_form = UserSettingsForm(
                        request.POST,
                        request.FILES,
                        instance=request.user
                    )

                    # Role-specific profile form
                    if role_config:
                        ProfileForm = role_config['profile_form']
                        profile_attr = role_config['profile_instance_attr']
                        profile_form = ProfileForm(
                            request.POST,
                            instance=getattr(request.user, profile_attr)
                        )

                        if settings_form.is_valid() and profile_form.is_valid():
                            # Save the profile picture if one is uploaded
                            if 'profile_picture' in request.FILES:
                                # Remove the old profile picture if it exists
                                if request.user.profile_picture:
                                    try:
                                        os.remove(request.user.profile_picture.path)
                                    except Exception as e:
                                        logger.warning(f"Could not delete old profile picture: {e}")

                                request.user.profile_picture = request.FILES['profile_picture']

                            settings_form.save()
                            profile_form.save()
                            messages.success(request, 'Profile updated successfully.')
                            logger.info(f"Profile updated: {request.user.username}")
                            return redirect('accounts:settings')

                        # Store forms in context for re-rendering
                        context['profile_form'] = settings_form
                        context[role_config['context_key']] = profile_form

                # Password Change
                if 'change_password' in request.POST:
                    password_change_form = CustomPasswordChangeForm(
                        request.user,
                        request.POST
                    )

                    if password_change_form.is_valid():
                        user = password_change_form.save()
                        update_session_auth_hash(request, user)
                        messages.success(request, 'Password changed successfully.')
                        logger.info(f"Password changed for user: {request.user.username}")
                        return redirect('accounts:settings')

                    context['password_change_form'] = password_change_form

        except Exception as e:
            logger.error(f"Settings update error: {str(e)}")
            messages.error(request, 'An unexpected error occurred. Please try again.')

    # GET request or initial form setup
    else:
        settings_form = UserSettingsForm(instance=request.user)
        context['profile_form'] = settings_form

        # Set role-specific profile form
        if role_config:
            ProfileForm = role_config['profile_form']
            profile_attr = role_config['profile_instance_attr']
            profile_instance = getattr(request.user, profile_attr, None)

            profile_form = ProfileForm(instance=profile_instance)
            context[role_config['context_key']] = profile_form

    return render(request, 'accounts/settings.html', context)

@login_required
def reset_security_token(request):
    """Generate a new security token"""
    request.user.generate_security_token()
    messages.info(request, 'A new security token has been generated.')
    return redirect('settings')

@login_required
def reset_security_settings(request):
    """Reset all security settings to default"""
    request.user.reset_security_settings()
    messages.warning(request, 'Security settings have been reset to default.')
    return redirect('settings')
@login_required
def approval_list(request):
    if request.user.role != 'ADMIN':
        messages.error(request, 'You do not have permission to view this page.')
        return redirect('dashboard')

    pending_doctors = User.objects.filter(role='DOCTOR', is_approved=False)
    pending_insurers = User.objects.filter(role='INSURANCE', is_approved=False)

    return render(request, 'accounts/approval_list.html', {
        'pending_doctors': pending_doctors,
        'pending_insurers': pending_insurers
    })

@login_required
def approve_user(request, user_id):
    if request.user.role != 'ADMIN':
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('dashboard')

    try:
        user = User.objects.get(id=user_id)
        user.is_approved = True
        user.save()
        messages.success(request, f'{user.get_full_name()} has been approved.')
    except User.DoesNotExist:
        messages.error(request, 'User not found.')

    return redirect('accounts:approval_list')

@login_required
def patient_profile(request, patient_id):
    """
    View for accessing a specific patient's profile and records if authorized
    """
    user = request.user

    if user.role not in ['DOCTOR', 'INSURANCE']:
        messages.error(request, 'You do not have permission to access patient profiles.')
        return redirect('dashboard')

    try:
        patient = User.objects.get(id=patient_id, role='PATIENT')

        # Check if there's an existing access request
        existing_requests = AccessRequest.objects.filter(
            requester=user,
            patient=patient,
            status__in=['PENDING', 'APPROVED']
        )

        has_pending_request = existing_requests.filter(status='PENDING').exists()
        has_approved_access = existing_requests.filter(status='APPROVED').exists()

        # Get records that the current user has access to (if any)
        accessible_records = []
        if has_approved_access:
            accessible_records = MedicalRecord.objects.filter(
                patient=patient
            ).distinct().order_by('-record_date')

            # Log this access view - using a placeholder record since record is required
            placeholder_record = accessible_records.first()
            if placeholder_record:
                AccessLog.objects.create(
                    user=user,
                    patient=patient,
                    record=placeholder_record,
                    action='VIEW',
                    details=f"Viewed {patient.get_full_name()}'s profile"
                )

        # For doctors, check if they're associated with this patient
        is_associated = False
        if user.role == 'DOCTOR':
            try:
                doctor_profile = DoctorProfile.objects.get(user=user)
                is_associated = doctor_profile.patients.filter(user=patient).exists()
            except DoctorProfile.DoesNotExist:
                pass

        # Initialize the access request form with initial data
        access_form = AccessRequestForm(
            user=user,
            initial={
                'requester': user.id,
                'patient': patient.id,
            }
        )

        # Handle access request submission
        if request.method == 'POST' and 'request_access' in request.POST:
            if not has_pending_request and not has_approved_access:
                access_form = AccessRequestForm(request.POST, request.FILES, user=user)

                if access_form.is_valid():
                    access_request = access_form.save(commit=False)
                    access_request.status = 'PENDING'
                    access_request.save()

                    messages.success(request, f'Access request sent to {patient.get_full_name()}')
                    has_pending_request = True

                    # Get a representative record or create a placeholder if there's nothing else
                    rep_record = MedicalRecord.objects.filter(patient=patient).first()

                    # Log this request
                    if rep_record:
                        AccessLog.objects.create(
                            user=user,
                            patient=patient,
                            record=rep_record,
                            action='ACCESS',
                            details=f"Requested access to {patient.get_full_name()}'s records"
                        )

                    # Redirect to same page to avoid form resubmission
                    return redirect('patient_profile', patient_id=patient_id)
                else:
                    messages.error(request, 'Please correct the errors in your access request form.')
            else:
                messages.info(request, 'You already have a pending or approved access request for this patient.')

        # Get patient profile information
        try:
            patient_profile = PatientProfile.objects.get(user=patient)
        except PatientProfile.DoesNotExist:
            patient_profile = None

        # Calculate last visit and access until
        last_visit = accessible_records[0].record_date if accessible_records else None

        # Get access expiration date if approved
        access_until = None
        if has_approved_access:
            approved_request = existing_requests.filter(status='APPROVED').first()
            if approved_request:
                access_until = approved_request.date_requested.date() + datetime.timedelta(
                    days=approved_request.requested_duration)
            else:
                # Default expiration is 30 days from now if not specified
                access_until = datetime.date.today() + datetime.timedelta(days=30)

        # Get access logs for this patient if the user has access
        access_logs = []
        if has_approved_access:
            access_logs = AccessLog.objects.filter(
                patient=patient
            ).order_by('-timestamp')[:20]  # Get recent 20 logs

        context = {
            'patient': patient,
            'patient_profile': patient_profile,
            'is_associated': is_associated,
            'has_pending_request': has_pending_request,
            'has_approved_access': has_approved_access,
            'accessible_records': accessible_records,
            'total_records': len(accessible_records) if accessible_records else 0,
            'last_visit': last_visit,
            'access_until': access_until,
            'user_role': user.role,
            'access_logs': access_logs,
            'form': access_form,  # Add the form to the context
        }

        return render(request, 'patient/patient_medical_profile.html', context)

    except User.DoesNotExist:
        messages.error(request, 'Patient not found.')
        return redirect('patients')

@login_required
def user_list_view(request):
    users = User.objects.filter(role__in=['PATIENT','DOCTOR','INSURANCE']).order_by('-date_joined')
    context = {
        'users': users,
    }
    return render(request,'accounts/users_list.html',context)

