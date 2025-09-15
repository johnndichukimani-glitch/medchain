from datetime import timedelta

from django.core.mail import send_mail
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone

from accounts.models import User, DoctorProfile
from records.blockchain.web3_utils import verify_insurance_claim,process_claim

from .forms import CommentForm, ClaimVerificationForm, ClaimAppealForm
from .models import InsuranceClaim, ClaimComment, TimelineEvent, ClaimHistory, Appeal, AppealDocument, VerifiedRecord
from records.models import MedicalRecord, AccessRequest


@login_required
def submit_claim(request):
    """Handle submission of insurance claims by patients."""
    if request.user.role != 'PATIENT':
        messages.error(request, 'Only patients can submit insurance claims.')
        return redirect('dashboard')

    if request.method == 'POST':
        insurance_id = request.POST.get('insurance_provider')
        record_ids = request.POST.getlist('records')
        amount = request.POST.get('amount')
        description = request.POST.get('description')

        # Validate inputs
        insurance_provider = get_object_or_404(User, id=insurance_id, role='INSURANCE')

        # Create claim
        claim = InsuranceClaim.objects.create(
            patient=request.user,
            insurance_provider=insurance_provider,
            amount=amount,
            description=description,
            status='SUBMITTED'
        )

        # Add related records
        for record_id in record_ids:
            record = MedicalRecord.objects.filter(id=record_id, patient=request.user).first()
            if record:
                claim.medical_records.add(record)

        messages.success(request, 'Insurance claim submitted successfully.')
        return redirect('insurance:claim_detail', claim_id=claim.id)

    # Get patient's records & insurance providers
    records = MedicalRecord.objects.filter(patient=request.user)
    insurance_providers = User.objects.filter(role='INSURANCE', is_approved=True)

    return render(request, 'insurance/submit_claim.html', {
        'records': records,
        'insurance_providers': insurance_providers
    })

@login_required
def process_claim_view(request, claim_id):
    """Insurance provider processes a claim."""
    if request.user.role != 'INSURANCE':
        messages.error(request, 'Only insurance providers can process claims.')
        return redirect('dashboard')

    claim = get_object_or_404(InsuranceClaim, id=claim_id, insurance_provider=request.user)

    if claim.status != 'PENDING_VERIFICATION':
        messages.error(request, 'This claim is not ready for processing.')
        return redirect('insurance:claims')

    if request.method == 'POST':
        decision = request.POST.get('decision')
        if decision not in ['approve', 'reject']:
            messages.error(request, 'Invalid decision.')
            return redirect('insurance:process_claim', claim_id=claim.id)

        is_approved = (decision == 'approve')

        # Process claim on blockchain - Need to remove recursive parameter
        blockchain_tx = process_claim(
            claim.patient.eth_address,
            request.user.eth_private_key,
            int(claim.id),
            is_approved

        )

        # Update database
        claim.status = 'APPROVED' if is_approved else 'REJECTED'
        claim.processed_at = timezone.now()
        claim.blockchain_tx = blockchain_tx
        claim.save()

        messages.success(request, f'Claim has been {claim.status.lower()}.')
        return redirect('insurance:claims')

    # Check if insurance provider has access to all records
    missing_access = []
    for record in claim.medical_records.all():

        if not AccessRequest.objects.filter(
            requester=request.user,
            status='APPROVED'
        ).exists():
            missing_access.append(record)

    if missing_access:
        for record in missing_access:
            AccessRequest.objects.get_or_create(
                requester=request.user,
                record=record,
                defaults={'status': 'PENDING', 'reason': f'Needed for claim {claim.id}'}
            )
        messages.warning(request, f'You need access to {len(missing_access)} records to process this claim. Access requests have been sent.')
        return redirect('insurance:claims_list')

    return render(request, 'insurance/process_claim.html', {'claim': claim})


def get_doctor_patients(doctor_user):
    try:
        # Get directly associated patients through DoctorProfile
        doctor_profile = doctor_user.doctor_profile
        direct_patients = User.objects.filter(
            patient_profile__doctors=doctor_profile
        )

        # Get patients who granted access
        patients_with_grants = User.objects.filter(
            granted_accesses__granted_to=doctor_user,
            granted_accesses__is_active=True,
            granted_accesses__expiry_date__gt=timezone.now(),
            role='PATIENT'
        )

        # Combine both querysets and remove duplicates
        return (direct_patients | patients_with_grants).distinct()

    except DoctorProfile.DoesNotExist:
        return User.objects.none()

@login_required
def claims_list(request):
    """View all insurance claims related to the user."""
    if request.user.role == 'PATIENT':
        claims = InsuranceClaim.objects.filter(patient=request.user).order_by('-date_submitted')
        title = 'My Insurance Claims'
    elif request.user.role == 'INSURANCE':
        # Exclude claims with status 'SUBMITTED'
        claims = InsuranceClaim.objects.filter(
            insurance_provider=request.user
        ).exclude(status='SUBMITTED')

        title = 'Claims to Process'
    elif request.user.role == 'DOCTOR':
        # Get all patients associated with this doctor (direct and granted access)
        patient_users = get_doctor_patients(request.user)

        # Get claims from these patients that need verification
        claims = InsuranceClaim.objects.filter(
            patient__in=patient_users,
            status='SUBMITTED'
        ).distinct().order_by('-date_submitted')

        title = 'Claims to Verify'
    else:
        messages.error(request, 'You do not have access to insurance claims.')
        return redirect('dashboard')

    return render(request, 'insurance/claims_list.html', {'claims': claims, 'title': title})
@login_required
def appeal_claim_view(request, claim_id):
    """View for patients to appeal rejected claims."""
    claim = get_object_or_404(InsuranceClaim, pk=claim_id)

    # Check permissions - only the patient can appeal
    if not (request.user == claim.patient):
        messages.error(request, "Only the patient can appeal a claim.")
        return redirect('dashboard')

    # Check if claim is in REJECTED status
    if claim.status != "REJECTED":
        messages.error(request, "Only rejected claims can be appealed.")
        return redirect('insurance:claims')

    if request.method == 'POST':
        appeal_form = ClaimAppealForm(request.POST, request.FILES)

        if appeal_form.is_valid():
            # Create appeal record
            appeal = Appeal.objects.create(
                claim=claim,
                reason=appeal_form.cleaned_data['reason'],
                additional_information=appeal_form.cleaned_data['additional_information']
            )

            # Update claim status
            claim.status = "DISPUTED"
            claim.save()

            # Create history record
            ClaimHistory.objects.create(
                claim=claim,
                action="DISPUTED",
                user=request.user,
                notes=f"Appeal submitted with reason: {appeal.reason}"
            )

            # Handle uploaded documents
            for document in request.FILES.getlist('supporting_documents'):
                AppealDocument.objects.create(
                    appeal=appeal,
                    document=document,
                    name=document.name
                )

            messages.success(request, "Your appeal has been submitted successfully.")
            return redirect('insurance:claims')
    else:
        appeal_form = ClaimAppealForm()

    return render(request, 'insurance/appeal_claim.html', {
        'claim': claim,
        'form': appeal_form
    })
@login_required
def process_appeal_view(request, appeal_id):
    """View for insurance providers to process claim appeals."""
    appeal = get_object_or_404(Appeal, pk=appeal_id)
    claim = appeal.claim

    # Check if user is the assigned insurance provider
    if request.user.role != 'INSURANCE' or request.user != claim.insurance_provider:
        messages.error(request, "Only the assigned insurance provider can process this appeal.")
        return redirect('dashboard')

    # Check if appeal is pending
    if appeal.status != 'PENDING':
        messages.error(request, "This appeal has already been processed.")
        return redirect('insurance:claim_detail', claim_id=claim.id)

    if request.method == 'POST':
        decision = request.POST.get('decision')
        notes = request.POST.get('notes', '')

        if decision not in ['approve', 'deny']:
            messages.error(request, "Invalid decision.")
            return redirect('insurance:process_appeal', appeal_id=appeal.id)

        # Process the appeal
        if decision == 'approve':
            appeal.approve(request.user, notes)
            messages.success(request, "Appeal approved. Claim has been updated to Approved status.")

            # Send notification
            send_claim_status_notification(claim, 'APPEAL_APPROVED')

        else:  # deny
            appeal.deny(request.user, notes)
            messages.success(request, "Appeal denied. Claim remains rejected.")

            # Send notification
            send_claim_status_notification(claim, 'APPEAL_DENIED')

        # Create timeline event
        TimelineEvent.objects.create(
            claim=claim,
            event_type='APPEAL_PROCESSED',
            user=request.user,
            description=f"Appeal {decision}d: {notes[:50]}{'...' if len(notes) > 50 else ''}"
        )

        return redirect('insurance:claim_detail', claim_id=claim.id)

    # Get appeal documents
    documents = appeal.documents.all()

    return render(request, 'insurance/process_appeal.html', {
        'appeal': appeal,
        'claim': claim,
        'documents': documents
    })

@login_required
def doctor_verify_claim_view(request, claim_id):
    """View for doctors to verify claims before they're sent to insurance providers."""
    # Get the claim or return 404
    claim = get_object_or_404(InsuranceClaim, pk=claim_id)

    # Check if the user is a doctor
    if not hasattr(request.user, 'doctor_profile'):
        messages.error(request, "Only doctors can verify claims.")
        return redirect('insurance:dashboard')

    doctor = request.user.doctor_profile

    # Check if claim is in SUBMITTED status
    if claim.status != "SUBMITTED":
        messages.error(request, "This claim has already been processed and cannot be verified.")
        return redirect('insurance:claims')


    records = claim.medical_records.filter(patient=claim.patient)


    if request.method == 'POST':
        # Handle form submission
        verification_form = ClaimVerificationForm(request.POST, medical_records=records)

        if verification_form.is_valid():
            # Update claim status to PENDING_VERIFICATION
            claim.status = "PENDING_VERIFICATION"

            # Add verification details
            claim.doctor_notes = verification_form.cleaned_data['doctor_notes']
            claim.verified_date = timezone.now()
            claim.verified_by = doctor
            claim.save()

            # Process verified records
            verified_record_ids = verification_form.cleaned_data['verified_records']
            verified_records = MedicalRecord.objects.filter(id__in=verified_record_ids)

            # Associate verified records with the claim
            for record in verified_records:
                VerifiedRecord.objects.create(
                    claim=claim,
                    medical_record=record,
                    verified_by=doctor
                )

            # Create a record in claim history
            ClaimHistory.objects.create(
                claim=claim,
                action="VERIFIED",
                user=request.user,
                notes=f"Claim verified by Dr. {doctor.user.get_full_name()}"
            )

            messages.success(request, "Claim successfully verified and sent to insurance provider.")
            return redirect('insurance:claims')
        else:
            # If form is invalid, display errors
            for field, errors in verification_form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        # Display verification form
        verification_form = ClaimVerificationForm(medical_records=records)

    return render(request, 'insurance/verify_claim.html', {
        'claim': claim,
        'form': verification_form,
        'medical_records': records
    })
@login_required
def claim_detail(request, claim_id):
    """
    View to display the details of a claim and handle comment submission
    """
    # Get the claim object or return 404
    claim = get_object_or_404(InsuranceClaim, id=claim_id)

    # Check if the user has permission to view this claim
    if claim.patient != request.user and claim.insurance_provider != request.user and not request.user.is_staff:
        return HttpResponseForbidden("You don't have permission to view this claim.")

    # Handle comment submission
    if request.method == 'POST':
        form = CommentForm(request.POST)
        if form.is_valid():
            # Create the comment
            comment = ClaimComment(
                claim=claim,
                user=request.user,
                content=form.cleaned_data['content']
            )
            comment.save()

            # Create a timeline event for the comment
            TimelineEvent.objects.create(
                claim=claim,
                event_type='COMMENT',
                user=request.user,
                description=f"Comment added: {comment.content[:50]}{'...' if len(comment.content) > 50 else ''}"
            )

            # Update the claim's updated_at timestamp
            claim.updated_at = timezone.now()
            claim.save(update_fields=['updated_at'])

            messages.success(request, "Your comment has been added successfully.")
            return redirect('insurance:claim_detail', claim_id=claim.id)
    else:
        form = CommentForm()

    # Get comments for this claim
    comments = claim.comments.all().order_by('-created_at')

    # Get timeline events for this claim
    timeline_events = claim.timeline_events.all().order_by('-created_at')

    records = claim.medical_records.all()
    context = {
        'claim': claim,
        'records': records,
        'comments': comments,
        'timeline_events': timeline_events,
        'form': form,
    }

    return render(request, 'insurance/claim_detail.html', context)


@login_required
def claim_history(request):
    """View past insurance claims."""
    if request.user.role == 'PATIENT':
        claims = InsuranceClaim.objects.filter(patient=request.user, status__in=['APPROVED', 'REJECTED']).order_by('-processed_at')
    elif request.user.role == 'INSURANCE':
        claims = InsuranceClaim.objects.filter(insurance_provider=request.user, status__in=['APPROVED', 'REJECTED']).order_by('-processed_at')
    else:
        messages.error(request, 'You do not have access to claim history.')
        return redirect('dashboard')

    return render(request, 'insurance/claim_history.html', {'claims': claims})


@login_required
def add_comment(request, claim_id):
    """
    View to handle adding a comment to a claim
    """
    claim = get_object_or_404(InsuranceClaim, id=claim_id)

    # Check if the user has permission to comment on this claim
    if claim.patient != request.user and claim.insurance_provider != request.user and not request.user.is_staff:
        return HttpResponseForbidden("You don't have permission to comment on this claim.")

    # Check if the claim is closed
    if claim.status == 'CLOSED':
        messages.error(request, "You cannot add comments to a closed claim.")
        return redirect('insurance:claim_detail', claim_id=claim.id)

    if request.method == 'POST':
        content = request.POST.get('content', '').strip()

        if content:
            # Create the comment
            comment = ClaimComment(
                claim=claim,
                user=request.user,
                content=content
            )
            comment.save()

            # Create a timeline event for the comment
            TimelineEvent.objects.create(
                claim=claim,
                event_type='COMMENT',
                user=request.user,
                description=f"Comment added: {content[:50]}{'...' if len(content) > 50 else ''}"
            )

            # Update the claim's updated_at timestamp
            claim.updated_at = timezone.now()
            claim.save(update_fields=['updated_at'])

            messages.success(request, "Your comment has been added successfully.")
        else:
            messages.error(request, "Comment cannot be empty.")

    return redirect('insurance:claim_detail', claim_id=claim.id)


@login_required
def verify_blockchain_record(request, claim_id):
    """Verify the blockchain record of a claim."""
    claim = get_object_or_404(InsuranceClaim, id=claim_id)

    if request.user.role not in ['PATIENT', 'INSURANCE'] or (claim.patient != request.user and claim.insurance_provider != request.user):
        messages.error(request, 'You do not have permission to verify this claim.')
        return redirect('dashboard')

    if claim.status not in ['APPROVED', 'REJECTED'] or not claim.blockchain_tx_hash:
        messages.error(request, 'This claim does not have a blockchain record.')
        return redirect('insurance:claim_detail', claim_id=claim.id)  # Fixed URL name

    verification_result = verify_insurance_claim(claim.blockchain_tx_hash)

    return render(request, 'insurance/verify_claim_on_blockchain.html', {
        'claim': claim,
        'verification': verification_result,
        'transaction_url': f"https://etherscan.io/tx/{claim.blockchain_tx_hash}"
    })


@login_required
def claim_history_view(request, claim_id):
    """View to display the complete history of a claim."""
    claim = get_object_or_404(InsuranceClaim, pk=claim_id)

    # Check permissions - only allow patient, their doctor, or assigned insurance provider
    if not (request.user == claim.patient.user or
            (hasattr(request.user, 'doctor_profile') and request.user.doctor_profile == claim.patient.doctor) or
            (hasattr(request.user,
                     'insurance_profile') and request.user.insurance_profile == claim.insurance_provider)):
        messages.error(request, "You don't have permission to view this claim's history.")
        return redirect('dashboard')

    # Get all history records for this claim
    history = claim.history.all().order_by('timestamp')

    return render(request, 'claims/claim_history.html', {
        'claim': claim,
        'history': history
    })


def send_claim_status_notification(claim, action):
    """Send email notification about claim status change."""
    subject = f"Update on Claim #{claim.id}: {action}"

    # Patient notification
    patient_email = claim.patient.user.email
    patient_message = f"""
    Dear {claim.patient.user.get_full_name()},

    Your claim #{claim.id} has been {action.lower()}.

    Current Status: {claim.get_status_display()}

    Please log in to your account to view more details.

    Thank you,
    Healthcare Claims System
    """
    send_mail(subject, patient_message, 'noreply@healthclaims.com', [patient_email])

    # Doctor notification if claim was verified or needs verification
    if action in ['SUBMITTED', 'VERIFIED']:
        doctor_email = claim.patient.doctor.user.email
        doctor_message = f"""
        Dr. {claim.patient.doctor.user.get_full_name()},

        A claim #{claim.id} for your patient {claim.patient.user.get_full_name()} has been {action.lower()}.

        Current Status: {claim.get_status_display()}

        Please log in to your account to take necessary actions.

        Thank you,
        Healthcare Claims System
        """
        send_mail(subject, doctor_message, 'noreply@healthclaims.com', [doctor_email])


