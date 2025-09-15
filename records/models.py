import os
import uuid

from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.conf import settings
from django.utils import timezone

from accounts.models import User


class RecordTypes:
    HEALTH_JOURNAL = 'HEALTH_JOURNAL'
    SELF_MONITORING = 'SELF_MONITORING'
    MEDICATION_DIARY = 'MEDICATION_DIARY'
    ADVANCE_DIRECTIVE = 'ADVANCE_DIRECTIVE'
    SYMPTOM_TRACKING = 'SYMPTOM_TRACKING'
    THIRD_PARTY_RECORD = 'THIRD_PARTY_RECORD'
    PRESCRIPTION = 'PRESCRIPTION'
    CLINICAL_NOTE = 'CLINICAL_NOTE'
    LAB_RESULT = 'LAB_RESULT'
    DIAGNOSTIC_IMAGE = 'DIAGNOSTIC_IMAGE'
    TREATMENT_PLAN = 'TREATMENT_PLAN'
    DISCHARGE_SUMMARY = 'DISCHARGE_SUMMARY'
    REFERRAL = 'REFERRAL'
    PROCEDURE_REPORT = 'PROCEDURE_REPORT'
    MEDICAL_CERTIFICATE = 'MEDICAL_CERTIFICATE'
    INSURANCE_VERIFICATION = 'INSURANCE_VERIFICATION'
    CLAIM_DOCUMENT = 'CLAIM_DOCUMENT'
    BENEFITS_EXPLANATION = 'BENEFITS_EXPLANATION'
    PRIOR_AUTHORIZATION = 'PRIOR_AUTHORIZATION'
    COVERAGE_UPDATE = 'COVERAGE_UPDATE'
    POLICY_DOCUMENT = 'POLICY_DOCUMENT'
    IMAGING_REPORT = 'IMAGING_REPORT'

    @classmethod
    def choices(cls):
        return [
            # Patient uploadable
            (cls.HEALTH_JOURNAL, 'Health Journal'),
            (cls.SELF_MONITORING, 'Self-Monitoring Data'),
            (cls.MEDICATION_DIARY, 'Medication Diary'),
            (cls.ADVANCE_DIRECTIVE, 'Advance Directive'),
            (cls.SYMPTOM_TRACKING, 'Symptom Tracking'),
            (cls.IMAGING_REPORT, 'Imaging Report'),
            (cls.THIRD_PARTY_RECORD, 'External Medical Record'),

            # Provider uploadable
            (cls.CLINICAL_NOTE, 'Clinical Note'),
            (cls.PRESCRIPTION, 'Prescription'),
            (cls.LAB_RESULT, 'Laboratory Result'),
            (cls.DIAGNOSTIC_IMAGE, 'Diagnostic Imaging'),
            (cls.TREATMENT_PLAN, 'Treatment Plan'),
            (cls.DISCHARGE_SUMMARY, 'Discharge Summary'),
            (cls.REFERRAL, 'Specialist Referral'),
            (cls.PROCEDURE_REPORT, 'Procedure Report'),
            (cls.MEDICAL_CERTIFICATE, 'Medical Certificate'),

            # Insurance uploadable
            (cls.INSURANCE_VERIFICATION, 'Insurance Verification'),
            (cls.CLAIM_DOCUMENT, 'Claim Document'),
            (cls.BENEFITS_EXPLANATION, 'Explanation of Benefits'),
            (cls.PRIOR_AUTHORIZATION, 'Prior Authorization'),
            (cls.COVERAGE_UPDATE, 'Coverage Update'),
            (cls.POLICY_DOCUMENT, 'Insurance Policy Document'),
        ]


class PrescriptionStatus:
    """Specific status for prescription records."""
    ACTIVE = 'ACTIVE'
    COMPLETED = 'COMPLETED'
    EXPIRED = 'EXPIRED'
    CANCELLED = 'CANCELLED'

    @classmethod
    def choices(cls):
        return [
            (cls.ACTIVE, 'Active'),
            (cls.COMPLETED, 'Completed'),
            (cls.EXPIRED, 'Expired'),
            (cls.CANCELLED, 'Cancelled')
        ]


class MedicalRecord(models.Model):

    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='medical_records')
    default_file_path = os.path.join(settings.MEDIA_ROOT, 'placeholders', 'default_medical_record.pdf')
    filename = models.CharField(max_length=255, null=True, blank=True)
    file = models.FileField(upload_to='medical_records/%Y/%m/', default=default_file_path)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, null=True)

    record_type = models.CharField(
        max_length=50,
        choices=RecordTypes.choices(),
        default=RecordTypes.PRESCRIPTION
    )

    record_date = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='uploaded_records'
    )

    # Prescription-specific fields
    medication = models.CharField(max_length=200, null=True, blank=True)
    dosage = models.CharField(max_length=100, null=True, blank=True)
    instructions = models.TextField(null=True, blank=True)
    prescribed_date = models.DateTimeField(default=timezone.now)

    # Prescription status and refill tracking
    prescription_status = models.CharField(
        max_length=20,
        choices=PrescriptionStatus.choices(),
        null=True,
        blank=True
    )
    refills_remaining = models.IntegerField(default=0, null=True, blank=True)
    last_refill_date = models.DateTimeField(null=True, blank=True)

    # Blockchain and security integration
    blockchain_hash = models.CharField(max_length=255, blank=True, null=True)
    ipfs_hash = models.CharField(max_length=255, blank=True, null=True)
    file_hash = models.CharField(max_length=255, blank=True, null=True)
    encryption_key = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        ordering = ['-record_date']
        indexes = [
            models.Index(fields=['patient', 'record_type']),
            models.Index(fields=['record_type', 'prescription_status'])
        ]

    def __str__(self):
        return f"{self.title} - {self.get_record_type_display()}"

    def get_file_extension(self):
        """
        Get file extension for icon determination
        """
        return os.path.splitext(self.file.name)[1].lower().replace('.', '')

    def get_icon_info(self):
        """
        Determine icon and color based on record type
        """
        RECORD_TYPE_ICONS = {
            RecordTypes.HEALTH_JOURNAL: {
                'icon': 'fas fa-book-medical',
                'color': 'bg-teal-100 text-teal-500'
            },
            RecordTypes.SELF_MONITORING: {
                'icon': 'fas fa-chart-line',
                'color': 'bg-indigo-100 text-indigo-500'
            },
            RecordTypes.MEDICATION_DIARY: {
                'icon': 'fas fa-pills',
                'color': 'bg-purple-100 text-purple-500'
            },
            RecordTypes.ADVANCE_DIRECTIVE: {
                'icon': 'fas fa-file-signature',
                'color': 'bg-orange-100 text-orange-500'
            },
            RecordTypes.SYMPTOM_TRACKING: {
                'icon': 'fas fa-notes-medical',
                'color': 'bg-pink-100 text-pink-500'
            },
            RecordTypes.IMAGING_REPORT: {
                'icon': 'fas fa-x-ray',
                'color': 'bg-blue-100 text-blue-500'
            },
            RecordTypes.THIRD_PARTY_RECORD: {
                'icon': 'fas fa-file-import',
                'color': 'bg-gray-100 text-gray-500'
            },

            RecordTypes.CLINICAL_NOTE: {
                'icon': 'fas fa-notes-medical',
                'color': 'bg-green-100 text-green-500'
            },
            RecordTypes.PRESCRIPTION: {
                'icon': 'fas fa-prescription-bottle-alt',
                'color': 'bg-purple-100 text-purple-500'
            },
            RecordTypes.LAB_RESULT: {
                'icon': 'fas fa-flask',
                'color': 'bg-green-100 text-green-500'
            },
            RecordTypes.DIAGNOSTIC_IMAGE: {
                'icon': 'fas fa-file-medical-alt',
                'color': 'bg-blue-100 text-blue-500'
            },
            RecordTypes.TREATMENT_PLAN: {
                'icon': 'fas fa-clipboard-list',
                'color': 'bg-yellow-100 text-yellow-500'
            },
            RecordTypes.DISCHARGE_SUMMARY: {
                'icon': 'fas fa-hospital-user',
                'color': 'bg-red-100 text-red-500'
            },
            RecordTypes.REFERRAL: {
                'icon': 'fas fa-user-md',
                'color': 'bg-cyan-100 text-cyan-500'
            },
            RecordTypes.PROCEDURE_REPORT: {
                'icon': 'fas fa-hospital',
                'color': 'bg-red-100 text-red-500'
            },
            RecordTypes.MEDICAL_CERTIFICATE: {
                'icon': 'fas fa-file-medical',
                'color': 'bg-green-100 text-green-500'
            },


            RecordTypes.INSURANCE_VERIFICATION: {
                'icon': 'fas fa-shield-alt',
                'color': 'bg-blue-100 text-blue-500'
            },
            RecordTypes.CLAIM_DOCUMENT: {
                'icon': 'fas fa-file-invoice-dollar',
                'color': 'bg-green-100 text-green-500'
            },
            RecordTypes.BENEFITS_EXPLANATION: {
                'icon': 'fas fa-dollar-sign',
                'color': 'bg-yellow-100 text-yellow-500'
            },
            RecordTypes.PRIOR_AUTHORIZATION: {
                'icon': 'fas fa-check-circle',
                'color': 'bg-purple-100 text-purple-500'
            },
            RecordTypes.COVERAGE_UPDATE: {
                'icon': 'fas fa-sync',
                'color': 'bg-indigo-100 text-indigo-500'
            },
            RecordTypes.POLICY_DOCUMENT: {
                'icon': 'fas fa-file-contract',
                'color': 'bg-orange-100 text-orange-500'
            },


            'default': {
                'icon': 'fas fa-file-medical',
                'color': 'bg-gray-100 text-gray-500'
            }
        }

        return RECORD_TYPE_ICONS.get(self.record_type, RECORD_TYPE_ICONS['default'])

    def is_prescription(self):
        """Check if this record is a prescription."""
        return self.record_type == RecordTypes.PRESCRIPTION

    def can_be_refilled(self):
        """
        Check if prescription can be refilled
        """
        return (
                self.is_prescription() and
                self.prescription_status == PrescriptionStatus.ACTIVE and
                self.refills_remaining > 0
        )



class ShareableLink(models.Model):
    ACCESS_LEVELS = (
        ('view', 'View Only'),
        ('annotate', 'Can Annotate'),
        ('edit', 'Can Edit'),
    )

    record = models.ForeignKey('MedicalRecord', on_delete=models.CASCADE, related_name='share_links')
    token = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    access_level = models.CharField(max_length=20, choices=[('view', 'View Only'), ('download', 'View and Download')])
    last_accessed = models.DateTimeField(null=True, blank=True)
    access_count = models.IntegerField(default=0)

    shared_with_emails = models.TextField(blank=True,null=True,help_text="Comma-separated list of emails")
    require_email_validation = models.BooleanField(default=False, help_text="Only allow access to these emails")

    def is_valid(self):
        return timezone.now() < self.expires_at

    def record_access(self):
        self.last_accessed = timezone.now()
        self.access_count += 1
        self.save()

    def __str__(self):
        return f"Share link for {self.record.title} (expires: {self.expires_at})"



class AccessControlRecordType(models.Model):
    """
    Many-to-many relationship table for AccessControl and record types
    """
    access_control = models.ForeignKey('AccessControl', on_delete=models.CASCADE,
                                       related_name='granted_record_types_link')
    record_type = models.CharField(max_length=50, choices=RecordTypes.choices())

    class Meta:
        unique_together = ('access_control', 'record_type')

    def __str__(self):
        return f"{self.access_control} - {self.get_record_type_display()}"


class AccessTypesManager:
    """
    Base manager class for record types relationships
    """

    def __init__(self, parent_object):
        self.parent_object = parent_object
        self.related_model = None
        self.relation_field_name = None

    def set(self, record_types):
        """
        Set the record types for the parent object
        """
        # Delete existing entries
        self.related_model.objects.filter(**{self.relation_field_name: self.parent_object}).delete()

        # Create new entries
        for record_type in record_types:
            self.related_model.objects.create(
                **{self.relation_field_name: self.parent_object, 'record_type': record_type}
            )

    def all(self):
        """
        Return all record types for the parent object
        """
        return self.related_model.objects.filter(**{self.relation_field_name: self.parent_object})

    def values_list(self, field, flat=False):
        """
        Return a list of record type values
        """
        qs = self.all()
        if flat:
            return [getattr(item, field) for item in qs]
        return [(getattr(item, field),) for item in qs]


class RecordTypesManager(AccessTypesManager):
    """
    Manager class for AccessRequest record types
    """

    def __init__(self, access_request):
        super().__init__(access_request)
        from .models import AccessRequestRecordType
        self.related_model = AccessRequestRecordType
        self.relation_field_name = 'access_request'


class AccessControlRecordTypesManager(AccessTypesManager):
    """
    Manager class for AccessControl record types
    """

    def __init__(self, access_control):
        super().__init__(access_control)
        from .models import AccessControlRecordType
        self.related_model = AccessControlRecordType
        self.relation_field_name = 'access_control'


class AccessControl(models.Model):
    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='granted_access')
    requester = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_access')
    request = models.ForeignKey('AccessRequest', on_delete=models.CASCADE, related_name='access_controls', null=True,blank=True)
    date_granted = models.DateTimeField(auto_now_add=True)
    valid_until = models.DateTimeField()
    purpose = models.TextField(blank=True)
    blockchain_tx_hash = models.CharField(max_length=66)  # Transaction hash on blockchain
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ('patient', 'requester')

    def __str__(self):
        return f"Access: {self.patient.get_full_name()} -> {self.requester.get_full_name()}"

    @property
    def granted_record_types(self):
        return AccessControlRecordTypesManager(self)


class AccessRequestRecordType(models.Model):
    """
    Many-to-many relationship table for AccessRequest and record types
    """
    access_request = models.ForeignKey('AccessRequest', on_delete=models.CASCADE,
                                       related_name='requested_record_types_link')
    record_type = models.CharField(max_length=50, choices=RecordTypes.choices())

    class Meta:
        unique_together = ('access_request', 'record_type')

    def __str__(self):
        return f"{self.access_request} - {self.get_record_type_display()}"


class AccessRequest(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
        ('REVOKED', 'Revoked'),
    )


    patient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='access_requests')
    requester = models.ForeignKey(User, on_delete=models.CASCADE, related_name='requested_access')
    purpose = models.TextField()
    date_requested = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    blockchain_tx_hash = models.CharField(max_length=66, blank=True, null=True)
    requested_duration = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(365)],  # Ensure this is present
        help_text="Duration in days (1 to 365)"
    )
    supporting_document = models.FileField(upload_to='access_requests/', blank=True, null=True)


    class Meta:
        ordering = ['-date_requested']

    def __str__(self):
        return f"Request: {self.requester.get_full_name()} -> {self.patient.get_full_name()}"


class AccessGrant(models.Model):
    ACCESS_LEVELS = (
        ('VIEW', 'View Only'),
        ('EDIT', 'Edit'),
        ('FULL', 'Full Access'),
    )

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.OneToOneField(AccessRequest, on_delete=models.CASCADE, related_name='grant')
    granted_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='granted_accesses')
    granted_to = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_accesses')
    date_granted = models.DateTimeField(default=timezone.now)
    validity_days = models.PositiveIntegerField()
    expiry_date = models.DateTimeField()
    access_level = models.CharField(max_length=10, choices=ACCESS_LEVELS, default='VIEW')
    is_active = models.BooleanField(default=True)
    grant_notes = models.TextField(blank=True)
    blockchain_tx_hash = models.CharField(max_length=66, blank=True)

    def save(self, *args, **kwargs):
        # Calculate expiry date when saving
        if not self.expiry_date:
            self.expiry_date = self.date_granted + timezone.timedelta(days=self.validity_days)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Access for {self.granted_to} granted by {self.granted_by} - Expires: {self.expiry_date.strftime('%Y-%m-%d')}"


class AccessLog(models.Model):
    ACTION_CHOICES = [
        ('VIEW', 'Viewed'),
        ('UPDATE', 'Updated'),
        ('UPLOAD', 'Uploaded'),
        ('ACCESS', 'Accessed')
    ]

    record = models.ForeignKey('MedicalRecord', on_delete=models.CASCADE)
    share_link = models.ForeignKey(ShareableLink, on_delete=models.CASCADE,blank=True,null=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    patient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='access_logs', blank=True, null=True)
    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    timestamp = models.DateTimeField(auto_now_add=True)
    blockchain_tx = models.CharField(max_length=255, null=True, blank=True)
    details = models.TextField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ['-timestamp']


class BlockchainTransaction(models.Model):
    TRANSACTION_TYPES = (
        ('RECORD_UPLOAD', 'Record Upload'),
        ('ACCESS_GRANT', 'Access Grant'),
        ('ACCESS_REVOKE', 'Access Revocation'),
        ('ACCESS_REQUEST', 'Access Request'),
        ('CLAIM_VERIFICATION', 'Claim Verification'),
    )

    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPES)
    tx_hash = models.CharField(max_length=66, unique=True)
    from_address = models.CharField(max_length=255)
    to_address = models.CharField(max_length=255, blank=True, null=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=10, default='ETH')
    gas_used = models.BigIntegerField(blank=True, null=True)
    status = models.BooleanField(default=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        return f"{self.get_transaction_type_display()}: {self.tx_hash[:10]}..."