from django.db import models
from django.utils import timezone
from accounts.models import User, DoctorProfile
from records.models import MedicalRecord



class VerifiedRecord(models.Model):
    """Model to track which medical records have been verified for a claim."""
    claim = models.ForeignKey('InsuranceClaim', on_delete=models.CASCADE, related_name='verified_records')
    medical_record = models.ForeignKey(MedicalRecord, on_delete=models.CASCADE, related_name='claim_verifications')
    verified_by = models.ForeignKey(DoctorProfile, on_delete=models.SET_NULL, null=True,
                                    related_name='record_verifications')
    verified_date = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ('claim', 'medical_record')

    def __str__(self):
        return f"Record {self.medical_record.id} verified for Claim {self.claim.id}"

class InsuranceClaim(models.Model):
    STATUS_CHOICES = (
        ('SUBMITTED', 'Submitted'),
        ('PENDING', 'Pending Verification'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
        ('DISPUTED', 'Disputed'),
    )

    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='insurance_claims')
    insurance_provider = models.ForeignKey(User, on_delete=models.CASCADE, related_name='processed_claims')
    claim_reference = models.CharField(max_length=100, default="CLAIM_DEFAULT")
    description = models.TextField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    date_submitted = models.DateTimeField(auto_now_add=True)
    medical_records = models.ManyToManyField(MedicalRecord, related_name='related_claims')
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='SUBMITTED')

    # For approved claims
    approved_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    expected_resolution = models.DateField(null=True, blank=True)

    # Update tracking
    updated_at = models.DateTimeField(auto_now=True)

    # Blockchain verification
    claim_hash = models.CharField(max_length=64, blank=True)  # SHA-256 hash of claim details
    blockchain_tx_hash = models.CharField(max_length=66, blank=True, null=True)

    class Meta:
        ordering = ['-date_submitted']

    def __str__(self):
        return f"Claim: {self.claim_reference} - {self.patient.get_full_name()}"

    @property
    def is_finalized(self):
        """Check if the claim has reached a final state"""
        return self.status in ['APPROVED', 'REJECTED']

    def get_status_display(self, status_code=None):
        """Get the display name for a status code"""
        status_code = status_code or self.status
        return dict(self.STATUS_CHOICES).get(status_code, status_code)


class ClaimComment(models.Model):
    """
    Model for comments on insurance claims.
    Allows users and insurance representatives to communicate about a claim.
    """
    claim = models.ForeignKey(
        InsuranceClaim,
        on_delete=models.CASCADE,
        related_name='comments'
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='claim_comments'
    )
    content = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    is_internal = models.BooleanField(default=False, help_text="If true, only staff can see this comment")

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Claim Comment"
        verbose_name_plural = "Claim Comments"

    def __str__(self):
        return f"Comment on {self.claim} by {self.user}"

    @property
    def author(self):
        """
        Returns a display name for the comment author
        """
        if self.user.is_staff:
            return f"{self.user.get_full_name()} (Staff)"
        return self.user.get_full_name() or self.user.username


class ClaimDocument(models.Model):
    """
    Model for storing supporting documents related to a claim
    """
    claim = models.ForeignKey(
        InsuranceClaim,
        on_delete=models.CASCADE,
        related_name='documents'
    )
    file = models.FileField(upload_to='claim_documents/%Y/%m/')
    filename = models.CharField(max_length=255)
    file_type = models.CharField(max_length=100)
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='uploaded_claim_documents'
    )
    uploaded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"Document: {self.filename} for {self.claim}"


class TimelineEvent(models.Model):
    """
    Model for tracking all events in a claim's lifecycle
    """
    EVENT_TYPES = (
        ('CREATED', 'Claim Created'),
        ('STATUS_CHANGE', 'Status Changed'),
        ('COMMENT', 'Comment Added'),
        ('DOCUMENT_ADDED', 'Document Added'),
        ('RECORD_LINKED', 'Medical Record Linked'),
        ('APPROVED', 'Claim Approved'),
        ('REJECTED', 'Claim Rejected'),
        ('PAYMENT', 'Payment Processed'),
        ('OTHER', 'Other Event')
    )

    claim = models.ForeignKey(
        InsuranceClaim,
        on_delete=models.CASCADE,
        related_name='timeline_events'
    )
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES)
    description = models.TextField()
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='claim_events'
    )
    created_at = models.DateTimeField(default=timezone.now)
    metadata = models.JSONField(null=True, blank=True, help_text="Additional data related to this event")

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Timeline Event"
        verbose_name_plural = "Timeline Events"

    def __str__(self):
        return f"{self.get_event_type_display()} on {self.claim} at {self.created_at.strftime('%Y-%m-%d %H:%M')}"

    def get_metadata_value(self, key, default=None):
        """
        Helper method to safely get metadata values
        """
        if not self.metadata:
            return default
        return self.metadata.get(key, default)

    @classmethod
    def create_status_change_event(cls, claim, old_status, new_status, user):
        """
        Helper method to create a status change event
        """
        return cls.objects.create(
            claim=claim,
            event_type='STATUS_CHANGE',
            description=f"Status changed from {claim.get_status_display(old_status)} to {claim.get_status_display(new_status)}",
            user=user,
            metadata={
                'old_status': old_status,
                'new_status': new_status
            }
        )


class ClaimHistory(models.Model):
    """
    Model to track the history of actions performed on a claim.
    Records who did what and when, providing a complete audit trail.
    """
    # Foreign key to the associated claim
    claim = models.ForeignKey('InsuranceClaim', on_delete=models.CASCADE, related_name='history')

    # The action that was performed
    ACTION_CHOICES = (
        ('CREATED', 'Claim Created'),
        ('UPDATED', 'Claim Updated'),
        ('VERIFIED', 'Verified by Doctor'),
        ('PENDING_VERIFICATION', 'Pending Verification'),
        ('APPROVED', 'Approved by Insurance'),
        ('REJECTED', 'Rejected by Insurance'),
        ('COMMENTED', 'Comment Added'),
        ('RESUBMITTED', 'Claim Resubmitted'),
        ('CLOSED', 'Claim Closed'),
        ('DISPUTED', 'Claim Disputed'),
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)

    # The user who performed the action
    user = models.ForeignKey(User, on_delete=models.CASCADE)

    # Timestamp when the action occurred
    timestamp = models.DateTimeField(default=timezone.now)

    # Optional notes about the action
    notes = models.TextField(blank=True, null=True)

    # Optional field to store previous values for important changes
    previous_status = models.CharField(max_length=20, blank=True, null=True)

    # For tracking changes to amounts
    previous_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    new_amount = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name_plural = "Claim Histories"

    def __str__(self):
        return f"{self.action} on Claim #{self.claim.id} by {self.user.get_full_name() or self.user.username}"

    @classmethod
    def log_status_change(cls, claim, user, new_status, notes=None):
        """
        Helper method to easily log a status change for a claim
        """
        previous_status = claim.status
        claim.status = new_status
        claim.save()

        return cls.objects.create(
            claim=claim,
            action=new_status,
            user=user,
            previous_status=previous_status,
            notes=notes
        )

    @classmethod
    def log_amount_change(cls, claim, user, new_amount, notes=None):
        """
        Helper method to log changes to claim amounts
        """
        previous_amount = claim.amount
        claim.amount = new_amount
        claim.save()

        return cls.objects.create(
            claim=claim,
            action='UPDATED',
            user=user,
            previous_amount=previous_amount,
            new_amount=new_amount,
            notes=notes
        )


class Appeal(models.Model):
    """
    Model to store appeal information for rejected claims.
    An appeal is created when a patient contests a rejected claim.
    """
    # Link to the associated claim
    claim = models.ForeignKey('InsuranceClaim', on_delete=models.CASCADE, related_name='appeals')

    # When the appeal was submitted
    created_at = models.DateTimeField(auto_now_add=True)

    # When the appeal was last updated
    updated_at = models.DateTimeField(auto_now=True)

    # The reason for the appeal
    REASON_CHOICES = (
        ('INCORRECT_DENIAL', 'Incorrectly Denied'),
        ('MISSING_INFORMATION', 'Missing Information'),
        ('CODING_ERROR', 'Coding Error'),
        ('BILLING_ERROR', 'Billing Error'),
        ('MEDICAL_NECESSITY', 'Medical Necessity'),
        ('OTHER', 'Other Reason'),
    )
    reason = models.CharField(max_length=30, choices=REASON_CHOICES)

    # Additional information about the appeal
    additional_information = models.TextField(blank=True, null=True)

    # Appeal status
    STATUS_CHOICES = (
        ('PENDING', 'Pending Review'),
        ('IN_REVIEW', 'In Review'),
        ('APPROVED', 'Appeal Approved'),
        ('DENIED', 'Appeal Denied'),
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')

    # When the appeal was processed
    processed_at = models.DateTimeField(null=True, blank=True)

    # Who processed the appeal (insurance representative)
    processed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='processed_appeals')

    # Insurance provider notes on the appeal decision
    response_notes = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Appeal for Claim #{self.claim.id} ({self.get_status_display()})"

    def approve(self, user, notes=None):
        """Helper method to approve an appeal"""
        self.status = 'APPROVED'
        self.processed_at = timezone.now()
        self.processed_by = user
        self.response_notes = notes
        self.save()

        # Update the associated claim
        self.claim.status = 'APPROVED'
        self.claim.save()

        # Create claim history record
        from .models import ClaimHistory
        ClaimHistory.objects.create(
            claim=self.claim,
            action='APPROVED',
            user=user,
            notes=f"Appeal approved. {notes if notes else ''}"
        )

        return self

    def deny(self, user, notes=None):
        """Helper method to deny an appeal"""
        self.status = 'DENIED'
        self.processed_at = timezone.now()
        self.processed_by = user
        self.response_notes = notes
        self.save()

        # The claim remains rejected, but we update the status to reflect the appeal result
        self.claim.status = 'APPEAL_DENIED'
        self.claim.save()

        # Create claim history record
        from .models import ClaimHistory
        ClaimHistory.objects.create(
            claim=self.claim,
            action='APPEAL_DENIED',
            user=user,
            notes=f"Appeal denied. {notes if notes else ''}"
        )

        return self


class AppealDocument(models.Model):
    """
    Model to store supporting documents for appeals.
    Patients can upload multiple documents to support their case.
    """
    # Link to the associated appeal
    appeal = models.ForeignKey(Appeal, on_delete=models.CASCADE, related_name='documents')

    # The uploaded document
    document = models.FileField(upload_to='appeals/documents/')

    # Document name/description
    name = models.CharField(max_length=255)

    # When the document was uploaded
    uploaded_at = models.DateTimeField(auto_now_add=True)

    # Document type
    DOCUMENT_TYPES = (
        ('MEDICAL_RECORD', 'Medical Record'),
        ('PRESCRIPTION', 'Prescription'),
        ('LAB_RESULT', 'Lab Result'),
        ('PHYSICIAN_LETTER', 'Physician Letter'),
        ('RECEIPT', 'Receipt or Invoice'),
        ('INSURANCE_POLICY', 'Insurance Policy Document'),
        ('OTHER', 'Other Document'),
    )
    document_type = models.CharField(max_length=20, choices=DOCUMENT_TYPES, default='OTHER')

    # Optional description
    description = models.TextField(blank=True, null=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.name} - Appeal for Claim #{self.appeal.claim.id}"

    def file_size(self):
        """Return file size in a human-readable format"""
        size = self.document.size
        if size < 1024:
            return f"{size} bytes"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / (1024 * 1024):.1f} MB"
