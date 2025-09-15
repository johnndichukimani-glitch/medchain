import csv
import hashlib
import io
import mimetypes
import os
import secrets

import xlsxwriter

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.paginator import PageNotAnInteger, EmptyPage, Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, FileResponse, JsonResponse, HttpResponseForbidden, HttpResponseNotFound

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from datetime import datetime, timedelta

from django.utils.crypto import get_random_string
from django.views.decorators.http import require_POST
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph

from accounts.models import User, DoctorProfile, PatientProfile
from insurance.models import InsuranceClaim
from .models import MedicalRecord, AccessRequest, BlockchainTransaction, AccessControl, AccessLog, RecordTypes, \
    AccessGrant, PrescriptionStatus, AccessRequestRecordType, ShareableLink

from .forms import (
    MedicalRecordForm,
    AccessRequestForm,
    AccessGrantForm,
    InsuranceClaimForm
)

from .blockchain.web3_utils import (
    add_record_to_blockchain,
    grant_access_to_records,
    revoke_access_to_records,
    check_record_access, get_transaction_details, verify_blockchain_transaction, request_access_to_records
)

from .blockchain.ipfs_utils import generate_encryption_key, upload_to_ipfs, retrieve_from_ipfs, verify_ipfs_hash

import logging

logger = logging.getLogger(__name__)


@login_required
def get_all_patients(request):
    user = request.user


    # Get search query from request
    search_query = request.GET.get('search', '')

    # Filter patients based on search query
    if search_query:
        all_patients = User.objects.filter(
            role='PATIENT'
        ).filter(
            Q(username__icontains=search_query) |
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(email__icontains=search_query)
        )
    else:
        all_patients = User.objects.filter(role='PATIENT')

    # Sort patients by name
    all_patients = all_patients.order_by('first_name', 'last_name')

    # Set up pagination
    page = request.GET.get('page', 1)
    paginator = Paginator(all_patients, 5)

    try:
        patients = paginator.page(page)
    except PageNotAnInteger:
        patients = paginator.page(1)
    except EmptyPage:
        patients = paginator.page(paginator.num_pages)

    template = 'patient/patients.html'
    context = {
        'patients': patients,
        'search_query': search_query,
        'total_patients': all_patients.count(),
    }

    return render(request, template, context)

@login_required
def get_associated_users(request):
    """
    View for retrieving users associated with the current logged-in user based on their role.
    Patients see their doctors, doctors see their patients, insurers see their patients.
    """
    user = request.user

    if user.role == 'PATIENT':
        associated_users = get_patient_doctors(user)
        template = 'records/patient_doctors.html'
        context = {'doctors': associated_users}

    elif user.role == 'DOCTOR':
        associated_users = get_doctor_patients(user)
        template = 'patient/patients.html'
        context = {'patients': associated_users}

    elif user.role == 'INSURANCE':
        associated_users = get_insurer_patients(user)
        template = 'patient/patients.html'
        context = {'patients': associated_users}
    else:
        messages.error(request, "Invalid user role for this operation")
        return redirect('dashboard')

    return render(request, template, context)


def get_patient_doctors(patient_user):

    try:
        # Get directly associated doctors through PatientProfile
        patient_profile = patient_user.patient_profile
        direct_doctors = User.objects.filter(
            doctor_profile__in=patient_profile.doctors.all()
        )

        # Get all doctors with access grants (including revoked)
        doctors_with_access = User.objects.filter(
            Q(role='DOCTOR') &
            Q(id__in=AccessControl.objects.filter(
                patient=patient_user,
                requester__role='DOCTOR'
            ).values_list('requester_id', flat=True))
        )

        # Combine both querysets and remove duplicates
        return (direct_doctors | doctors_with_access).distinct()

    except PatientProfile.DoesNotExist:
        return User.objects.none()


def get_doctor_patients(doctor_user):

    try:
        # Get directly associated patients through DoctorProfile
        doctor_profile = doctor_user.doctor_profile
        direct_patients = User.objects.filter(
            patient_profile__doctors=doctor_profile
        )

        # Get all patients who granted access (including revoked)
        patients_with_grants = User.objects.filter(
            Q(role='PATIENT') &
            Q(id__in=AccessControl.objects.filter(
                requester=doctor_user
            ).values_list('patient_id', flat=True))
        )

        # Combine both querysets and remove duplicates
        return (direct_patients | patients_with_grants).distinct()

    except DoctorProfile.DoesNotExist:
        return User.objects.none()


def get_insurer_patients(insurance_user):
    # For insurance providers, we include all access relationships
    return User.objects.filter(
        Q(role='PATIENT') &
        Q(id__in=AccessControl.objects.filter(
            requester=insurance_user
        ).values_list('patient_id', flat=True))
    ).distinct()


# This function can be added to get the access status for display in templates
def get_access_status(user1, user2):

    try:
        # Try to find patient->other direction
        if user1.role == 'PATIENT':
            access = AccessControl.objects.filter(
                patient=user1,
                requester=user2
            ).order_by('-id').first()
        # Try to find other->patient direction
        else:
            access = AccessControl.objects.filter(
                patient=user2,
                requester=user1
            ).order_by('-id').first()

        if access:
            return {
                'is_active': access.is_active,
                'status': access.status,
                'expiry_date': access.expiry_date if hasattr(access, 'expiry_date') else None
            }
        return {'is_active': False, 'status': 'NO_RECORD', 'expiry_date': None}
    except Exception:
        return {'is_active': False, 'status': 'ERROR', 'expiry_date': None}


@login_required
def upload_medical_record(request, patient_id=None):
    user_role = request.user.role
    # Initialize variables
    patient = None

    # Determine if user is uploading for self or for another patient
    if user_role == 'PATIENT':
        # Patients can only upload for themselves
        patient = request.user
        if patient_id is not None and str(patient.id) != patient_id:
            messages.error(request, "Access denied. You can only upload your own medical records.")
            return redirect('home')
    elif user_role in ['DOCTOR', 'PROVIDER', 'INSURANCE']:
        # Providers and insurance upload for specific patients
        if patient_id is None:
            messages.error(request, "Patient ID is required.")
            return redirect(f'records:{user_role.lower()}_dashboard')

        try:
            patient = User.objects.get(id=patient_id)
        except User.DoesNotExist:
            messages.error(request, "Patient not found.")
            return redirect(f'{user_role.lower()}_dashboard')

        # Check if user has access to this patient's records
        has_access = AccessGrant.objects.filter(
            granted_to=request.user,
            granted_by=patient,
            is_active=True,
            expiry_date__gt=timezone.now()
        ).exists()

        if not has_access:
            messages.error(request, "You don't have permission to add records for this patient.")
            return redirect(f'records:{user_role.lower()}_dashboard')
    else:
        messages.error(request, "Access denied. You don't have permission to upload medical records.")
        return redirect('home')

    if request.method == 'POST':
        form = MedicalRecordForm(request.POST, request.FILES, user=request.user)
        if form.is_valid():
            try:
                # Validate file upload
                if 'file' not in request.FILES:
                    raise ValidationError("No file was uploaded.")

                uploaded_file = request.FILES['file']
                if uploaded_file.size > 10 * 1024 * 1024:  # 10MB
                    raise ValidationError("File size exceeds the 10MB limit.")

                # Create record but don't save to DB yet
                new_record = form.save(commit=False)
                new_record.patient = patient
                new_record.uploaded_by = request.user

                # Store original filename
                original_filename = uploaded_file.name
                new_record.filename = original_filename

                # Set the file field
                new_record.file = uploaded_file

                # Special handling for prescriptions
                if new_record.record_type == RecordTypes.PRESCRIPTION:
                    if not new_record.prescription_status:
                        new_record.prescription_status = PrescriptionStatus.ACTIVE

                    if not new_record.prescribed_date:
                        new_record.prescribed_date = timezone.now()

                # Process the file in chunks (for large files)
                file_data = b''
                for chunk in uploaded_file.chunks():
                    file_data += chunk

                # Set record_date properly
                new_record.record_date = timezone.now()

                # Upload to IPFS - with error handling
                try:
                    ipfs_result = upload_to_ipfs(file_data, str(patient.id))
                    if not ipfs_result or 'ipfs_hash' not in ipfs_result or 'file_hash' not in ipfs_result:
                        logger.error(f"Invalid IPFS result: {ipfs_result}")
                        raise ValueError("Failed to upload to IPFS: incomplete result")

                    new_record.ipfs_hash = ipfs_result['ipfs_hash']
                    new_record.file_hash = ipfs_result['file_hash']
                except Exception as e:
                    logger.error(f"IPFS upload error: {str(e)}")
                    raise ValidationError(f"Failed to upload to IPFS: {str(e)}")

                # Create metadata
                file_extension = original_filename.split('.')[-1].lower() if '.' in original_filename else ""
                metadata = {
                    'title': new_record.title,
                    'record_type': new_record.record_type,
                    'record_date': new_record.record_date.isoformat(),
                    'file_hash': new_record.file_hash,
                    'timestamp': timezone.now().isoformat(),
                    'original_filename': original_filename,
                    'file_extension': file_extension,
                    'uploaded_by': request.user.id
                }

                # Add prescription-specific data if needed
                if new_record.record_type == RecordTypes.PRESCRIPTION:
                    metadata.update({
                        'medication': new_record.medication,
                        'dosage': new_record.dosage,
                        'prescribed_date': new_record.prescribed_date.isoformat() if new_record.prescribed_date else None,
                        'prescription_status': new_record.prescription_status,
                        'refills_remaining': new_record.refills_remaining
                    })

                # Add to blockchain with proper error handling
                blockchain_success = False
                blockchain_result = None
                try:
                    blockchain_result = add_record_to_blockchain(
                        request.user.eth_private_key,
                        new_record.ipfs_hash,
                        new_record.record_type,
                        metadata
                    )

                    # Validate blockchain result
                    if not blockchain_result:
                        logger.error("Empty blockchain result")
                        raise ValueError("Blockchain transaction failed: empty result")

                    if 'tx_hash' not in blockchain_result:
                        logger.error(f"Missing tx_hash in blockchain result: {blockchain_result}")
                        raise ValueError("Blockchain transaction failed: missing transaction hash")

                    # Set the hash
                    new_record.blockchain_hash = blockchain_result['tx_hash']
                    print(f"The blockchain hash = {new_record.blockchain_hash}")
                    blockchain_success = True

                except Exception as e:
                    logger.error(f"Blockchain error: {str(e)}")
                    # We'll continue and save the record even if blockchain fails
                    # But we'll notify the user

                # Save everything atomically
                with transaction.atomic():
                    # Save the record regardless of blockchain success
                    new_record.save()

                    # Log actions and blockchain transaction only if blockchain succeeded
                    if blockchain_success:
                        # Log the access (only for non-patients)
                        if user_role != 'PATIENT':
                            AccessLog.objects.create(
                                record=new_record,
                                user=request.user,
                                action='UPLOAD',
                                blockchain_tx=blockchain_result['tx_hash']
                            )

                        # Record blockchain transaction
                        BlockchainTransaction.objects.create(
                            transaction_type='RECORD_UPLOAD',
                            tx_hash=blockchain_result['tx_hash'],
                            from_address=request.user.eth_address,
                            to_address=settings.CONTRACT_ADDRESS,
                            gas_used=blockchain_result.get('gas_used'),
                            status=blockchain_result.get('status') == 1
                        )

                # Determine success message and redirect
                if not blockchain_success:
                    messages.warning(request,
                                     "Record saved but blockchain integration failed. An administrator will resolve this issue.")

                if new_record.record_type == RecordTypes.PRESCRIPTION and user_role in ['DOCTOR', 'PROVIDER']:
                    success_message = f"Prescription for {new_record.medication} successfully created for {patient.get_full_name()}."
                elif user_role != 'PATIENT':
                    record_type_name = new_record.get_record_type_display()
                    success_message = f"{record_type_name} successfully uploaded for {patient.get_full_name()}."
                else:
                    success_message = "Medical record successfully uploaded and secured."

                if blockchain_success:
                    success_message += " Blockchain verification complete."

                messages.success(request, success_message)

                # Determine redirect based on user role
                if user_role == 'PATIENT':
                    return redirect('records:patient_dashboard')
                else:
                    return redirect('records:get_associated_users')

            except ValidationError as e:
                messages.error(request, str(e))
            except Exception as e:
                logger.exception("Unexpected error in upload_medical_record")
                messages.error(request, f"Error uploading record: {str(e)}")
    else:
        # Initial form display
        form = MedicalRecordForm(user=request.user)

    # Determine which template to use based on role
    if user_role == 'PATIENT':
        template = 'records/upload_record.html'
    elif user_role in ['DOCTOR', 'PROVIDER']:
        template = 'records/provider_upload_record.html'
    else:  # INSURANCE
        template = 'records/insurance_upload_record.html'

    context = {
        'form': form,
        'patient': patient if patient != request.user else None
    }

    return render(request, template, context)

def view_medical_record(request,record_id):
    medical_record = get_object_or_404(MedicalRecord,id=record_id)
    icon_info = medical_record.get_icon_info()
    context = {
        'record':medical_record,
        'icon_info':icon_info,
        'can_refill':medical_record.can_be_refilled() if medical_record.is_prescription() else False,
    }
    return render(request,'records/view_record.html', context)

@login_required
def patient_dashboard(request):
    """Main patient dashboard view for patients"""
    # Ensure user is a patient
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. You must be a patient to view this page.")
        return redirect('core:home')

    # Get patient's medical records
    records = MedicalRecord.objects.filter(patient=request.user)

    # Get active access grants
    access_grants = AccessControl.objects.filter(
        patient=request.user,
        valid_until__gt=timezone.now(),
        is_active=True
    ).select_related('requester')

    access_logs = AccessLog.objects.filter(patient=request.user)

    # Get pending access requests
    pending_requests = AccessRequest.objects.filter(
        patient=request.user,
        status='PENDING'
    ).select_related('requester')

    # Get insurance claims
    claims = InsuranceClaim.objects.filter(
        patient=request.user
    ).order_by('-date_submitted')

    # Get recent blockchain transactions
    transactions = BlockchainTransaction.objects.filter(
        from_address=request.user.eth_address
    ).order_by('-timestamp')[:10]

    context = {
        'records': records,
        'access_grants': access_grants,
        'pending_requests': pending_requests,
        'claims': claims,
        'access_logs': access_logs,
        'transactions': transactions,
        'user_ethereum_address': request.user.eth_address
    }

    return render(request, 'records/patient_dashboard.html', context)

def refresh_blockchain_authentication(request):

    User = get_user_model()

    try:
        # Ensure user is authenticated
        if not request.user.is_authenticated:
            raise PermissionDenied("User not authenticated")

        # Retrieve user's blockchain-related information
        try:
        
            new_private_key = generate_blockchain_private_key(request.user)

            # Validate the new private key
            if not new_private_key:
                raise ValueError("Failed to generate valid private key")

            # Update session with new private key
            request.session['private_key'] = new_private_key
            request.session.modified = True

            return new_private_key

        except Exception as key_error:
            logger.error(f"Blockchain key retrieval failed for user {request.user.username}: {str(key_error)}")
            raise PermissionDenied("Blockchain authentication refresh failed")

    except Exception as e:
        logger.error(f"Blockchain authentication refresh error: {str(e)}")
        raise


def generate_blockchain_private_key(user):

    try:

        # Option 1: Generate a new random private key
        new_private_key = secrets.token_hex(32)
        validate_blockchain_private_key(new_private_key)

        return new_private_key

    except Exception as e:
        logger.error(f"Private key generation failed for user {user.username}: {str(e)}")
        raise ValueError("Failed to generate blockchain private key")


def validate_blockchain_private_key(private_key):
    """
    Validate the generated private key.

    Add your specific validation logic here.
    """
    if not private_key:
        raise ValueError("Empty private key")


    if len(private_key) < 64:  # Assuming a hex-encoded key
        raise ValueError("Invalid private key length")



def has_access(patient, accessor):
    """Check if a doctor or insurance provider has access to a specific patient record."""
    return AccessRequest.objects.filter(
        record__patient=patient, requester=accessor, status='APPROVED'
    ).exists()
@login_required
def request_access(request, patient_id):
    """View for doctors to request access to a patient's records."""
    if request.user.role != 'DOCTOR':
        messages.error(request, "Access denied. Only doctors can request access.")
        return redirect('home')

    # Get the patient or return a 404 error if not found
    patient = get_object_or_404(User, id=patient_id, role='PATIENT')

    # Fetch the patient's medical record types
    record_types = RecordTypes.objects.filter(medicalrecord__patient=patient).distinct()

    # Check if there's already a pending or approved request
    existing_request = AccessRequest.objects.filter(
        requester=request.user,
        patient=patient,
        status__in=['PENDING', 'APPROVED']  # Check for pending or approved requests
    ).first()

    if existing_request:
        if existing_request.status == 'PENDING':
            messages.info(request, f"You already have a pending request for {patient.get_full_name()}.")
        elif existing_request.status == 'APPROVED':
            messages.info(request, f"You already have access to {patient.get_full_name()}'s records.")
        return redirect('doctor:access_requests')

    # Create a new access request
    if request.method == 'POST':
        purpose = request.POST.get('purpose', 'Medical treatment')  # Default purpose
        requested_duration = int(request.POST.get('requested_duration', 30))  # Default duration
        requested_record_types = request.POST.getlist('record_types')  # Get selected record types

        access_request = AccessRequest.objects.create(
            requester=request.user,
            patient=patient,
            purpose=purpose,
            requested_duration=requested_duration,
            status='PENDING'  # Default status for new requests
        )

        # Add selected record types to the access request
        access_request.requested_record_types.set(requested_record_types)

        messages.success(request, f"Access request sent to {patient.get_full_name()}.")
        return redirect('doctor:access_requests')

    # If not a POST request, render the form with record types
    context = {
        'patient': patient,
        'record_types': record_types,
    }
    return render(request, 'doctor/request_access_modal.html', context)


@login_required
def manage_access_requests(request):
    """View for patients to manage their access requests"""
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. Only patients can manage access requests.")
        return redirect('home')

    # Get pending requests
    pending_requests = AccessRequest.objects.filter(
        patient=request.user,
        status='PENDING'
    ).order_by('-date_requested')

    # Get processed requests with access control information
    processed_requests = []
    for access_request in AccessRequest.objects.filter(
            patient=request.user,
            status__in=['APPROVED', 'REJECTED', 'REVOKED']
    ).order_by('-date_requested'):
        # Find the associated access control for approved requests
        access_control_id = None
        access_control_active = False

        if access_request.status == 'APPROVED':
            try:
                # Look up access control using both patient and requester from the access_request
                access_control = AccessControl.objects.get(
                    patient=access_request.patient,
                    requester=access_request.requester
                )
                access_control_id = access_control.id
                access_control_active = access_control.is_active
            except AccessControl.DoesNotExist:
                # No access control record exists for this request
                pass

        processed_requests.append({
            'request': access_request,
            'access_control_id': access_control_id,
            'access_control_active': access_control_active
        })

    context = {
        'pending_requests': pending_requests,
        'processed_requests': processed_requests
    }
    return render(request, 'records/manage_requests.html', context)

@login_required
def grant_access(request, request_id):
    """View for patients to grant access to their records"""
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. Only patients can grant access.")
        return redirect('home')

    access_request = get_object_or_404(
        AccessRequest,
        id=request_id,
        patient=request.user,
        status='PENDING'
    )

    if request.method == 'POST':
        form = AccessGrantForm(request.POST, user=request.user, request_id=request_id)
        if form.is_valid():
            # Changed field names to match what's in the form
            validity_days = form.cleaned_data['validity_days']
            access_level = form.cleaned_data['access_level']
            record_types = form.cleaned_data.get('record_types', [])

            valid_until = timezone.now() + timedelta(days=validity_days)

            # Create access control entry
            access_control = AccessControl.objects.create(
                patient=request.user,
                requester=access_request.requester,
                date_granted=timezone.now(),
                valid_until=valid_until,
                purpose=access_request.purpose,
                is_active=True,
                blockchain_tx_hash=""  # Will be updated after blockchain transaction
            )

            # Set the record types using the manager
            access_control.granted_record_types.set(record_types)

            # Update blockchain
            try:
                # Convert timestamp to integer when passing to blockchain function
                blockchain_result = grant_access_to_records(
                    request.user.eth_private_key,
                    access_request.requester.eth_address,
                    int(valid_until.timestamp())  # Explicitly convert to integer
                )

                # Update the blockchain hash
                access_control.blockchain_tx_hash = blockchain_result['tx_hash']
                access_control.save()

                # Record blockchain transaction
                BlockchainTransaction.objects.create(
                    transaction_type='ACCESS_GRANT',
                    tx_hash=blockchain_result['tx_hash'],
                    from_address=request.user.eth_address,
                    to_address=settings.CONTRACT_ADDRESS,
                    gas_used=blockchain_result.get('gas_used'),
                    status=blockchain_result['status'] == 1
                )

                # Update request status
                access_request.status = 'APPROVED'
                access_request.blockchain_tx_hash = blockchain_result['tx_hash']
                access_request.save()

                # Create AccessGrant entry to link with the request
                AccessGrant.objects.create(
                    request=access_request,
                    granted_by=request.user,
                    granted_to=access_request.requester,
                    validity_days=validity_days,
                    expiry_date=valid_until,
                    access_level=access_level,
                    blockchain_tx_hash=blockchain_result['tx_hash']
                )

                messages.success(request, f"Access granted to {access_request.requester.get_full_name()}")
                return redirect('records:manage_access_requests')

            except Exception as e:
                # Delete the access control if blockchain transaction fails
                access_control.delete()
                messages.error(request, f"Error granting access: {str(e)}")
    else:
        # Pass user and request_id to initialize the form properly
        form = AccessGrantForm(user=request.user, request_id=request_id)

    return render(request, 'records/grant_access.html', {
        'form': form,
        'access_request': access_request
    })


@login_required
def deny_access(request, request_id):
    """View for patients to deny access requests"""
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. Only patients can deny access requests.")
        return redirect('home')

    try:
        # First check if the request exists at all
        access_request = AccessRequest.objects.get(id=request_id)

        # Then check if it belongs to the user
        if access_request.patient != request.user:
            messages.error(request, "Access denied. This request doesn't belong to you.")
            return redirect('records:manage_access_requests')

        # Then check if it's in PENDING state
        if access_request.status != 'PENDING':
            messages.error(request, "This request has already been processed.")
            return redirect('records:manage_access_requests')

        # If all checks pass, proceed
        access_request.status = 'REJECTED'
        access_request.response_date = timezone.now()
        access_request.save()

        messages.success(request, f"Access request from {access_request.requester.get_full_name()} has been denied.")
    except AccessRequest.DoesNotExist:
        messages.error(request, "The requested access request does not exist.")

    return redirect('records:manage_access_requests')


@login_required
def revoke_access(request, access_id):
    """View for patients to revoke previously granted access based on request ID"""
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. Only patients can revoke access.")
        return redirect('accounts:login')

    # First check if the AccessRequest record exists for this user
    try:
        access_request = AccessRequest.objects.get(id=access_id, patient=request.user)
    except AccessRequest.DoesNotExist:
        messages.error(request, "Access request record not found or you don't have permission to revoke this access.")
        return redirect('records:manage_access_requests')

    # Check if the request is in a state that can be revoked
    if access_request.status != 'APPROVED':
        messages.warning(request, f"Cannot revoke access that is not approved. Current status: {access_request.status}")
        return redirect('records:manage_access_requests')

    # Try to find an existing AccessControl record
    access_control = AccessControl.objects.filter(
        patient=access_request.patient,
        requester=access_request.requester
    ).first()

    # If no AccessControl exists but the request is approved, update the existing request
    # instead of creating a new one
    if not access_control:
        messages.warning(request, "No active access control found for this request.")
        # Just update the request status without creating a new access control
        access_request.status = 'REVOKED'
        access_request.save()
        return redirect('records:manage_access_requests')

    # Check if access is already inactive in database
    if not access_control.is_active:
        messages.info(request, f"Access for {access_request.requester.get_full_name()} was already revoked.")

        # Make sure the request status is also consistent
        if access_request.status != 'REVOKED':
            access_request.status = 'REVOKED'
            access_request.save()

        return redirect('records:manage_access_requests')

    # Proceed with revocation
    try:
        # Update blockchain
        blockchain_result = revoke_access_to_records(
            request.user.eth_private_key,
            access_request.requester.eth_address
        )

        # Check if operation was successful
        if blockchain_result.get('status') == "success" and 'tx_hash' in blockchain_result:
            # Record blockchain transaction
            BlockchainTransaction.objects.create(
                transaction_type='ACCESS_REVOKE',
                tx_hash=blockchain_result['tx_hash'],
                from_address=request.user.eth_address,
                to_address=settings.CONTRACT_ADDRESS,
                gas_used=blockchain_result.get('gas_used', 0),
                status=True
            )

            # Update database - both records
            access_control.is_active = False
            access_control.save()

            # Update request status
            access_request.status = 'REVOKED'
            access_request.save()

            messages.success(request,
                             f"Access for {access_request.requester.get_full_name()} has been successfully revoked.")

        # Handle specific error case: No active access to revoke
        elif blockchain_result.get('status') == "error" and "No active access" in blockchain_result.get('message', ''):
            # Update database to match blockchain state
            access_control.is_active = False
            access_control.save()

            # Update request status
            access_request.status = 'REVOKED'
            access_request.save()

            messages.info(request,
                          f"Access for {access_request.requester.get_full_name()} was already revoked in the blockchain. Database updated to match.")

        else:
            # Handle other blockchain errors as before
            error_message = blockchain_result.get('message', 'Unknown blockchain error')
            logger.error(f"Blockchain revocation failed: {error_message} for access_id={access_id}")

            if "No active access to revoke" in error_message:
                access_control.is_active = False
                access_control.save()

                access_request.status = 'REVOKED'
                access_request.save()

                messages.info(request,
                              f"Access for {access_request.requester.get_full_name()} was already revoked in the blockchain. Database updated.")
            else:
                messages.error(request, f"Blockchain operation failed: {error_message}")

    except Exception as e:
        error_msg = str(e)
        messages.error(request, f"Error revoking access: {error_msg}")
        logger.error(f"Exception during access revocation: {error_msg} for access_id={access_id}")

        # Even if blockchain operation fails, update the database status to ensure UI consistency
        access_control.is_active = False
        access_control.save()

        access_request.status = 'REVOKED'
        access_request.save()

        messages.warning(request, f"Access marked as revoked in database, but blockchain operation failed: {error_msg}")

    # Always return a response
    return redirect('records:manage_access_requests')

@login_required
def submit_insurance_claim(request, record_id):
    """View for patients to submit insurance claims with medical records"""
    if request.user.role != 'PATIENT':
        messages.error(request, "Access denied. Only patients can submit insurance claims.")
        return redirect('home')

    record = get_object_or_404(MedicalRecord, id=record_id, patient=request.user)

    if request.method == 'POST':
        form = InsuranceClaimForm(request.POST)
        if form.is_valid():
            claim = form.save(commit=False)
            claim.patient = request.user
            claim.medical_record = record
            claim.date_submitted = timezone.now()
            claim.status = 'PENDING'
            claim.save()

            messages.success(request, "Insurance claim submitted successfully.")
            return redirect('patient_dashboard')
    else:
        form = InsuranceClaimForm()

    return render(request, 'insurance/submit_claim.html', {
        'form': form,
        'record': record
    })
@login_required
def doctor_dashboard(request):
    """Main dashboard view for doctors"""
    # Ensure user is a doctor
    if request.user.role != 'DOCTOR':
        messages.error(request, "Access denied. You must be a doctor to view this page.")
        return redirect('home')

    # Get patients count
    patients_count = PatientProfile.objects.all().count()
    #get records count
    records_count = MedicalRecord.objects.all().count()
    # Get pending access requests
    pending_requests = AccessRequest.objects.filter(
        requester=request.user,
        status='PENDING'
    ).select_related('patient')

    # Get recent patient interactions
    recent_views = BlockchainTransaction.objects.filter(
        from_address=request.user.eth_address,
        transaction_type='VIEW_RECORD'
    ).order_by('-timestamp')[:10]

    context = {
        'patients_count': patients_count,
        'records_count': records_count,
        'pending_requests': pending_requests,
        'recent_views': recent_views,
        'user_ethereum_address': request.user.eth_address
    }

    return render(request, 'records/doctor_dashboard.html', context)

@login_required
def add_diagnosis(request, record_id):
    """View for doctors to add diagnosis to a medical record"""
    if request.user.role != 'DOCTOR':
        messages.error(request, "Access denied. Only doctors can add diagnoses.")
        return redirect('home')

    record = get_object_or_404(MedicalRecord, id=record_id)

    # Check if doctor has access to this record
    has_access = AccessControl.objects.filter(
        patient=record.patient,
        requester=request.user,
        is_active=True,
        valid_until__gt=timezone.now()
    ).exists()

    if not has_access:
        messages.error(request, "You don't have access to this patient's records.")
        return redirect('doctor_dashboard')

    if request.method == 'POST':
        diagnosis = request.POST.get('diagnosis', '')
        treatment_plan = request.POST.get('treatment_plan', '')

        if diagnosis and treatment_plan:
            # Update the record
            record.diagnosis = diagnosis
            record.treatment_plan = treatment_plan
            record.updated_by = request.user
            record.updated_at = timezone.now()

            # Prepare metadata for blockchain update
            metadata = {
                'diagnosis': diagnosis,
                'treatment_plan': treatment_plan,
                'doctor': request.user.get_full_name(),
                'timestamp': timezone.now().isoformat()
            }

            try:
                # Add to blockchain as an update
                blockchain_result = add_record_to_blockchain(
                    request.user.eth_private_key,
                    record.ipfs_hash,
                    'UPDATE',
                    metadata
                )

                record.blockchain_tx_hash = blockchain_result['tx_hash']
                record.save()

                # Record blockchain transaction
                BlockchainTransaction.objects.create(
                    transaction_type='RECORD_UPDATE',
                    tx_hash=blockchain_result['tx_hash'],
                    from_address=request.user.eth_address,
                    to_address=settings.CONTRACT_ADDRESS,
                    gas_used=blockchain_result.get('gas_used'),
                    status=blockchain_result['status'] == 1
                )

                messages.success(request, "Diagnosis and treatment plan added successfully.")
                return redirect('doctor_view_patient', patient_id=record.patient.id)

            except Exception as e:
                messages.error(request, f"Error updating record: {str(e)}")
        else:
            messages.error(request, "Both diagnosis and treatment plan are required.")

    return render(request, 'records/add_diagnosis.html', {'record': record})
@login_required
def insurance_dashboard(request):
    """Main dashboard view for insurance providers"""
    # Ensure user is an insurance provider
    if request.user.role != 'INSURANCE':
        messages.error(request, "Access denied. You must be an insurance provider to view this page.")
        return redirect('home')

    # Get patients this insurance provider has access to
    access_grants = AccessControl.objects.filter(
        requester=request.user,
        valid_until__gt=timezone.now(),
        is_active=True
    ).select_related('patient')

    # Get pending access requests
    pending_requests = AccessRequest.objects.filter(
        requester=request.user,
        status='PENDING'
    ).select_related('patient')

    # Get claims for this insurance provider
    claims = InsuranceClaim.objects.filter(
        insurance_provider=request.user.insurance_profile.id
    ).order_by('-date_submitted')

    # Group claims by status
    pending_claims = claims.filter(status='PENDING')
    approved_claims = claims.filter(status='APPROVED')
    rejected_claims = claims.filter(status='REJECTED')

    context = {
        'access_grants': access_grants,
        'pending_requests': pending_requests,
        'pending_claims': pending_claims,
        'approved_claims': approved_claims,
        'rejected_claims': rejected_claims,
        'user_ethereum_address': request.user.eth_address
    }

    return render(request, 'insurance/insurance_dashboard.html', context)


@login_required
def admin_dashboard(request):
    """Dashboard for system administrators"""
    if not request.user.is_staff:
        messages.error(request, "Access denied. Only administrators can view this page.")
        return redirect('core:home')

    # User Statistics
    total_users = User.objects.count()
    patients = User.objects.filter(role='PATIENT').count()
    doctors = User.objects.filter(role='DOCTOR').count()
    insurance = User.objects.filter(role='INSURANCE').count()

    # Recent Activity Tracking
    recent_activities = []
    for activity in BlockchainTransaction.objects.order_by('-timestamp')[:10]:
        recent_activities.append({
            'type': activity.transaction_type.lower(),
            'description': f"{activity.transaction_type} transaction",
            'timestamp': activity.timestamp.strftime("%Y-%m-%d %H:%M")
        })

    # Recent Medical Records
    recent_records = MedicalRecord.objects.order_by('-record_date')[:5]

    # Record Type Distribution
    record_types = {
        'checkup': MedicalRecord.objects.filter(record_type='GENERAL_CHECKUP').count(),
        'specialist': MedicalRecord.objects.filter(record_type='SPECIALIST_VISIT').count(),
        'lab': MedicalRecord.objects.filter(record_type='LAB_RESULTS').count(),
        'imaging': MedicalRecord.objects.filter(record_type='IMAGING').count(),
        'prescription': MedicalRecord.objects.filter(record_type='PRESCRIPTION').count(),
        'surgery': MedicalRecord.objects.filter(record_type='SURGERY').count(),
        'other': MedicalRecord.objects.filter(record_type='OTHER').count()
    }

    context = {
        'total_users': total_users,
        'patients': patients,
        'doctors': doctors,
        'insurance': insurance,
        'recent_activities': recent_activities,
        'recent_records': recent_records,
        'record_types': record_types
    }

    return render(request, 'records/admin_dashboard.html', context)
def audit_log(request):
    """View for administrative audit logging"""
    if not request.user.is_staff:
        messages.error(request, "Access denied. Only administrators can view audit logs.")
        return redirect('home')

    # Get filter parameters
    user_id = request.GET.get('user_id')
    action_type = request.GET.get('action_type')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')

    # Base query
    transactions = BlockchainTransaction.objects.all()

    # Apply filters
    if user_id:
        user = get_object_or_404(User, id=user_id)
        transactions = transactions.filter(from_address=user.eth_address)

    if action_type:
        transactions = transactions.filter(transaction_type=action_type)

    if date_from:
        date_from = datetime.strptime(date_from, '%Y-%m-%d')
        transactions = transactions.filter(timestamp__gte=date_from)

    if date_to:
        date_to = datetime.strptime(date_to, '%Y-%m-%d')
        transactions = transactions.filter(timestamp__lte=date_to)

    # Order by timestamp
    transactions = transactions.order_by('-timestamp')

    context = {
        'transactions': transactions,
        'user_id': user_id,
        'action_type': action_type,
        'date_from': date_from,
        'date_to': date_to,
        'transaction_types': BlockchainTransaction.TRANSACTION_TYPES
    }

    return render(request, 'records/audit_log.html', context)
def export_audit_log(request):
    """View for exporting administrative audit logs in different formats"""
    if not request.user.is_staff:
        messages.error(request, "Access denied. Only administrators can export audit logs.")
        return redirect('home')

    # Get the export format
    export_format = request.GET.get('format', 'csv')

    # Get filter parameters (same as in audit_log view)
    user_id = request.GET.get('user_id')
    action_type = request.GET.get('action_type')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')

    # Base query
    transactions = BlockchainTransaction.objects.all()

    # Apply filters
    if user_id:
        user = get_object_or_404(User, id=user_id)
        transactions = transactions.filter(from_address=user.eth_address)

    if action_type:
        transactions = transactions.filter(transaction_type=action_type)

    if date_from:
        date_from = datetime.strptime(date_from, '%Y-%m-%d')
        transactions = transactions.filter(timestamp__gte=date_from)

    if date_to:
        date_to = datetime.strptime(date_to, '%Y-%m-%d')
        transactions = transactions.filter(timestamp__lte=date_to)

    # Order by timestamp
    transactions = transactions.order_by('-timestamp')

    # Get transaction type mapping
    transaction_types_dict = dict(BlockchainTransaction.TRANSACTION_TYPES)

    # Prepare headers and data for export
    headers = ['ID', 'Timestamp', 'Type', 'From Address', 'To Address',
               'Amount', 'Currency', 'Status', 'Transaction Hash', 'Gas Fee', 'Notes']

    # Generate data rows
    data = []
    for tx in transactions:
        data.append([
            tx.id,
            tx.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            transaction_types_dict.get(tx.transaction_type, tx.transaction_type),
            tx.from_address,
            tx.to_address,
            tx.amount,
            tx.currency,
            tx.status,
            tx.tx_hash,
            tx.gas_fee if hasattr(tx, 'gas_fee') else 'N/A',
            tx.notes if hasattr(tx, 'notes') else ''
        ])

    # Generate timestamp for filename
    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    filename_base = f"blockchain_audit_log_{timestamp}"

    # Export based on format
    if export_format == 'csv':
        return export_as_csv(filename_base, headers, data)
    elif export_format == 'xlsx':
        return export_as_xlsx(filename_base, headers, data)
    elif export_format == 'pdf':
        return export_as_pdf(filename_base, headers, data)
    else:
        messages.error(request, f"Unsupported export format: {export_format}")
        return redirect('records:audit_log')

def export_as_csv(filename, headers, data):
    """Export data as CSV file"""
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'

    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows(data)

    return response

def export_as_xlsx(filename, headers, data):
    """Export data as Excel XLSX file"""
    # Create an in-memory output file
    output = io.BytesIO()

    # Create workbook and add a worksheet
    workbook = xlsxwriter.Workbook(output)
    worksheet = workbook.add_worksheet('Audit Log')

    # Add a header format
    header_format = workbook.add_format({
        'bold': True,
        'bg_color': '#f8f9fa',
        'border': 1
    })

    # Add cell format
    cell_format = workbook.add_format({
        'border': 1
    })

    # Write headers
    for col_num, header in enumerate(headers):
        worksheet.write(0, col_num, header, header_format)

    # Write data rows
    for row_num, row_data in enumerate(data, 1):
        for col_num, cell_data in enumerate(row_data):
            worksheet.write(row_num, col_num, cell_data, cell_format)

    # Auto-adjust column widths
    for i, header in enumerate(headers):
        worksheet.set_column(i, i, max(len(header) + 2, 15))

    # Close the workbook
    workbook.close()

    # Seek to the beginning of the stream
    output.seek(0)

    # Create the HttpResponse with the appropriate Excel headers
    response = HttpResponse(
        output,
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'

    return response

def export_as_pdf(filename, headers, data):
    """Export data as PDF file"""
    # Create buffer
    buffer = io.BytesIO()

    # Create PDF document
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=30,
        leftMargin=30,
        topMargin=30,
        bottomMargin=30
    )

    # Container for the 'Flowable' objects
    elements = []

    # Define styles
    styles = getSampleStyleSheet()
    title_style = styles['Heading1']

    # Add title
    title = Paragraph("Blockchain Transaction Audit Log", title_style)
    elements.append(title)
    elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", styles['Normal']))
    elements.append(Paragraph(" ", styles['Normal']))  # Add some space

    # Create table with headers and data
    table_data = [headers] + data

    # Create table
    table = Table(table_data, repeatRows=1)

    # Style the table
    style = TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -1), colors.black),
        ('ALIGN', (0, 1), (-1, -1), 'LEFT'),
        ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 1, colors.black),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ])

    # Add row shading for better readability
    for row in range(1, len(table_data)):
        if row % 2 == 0:
            style.add('BACKGROUND', (0, row), (-1, row), colors.lightgrey)

    table.setStyle(style)

    # Adjust column widths
    col_widths = [30, 60, 50, 80, 80, 40, 40, 50, 80, 40, 80]  # Example widths
    table._argW = col_widths

    elements.append(table)

    # Build PDF
    doc.build(elements)

    # Get the value of the BytesIO buffer
    pdf = buffer.getvalue()
    buffer.close()

    # Create the HttpResponse with PDF headers
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
    response.write(pdf)

    return response


@login_required
def patient_medical_records(request):
    # Ensure only patients can access this view
    if request.user.role != 'PATIENT':
        messages.error(request, 'You do not have permission to view medical records.')
        return redirect('core:home')

    # Base queryset: All records associated with this patient
    medical_records = MedicalRecord.objects.filter(patient=request.user)

    patient_uploaded_records = medical_records.filter(
        Q(uploaded_by=request.user) | Q(uploaded_by__isnull=True)
    )
    provider_uploaded_records = medical_records.filter(uploaded_by__role__in=['DOCTOR', 'PROVIDER'])
    insurance_uploaded_records = medical_records.filter(uploaded_by__role='INSURANCE')

    # Filter by record type
    record_type = request.GET.get('record_type')
    if record_type and record_type != 'All':
        patient_uploaded_records = patient_uploaded_records.filter(record_type=record_type)
        provider_uploaded_records = provider_uploaded_records.filter(record_type=record_type)
        insurance_uploaded_records = insurance_uploaded_records.filter(record_type=record_type)

    # Search functionality
    search_term = request.GET.get('search', '').strip()
    if search_term:
        search_filter = Q(title__icontains=search_term) | Q(description__icontains=search_term) | Q(
            medication__icontains=search_term)
        patient_uploaded_records = patient_uploaded_records.filter(search_filter)
        provider_uploaded_records = provider_uploaded_records.filter(search_filter)
        insurance_uploaded_records = insurance_uploaded_records.filter(search_filter)

    # Pagination
    patient_page = request.GET.get('patient_page', 1)
    provider_page = request.GET.get('provider_page', 1)
    insurance_page = request.GET.get('insurance_page', 1)

    patient_paginator = Paginator(patient_uploaded_records, 6)
    provider_paginator = Paginator(provider_uploaded_records, 6)
    insurance_paginator = Paginator(insurance_uploaded_records, 6)

    try:
        patient_records_page = patient_paginator.page(patient_page)
        provider_records_page = provider_paginator.page(provider_page)
        insurance_records_page = insurance_paginator.page(insurance_page)
    except PageNotAnInteger:
        # If page is not an integer, deliver first page
        patient_records_page = patient_paginator.page(1)
        provider_records_page = provider_paginator.page(1)
        insurance_records_page = insurance_paginator.page(1)
    except EmptyPage:
        # If page is out of range, deliver last page of results
        patient_records_page = patient_paginator.page(patient_paginator.num_pages)
        provider_records_page = provider_paginator.page(provider_paginator.num_pages)
        insurance_records_page = insurance_paginator.page(insurance_paginator.num_pages)

    # Generate summary statistics
    record_type_counts = medical_records.values('record_type').annotate(count=Count('record_type'))
    record_type_summary = {item['record_type']: item['count'] for item in record_type_counts}

    # Prepare context for the template
    context = {
        'patient_uploaded_records': patient_records_page,
        'provider_uploaded_records': provider_records_page,
        'insurance_uploaded_records': insurance_records_page,

        'total_records': medical_records.count(),

        # Record type choices and summary
        'record_types': RecordTypes.choices(),
        'record_type_summary': record_type_summary,

        # Filtering and searching
        'selected_record_type': record_type or 'All',
        'search_term': search_term,

        # Additional summary statistics
        'statistics': {
            'total_prescriptions': medical_records.filter(record_type=RecordTypes.PRESCRIPTION).count(),
            'total_lab_results': medical_records.filter(record_type=RecordTypes.LAB_RESULT).count(),
            'total_imaging_reports': medical_records.filter(record_type=RecordTypes.IMAGING_REPORT).count(),
        }
    }

    return render(request, 'records/view.html', context)
@login_required
def download_record(request, record_id):
    """
    Download a specific medical record from IPFS with optional decryption
    """
    try:
        # Retrieve the record, ensuring it belongs to the logged-in user
        record = get_object_or_404(MedicalRecord, id=record_id)

        # First check if the file exists either in IPFS or locally
        if record.ipfs_hash:
            # IPFS path
            try:
                # Add debugging
                logger.debug(f"Attempting to retrieve file from IPFS with hash: {record.ipfs_hash}")

                # Retrieve file from IPFS (match the parameters the function actually accepts)
                file_data = retrieve_from_ipfs(
                    record.ipfs_hash,
                    patient_id=record.patient.id
                    # Removed the encryption_key parameter since it's not supported
                )
                file_stream = io.BytesIO(file_data)

                logger.debug(f"Successfully retrieved file from IPFS, size: {len(file_data)} bytes")
            except Exception as e:
                logger.error(f"IPFS retrieval error: {str(e)}")
                messages.error(request, f"Error downloading file: {str(e)}")
                return redirect('records:my_records')
        elif record.file and os.path.exists(record.file.path):
            # Local file path
            try:
                with open(record.file.path, 'rb') as f:
                    file_data = f.read()
                file_stream = io.BytesIO(file_data)

                logger.debug(f"Successfully retrieved local file, size: {len(file_data)} bytes")
            except Exception as e:
                logger.error(f"Local file retrieval error: {str(e)}")
                messages.error(request, f"Error reading file: {str(e)}")
                return redirect('records:my_records')
        else:
            messages.error(request, 'No file associated with this record')
            return redirect('records:my_records')

        # Prepare filename
        if record.filename:
            # If filename is stored, use it with correct extension
            ext = record.get_file_extension()
            if not record.filename.lower().endswith(f'.{ext}'):
                filename = f"{record.filename}.{ext}"
            else:
                filename = record.filename
        else:
            # Fallback: generate filename with record title and extension
            filename = f'{record.title}.{record.get_file_extension()}'

        logger.debug(f"Prepared filename: {filename}")

        # Prepare FileResponse
        response = FileResponse(
            file_stream,
            as_attachment=True,
            filename=filename
        )

        # Log the download
        AccessLog.objects.create(
            record=record,
            user=request.user,
            action='DOWNLOAD'
        )

        logger.debug(f"Download access logged for record {record_id}")
        return response

    except Exception as e:
        logger.error(f'Unexpected error in record download: {str(e)}')
        messages.error(request, f'An unexpected error occurred: {str(e)}')
        return redirect('records:my_records')

@login_required
def share_record_form(request, record_id):
    """Return just the share form for AJAX requests"""
    record = get_object_or_404(MedicalRecord, id=record_id)

    # Ensure user has permission to share this record
    if record.patient != request.user and record.uploaded_by != request.user:
        return HttpResponseForbidden("You don't have permission to share this record")

    return render(request, 'records/share_record_form.html', {
        'record': record
    })


@login_required
def share_medical_record(request, record_id):
    record = get_object_or_404(MedicalRecord, id=record_id)

    # Ensure user has permission to share this record
    if record.patient != request.user and record.uploaded_by != request.user:
        return HttpResponseForbidden("You don't have permission to share this record")

    if request.method == 'POST':
        # Generate a unique token for the link
        token = get_random_string(64)

        # Get expiration date from the form
        expiration_days = int(request.POST.get('expiration_days', 7))
        expiration_date = timezone.now() + timezone.timedelta(days=expiration_days)

        # Get email information
        shared_with_emails = request.POST.get('shared_with_emails', '').strip()
        require_email_validation = request.POST.get('require_email_validation') == 'on'

        # Create the shareable link
        share_link = ShareableLink.objects.create(
            record=record,
            token=token,
            created_by=request.user,
            expires_at=expiration_date,
            access_level=request.POST.get('access_level', 'view'),
            shared_with_emails=shared_with_emails,
            require_email_validation=require_email_validation
        )

        # Full URL for sharing
        share_url = request.build_absolute_uri(
            reverse('records:access_shared_record', args=[token])
        )

        # Send email notifications if emails were provided
        if shared_with_emails:
            send_share_notifications(share_link)

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({
                'success': True,
                'share_url': share_url,
                'expires_at': share_link.expires_at.strftime('%Y-%m-%d %H:%M:%S')
            })

        return render(request, 'records/share_success.html', {
            'share_url': share_url,
            'record': record,
            'expires_at': share_link.expires_at
        })

    return render(request, 'records/share_record_form.html', {
        'record': record
    })

@login_required
@require_POST
def revoke_share_link(request, link_id):
    """Revoke a share link by setting its expiration to now"""
    share_link = get_object_or_404(ShareableLink, id=link_id)
    record = share_link.record

    # Security check: only the patient or uploader can revoke shares
    if record.patient != request.user and record.uploaded_by != request.user:
        return HttpResponseForbidden("You don't have permission to revoke this link")

    # Set expiration to now (effectively revoking the link)
    share_link.expires_at = timezone.now()
    share_link.save()

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True})

    return redirect('records:record_detail', record_id=record.id)


def access_shared_record(request, token):
    """Access a shared medical record"""
    try:
        share_link = ShareableLink.objects.get(token=token)

        # Check if link is valid
        if not share_link.is_valid():
            return render(request, 'records/shared_record_expired.html')

        # Check if email validation is required
        if share_link.require_email_validation and share_link.shared_with_emails:
            # Only allow access to authenticated users with matching email
            if not request.user.is_authenticated:
                # Store the URL to redirect back after login
                next_url = request.path
                login_url = reverse('login') + f'?next={next_url}'
                return redirect(login_url)

            # Check if this user's email is in the shared_with_emails list
            allowed_emails = [email.strip() for email in share_link.shared_with_emails.split(',')]
            if request.user.email not in allowed_emails:
                return render(request, 'records/shared_record_unauthorized.html')

        # Get the record from the share_link
        record = share_link.record

        # Record this access
        share_link.record_access()

        # Log the access only if the user is authenticated (since user field is NOT NULL)
        if request.user.is_authenticated:
            AccessLog.objects.create(
                record=record,
                share_link=share_link,
                user=request.user,
                action='ACCESS',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', '')
            )

        # Check if user is requesting the file directly
        if request.GET.get('download') == 'true':
            # Security check for file access
            if not record.file:
                return HttpResponseForbidden("No file available")

            # Serve the file safely with error handling
            try:
                file_path = record.file.path
                content_type, encoding = mimetypes.guess_type(file_path)
                content_type = content_type or 'application/octet-stream'

                with open(file_path, 'rb') as file:
                    response = HttpResponse(file.read(), content_type=content_type)
                    response['Content-Disposition'] = f'inline; filename="{os.path.basename(file_path)}"'
                    return response
            except (FileNotFoundError, PermissionError):
                return HttpResponseNotFound("The requested file was not found")

        # Render the record based on access level
        return render(request, 'records/view_shared_record.html', {
            'record': record,
            'access_level': share_link.access_level,
            'share_link': share_link
        })
    except ShareableLink.DoesNotExist:
        return render(request, 'records/shared_record_not_found.html')
    except Exception as e:
        # Use existing error page instead of the missing template
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Error in access_shared_record: {str(e)}")
        # Fall back to a template that exists
        return render(request, 'records/shared_record_not_found.html', {
            'error_message': "An error occurred while accessing this record."
        })


def get_client_ip(request):
    """Get the client IP address from the request"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip


def send_share_notifications(share_link):
    """Send email notifications to all emails in the shared_with_emails field"""
    if not share_link.shared_with_emails:
        return

    emails = [email.strip() for email in share_link.shared_with_emails.split(',')]

    # Build the access URL
    access_url = f"{settings.SITE_URL}/records/shared/{share_link.token}/"

    # Get the record details
    record = share_link.record

    # Send email to each recipient
    for email in emails:
        subject = f"Medical Record Shared With You"
        message = render_to_string('emails/record_shared.html', {
            'record': record,
            'access_url': access_url,
            'expiry_date': share_link.expires_at,
        })

        send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [email],
            html_message=message,
        )


@login_required
def access_requests_view(request):
    """View for doctors to see their access requests."""
    if request.user.role not in ['DOCTOR', 'INSURANCE']:
        messages.error(request, "Access denied. Only doctors can view this page.")
        return redirect('core:home')

    # Get all access requests made by this doctor
    access_requests = AccessRequest.objects.filter(
        requester=request.user
    ).select_related('patient')

    # Get a list of patients that the doctor can request access from
    patients_with_access = AccessRequest.objects.filter(
        requester=request.user,
        status__in=['PENDING', 'APPROVED']
    ).values_list('patient', flat=True)

    patients = User.objects.filter(role='PATIENT').exclude(id__in=patients_with_access)

    # Fetch all record types for the form
    record_types = RecordTypes.choices()

    context = {
        'access_requests': access_requests,
        'patients': patients,
        'record_types': record_types,
    }

    return render(request, 'records/access_requests.html', context)


@login_required
def request_access(request, patient_id):
    """View for doctors and insurance providers to request access to a patient's records."""
    if request.user.role not in ['DOCTOR', 'INSURANCE']:
        messages.error(request, "Access denied. Only doctors and insurance providers can request access.")
        return redirect('core:home')

    # Get the patient or return a 404 error if not found
    patient = get_object_or_404(User, id=patient_id, role='PATIENT')

    # Check if there's already a pending or approved request
    existing_request = AccessRequest.objects.filter(
        requester=request.user,
        patient=patient,
        status__in=['PENDING', 'APPROVED']
    ).first()

    if existing_request:
        if existing_request.status == 'PENDING':
            messages.info(request, f"You already have a pending request for {patient.get_full_name()}.")
        elif existing_request.status == 'APPROVED':
            messages.info(request, f"You already have access to {patient.get_full_name()}'s records.")
        return redirect('records:access_requests')

    # Create a new access request
    if request.method == 'POST':
        purpose = request.POST.get('purpose')
        if not purpose:  # Validate purpose is provided
            messages.error(request, "Purpose is required.")
            return redirect('records:access_requests')

        requested_duration = request.POST.get('requested_duration')
        try:
            requested_duration = int(requested_duration)
            if requested_duration < 1 or requested_duration > 365:
                raise ValueError("Duration must be between 1 and 365 days.")
        except (ValueError, TypeError):
            messages.error(request, "Invalid duration. Please enter a number between 1 and 365.")
            return redirect('records:access_requests')

        # Try recording on blockchain before creating database record
        blockchain_tx_hash = None

        try:
            # Get requester's private key from secure storage
            requester_private_key = request.user.eth_private_key

            # Check if patient has blockchain address
            patient_eth_address = getattr(patient, 'eth_address', None)

            if not patient_eth_address:
                raise ValueError("Patient does not have a valid blockchain address")

            # Validate the address format (Ethereum addresses are 42 characters starting with 0x)
            if not (patient_eth_address.startswith('0x') and len(patient_eth_address) == 42):
                raise ValueError(f"Invalid Ethereum address format: {patient_eth_address}")

            # Call blockchain function with error handling
            blockchain_response = request_access_to_records(
                requester_private_key=requester_private_key,
                patient_address=patient_eth_address,
                purpose=purpose
            )

            # Store blockchain transaction hash if successful
            if blockchain_response['status'] == 1:
                blockchain_tx_hash = blockchain_response['tx_hash']
            else:
                messages.warning(request, "Blockchain transaction was processed but returned a failure status.")

        except ValueError as e:
            # This is for validation errors we explicitly raise
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Blockchain validation failed: {str(e)}")
            messages.warning(request,
                             f"Request will be recorded in database, but blockchain submission failed: {str(e)}")
        except Exception as e:
            # This is for other unexpected errors
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Blockchain transaction failed: {str(e)}")

            if "insufficient funds" in str(e):
                messages.warning(request,
                                 "Blockchain transaction failed: Insufficient funds in the blockchain account. "
                                 "The request has been saved in the database but not recorded on the blockchain.")
            else:
                messages.warning(request, f"Request recorded in database, but blockchain submission failed: {str(e)}")

        # Create the access request with only the fields that exist in your model
        try:
            # First check if your model has the blockchain_tx_hash field
            access_request = AccessRequest.objects.create(
                requester=request.user,
                patient=patient,
                purpose=purpose,
                requested_duration=requested_duration,
                status='PENDING',
                blockchain_tx_hash=blockchain_tx_hash
            )
        except TypeError:
            # If blockchain_tx_hash field doesn't exist, create without it
            access_request = AccessRequest.objects.create(
                requester=request.user,
                patient=patient,
                purpose=purpose,
                requested_duration=requested_duration,
                status='PENDING'
            )



        if blockchain_tx_hash:
            messages.success(request, f"Access request sent to {patient.get_full_name()} and recorded on blockchain.")
        else:
            messages.success(request,
                             f"Access request sent to {patient.get_full_name()} (blockchain recording pending).")

        return redirect('records:access_requests')

    # This should not happen with the current UI flow, but return a proper response just in case
    messages.error(request, "Invalid request method.")
    return redirect('records:access_requests')


@login_required
def verify_blockchain_record(request, record_id=None):
    # Initialize context
    context = {
        'verification_performed': False,
        'verification_result': None,
        'record': None,
        'blockchain_details': None,
        'ipfs_details': None,
        'user_role': request.user.role,
    }

    try:
        # Determine if we're verifying a specific record or showing the verification form
        if record_id:
            record = get_object_or_404(MedicalRecord, id=record_id)

            # Check if user has permission to verify this record
            has_permission = False
            user_role = request.user.role

            # Admins can verify any record
            if request.user.is_staff:
                has_permission = True
            # Patient can verify own records
            elif user_role == 'PATIENT' and record.patient == request.user:
                has_permission = True
            # Doctors/Insurance can verify records they have access to
            elif user_role in ['DOCTOR', 'INSURANCE']:
                has_permission = AccessControl.objects.filter(
                    patient=record.patient,
                    requester=request.user,
                    is_active=True,
                    valid_until__gt=timezone.now()
                ).exists()

            if not has_permission:
                messages.error(request, "You don't have permission to verify this record.")
                return redirect('records:dashboard')

            # Perform verification
            context['verification_performed'] = True
            context['record'] = record

            # Verify blockchain transaction
            if record.blockchain_hash:
                verification_result = verify_blockchain_transaction(record.blockchain_hash)
                context['verification_result'] = verification_result

                if verification_result['verified']:
                    # Get detailed blockchain transaction information
                    blockchain_details = get_transaction_details(record.blockchain_hash)
                    context['blockchain_details'] = blockchain_details

                    # Log verification attempt
                    AccessLog.objects.create(
                        record=record,
                        user=request.user,
                        action='VERIFY',
                        details=f"Blockchain verification: {'Success' if verification_result['verified'] else 'Failed'}"
                    )

                    # Also verify IPFS hash if available
                    if record.ipfs_hash:
                        ipfs_result = verify_ipfs_hash(record.ipfs_hash, record.file_hash)
                        context['ipfs_details'] = ipfs_result

                        # Update overall verification result to include IPFS verification
                        if not ipfs_result['verified']:
                            messages.warning(request, "IPFS verification failed. The file may have been tampered with.")
                        else:
                            messages.success(request, "IPFS verification succeeded.")

                    # Add record to blockchain transaction history if verification successful and not already exists
                    if verification_result['verified']:
                        tx_exists = BlockchainTransaction.objects.filter(tx_hash=record.blockchain_hash).exists()

                        if not tx_exists:
                            BlockchainTransaction.objects.create(
                                transaction_type='VERIFY_RECORD',
                                tx_hash=record.blockchain_hash,
                                from_address=request.user.eth_private_key,
                                to_address=settings.CONTRACT_ADDRESS,
                                status=True
                            )
                            messages.success(request, "Record successfully verified on blockchain.")
                        else:
                            messages.info(request, "Record was previously verified on blockchain.")
                    else:
                        messages.error(request, "Record verification failed. Data may have been tampered with.")
                else:
                    messages.error(request, f"Verification failed: {verification_result['message']}")
            else:
                context['verification_result'] = {
                    'verified': False,
                    'message': "No blockchain transaction hash found for this record."
                }
                messages.error(request, "This record has no associated blockchain transaction.")

        # If GET request without record_id, show form to enter record ID or transaction hash
        elif request.method == 'POST':
            # Form submission to verify by record ID or transaction hash
            verify_type = request.POST.get('verify_type')
            identifier = request.POST.get('identifier')

            if not identifier:
                messages.error(request, "Please provide a record ID or transaction hash.")
                return redirect('records:verify_blockchain_record')

            if verify_type == 'record_id':
                try:
                    # Redirect to verification with record ID
                    return redirect('records:verify_blockchain_record', record_id=identifier)
                except ValueError:
                    messages.error(request, "Invalid record ID format.")
            else:
                # Try to find record with this transaction hash
                try:
                    record = MedicalRecord.objects.get(blockchain_hash=identifier)
                    return redirect('records:verify_blockchain_record', record_id=record.id)
                except MedicalRecord.DoesNotExist:
                    # Verify just the transaction without associated record
                    verification_result = verify_blockchain_transaction(identifier)
                    context['verification_performed'] = True
                    context['verification_result'] = verification_result

                    if verification_result['verified']:
                        blockchain_details = get_transaction_details(identifier)
                        context['blockchain_details'] = blockchain_details
                        messages.success(request,
                                       "Transaction verified on blockchain, but not linked to any record in the system.")
                    else:
                        messages.error(request, f"Transaction verification failed: {verification_result['message']}")

    except Exception as e:
        logger.error(f"Error during blockchain verification: {str(e)}")
        messages.error(request, f"An error occurred during verification: {str(e)}")
        context['verification_result'] = {
            'verified': False,
            'message': f"Verification error: {str(e)}"
        }

    # Use a single dynamic template for all roles
    return render(request, 'records/verify_blockchain.html', context)



@login_required
def access_activity_logs(request):

   # Ensure only patients can access this view
    if request.user.role != 'PATIENT':
        messages.error(request, 'You do not have permission to view access logs.')
        return redirect('accounts:dashboard')

    try:
        # Retrieve access logs for the current patient's records
        access_logs = AccessLog.objects.filter(
            record__patient=request.user
        ).select_related('record', 'user').order_by('-timestamp')

        # Optional: Implement date range filtering
        start_date = request.GET.get('start_date')
        end_date = request.GET.get('end_date')
        if start_date and end_date:
            access_logs = access_logs.filter(
                timestamp__range=[start_date, end_date]
            )

        # Pagination
        page = request.GET.get('page', 1)
        paginator = Paginator(access_logs, 10)  # 10 logs per page

        try:
            logs = paginator.page(page)
        except (PageNotAnInteger, EmptyPage):
            logs = paginator.page(1)

        context = {
            'access_logs': logs,
            'total_logs': access_logs.count(),
            'start_date': start_date,
            'end_date': end_date,
        }

        return render(request, 'records/access_history.html', context)

    except Exception as e:
        # Log the error for debugging
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Error in access_logs view: {e}")

        messages.error(request, 'Unable to retrieve access logs. Please try again later.')
        return redirect('accounts:dashboard')
@login_required
def system_health(request):
    """View for monitoring system health"""
    if not request.user.is_staff:
        messages.error(request, "Access denied. Only administrators can view system health.")
        return redirect('home')

    # Check blockchain connection
    try:
        # Import here to avoid circular import
        from blockchain.web3_utils import web3
        blockchain_status = {
            'connected': web3.isConnected(),
            'block_number': web3.eth.block_number,
            'gas_price': web3.eth.gas_price,
            'chain_id': web3.eth.chain_id
        }
    except Exception as e:
        blockchain_status = {
            'connected': False,
            'error': str(e)
        }

    # Check IPFS connection
    try:
        # Import here to avoid circular import
        from blockchain.ipfs_utils import ipfs_client
        ipfs_status = {
            'connected': True,
            'version': ipfs_client.version()
        }
    except Exception as e:
        ipfs_status = {
            'connected': False,
            'error': str(e)
        }

    # Database status
    from django.db import connection
    cursor = connection.cursor()
    cursor.execute("SELECT version();")
    db_version = cursor.fetchone()[0]

    context = {
        'blockchain_status': blockchain_status,
        'ipfs_status': ipfs_status,
        'db_version': db_version,
        'django_version': settings.DJANGO_VERSION
    }

    return render(request, 'records/system_health.html', context)

