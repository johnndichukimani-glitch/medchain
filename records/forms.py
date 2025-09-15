
from .models import MedicalRecord, AccessRequest, AccessGrant, RecordTypes
from insurance.models import InsuranceClaim


from django import forms
from .models import MedicalRecord, RecordTypes

class MedicalRecordForm(forms.ModelForm):
    class Meta:
        model = MedicalRecord
        fields = [
            'title',
            'description',
            'record_type',
            'file',
            # Prescription-specific fields
            'medication',
            'dosage',
            'instructions',
            'refills_remaining'
        ]
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control','id':'id_title'}),
            'description': forms.Textarea(attrs={'class': 'form-control','id':'id_description', 'rows': 3}),
            'record_type': forms.Select(attrs={'class': 'form-control','id':'id_record_type'}),
            'medication': forms.TextInput(attrs={'class': 'form-control','id':'id_medication'}),
            'dosage': forms.TextInput(attrs={'class': 'form-control','id':'id_dosage'}),
            'instructions': forms.Textarea(attrs={'class': 'form-control','id':'id_instructions', 'rows': 3}),
            'refills_remaining': forms.NumberInput(attrs={'class': 'form-control','id':'id_refills_remaining','min':0}),
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super(MedicalRecordForm, self).__init__(*args, **kwargs)

        # Make prescription-specific fields not required by default
        self.fields['medication'].required = False
        self.fields['dosage'].required = False
        self.fields['instructions'].required = False
        self.fields['refills_remaining'].required = False

        # Filter record types based on user role
        if user:
            role = user.role
            all_choices = dict(RecordTypes.choices())

            if role == 'PATIENT':
                # Patient can only upload patient-specific record types
                patient_record_types = [
                    RecordTypes.HEALTH_JOURNAL,
                    RecordTypes.SELF_MONITORING,
                    RecordTypes.MEDICATION_DIARY,
                    RecordTypes.ADVANCE_DIRECTIVE,
                    RecordTypes.SYMPTOM_TRACKING,
                    RecordTypes.THIRD_PARTY_RECORD,
                    RecordTypes.IMAGING_REPORT
                ]
                self.fields['record_type'].choices = [(k, all_choices[k]) for k in patient_record_types]

            elif role == 'DOCTOR' or role == 'PROVIDER':
                # Providers can upload provider-specific record types (including prescriptions)
                provider_record_types = [
                    RecordTypes.PRESCRIPTION,
                    RecordTypes.CLINICAL_NOTE,
                    RecordTypes.LAB_RESULT,
                    RecordTypes.DIAGNOSTIC_IMAGE,
                    RecordTypes.TREATMENT_PLAN,
                    RecordTypes.DISCHARGE_SUMMARY,
                    RecordTypes.REFERRAL,
                    RecordTypes.PROCEDURE_REPORT,
                    RecordTypes.MEDICAL_CERTIFICATE,
                ]
                self.fields['record_type'].choices = [(k, all_choices[k]) for k in provider_record_types]

            elif role == 'INSURANCE':
                # Insurance can upload insurance-specific record types
                insurance_record_types = [
                    RecordTypes.INSURANCE_VERIFICATION,
                    RecordTypes.CLAIM_DOCUMENT,
                    RecordTypes.BENEFITS_EXPLANATION,
                    RecordTypes.PRIOR_AUTHORIZATION,
                    RecordTypes.COVERAGE_UPDATE,
                    RecordTypes.POLICY_DOCUMENT,
                ]
                self.fields['record_type'].choices = [(k, all_choices[k]) for k in insurance_record_types]

    def clean(self):
        cleaned_data = super().clean()
        record_type = cleaned_data.get('record_type')

        # If record type is prescription, validate prescription-specific fields
        if record_type == RecordTypes.PRESCRIPTION:
            medication = cleaned_data.get('medication')
            dosage = cleaned_data.get('dosage')

            if not medication:
                self.add_error('medication', 'Medication is required for prescriptions')
            if not dosage:
                self.add_error('dosage', 'Dosage is required for prescriptions')

        return cleaned_data


class AccessRequestForm(forms.ModelForm):
    """Form for requesting access to medical records"""

    # Add custom fields to match the template
    purpose = forms.ChoiceField(
        choices=[
            ('', 'Select a reason...'),
            ('consultation', 'New consultation'),
            ('followup', 'Follow-up care'),
            ('emergency', 'Emergency care'),
            ('referral', 'Specialist referral'),
            ('other', 'Other (please specify)'),
        ],
        widget=forms.Select(attrs={
            'class': 'w-full bg-gray-700 text-white rounded-lg px-4 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500'})
    )

    other_purpose = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full bg-gray-700 text-white rounded-lg px-4 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500',
            'placeholder': 'Specify your reason for access...'})
    )

    requested_duration = forms.IntegerField(  # Renamed to match the model field
        initial=30,
        widget=forms.NumberInput(attrs={
            'class': 'w-full bg-gray-700 text-white rounded-lg px-4 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500',
            'min': 1,
            'max': 365,
            'step': 1,
        }),
        help_text="Duration in days (1 to 365)"
    )

    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'rows': 3,
                                     'class': 'w-full bg-gray-700 text-white rounded-lg px-4 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500',
                                     'placeholder': 'Any additional information that will help the patient understand your request...'})
    )

    terms = forms.BooleanField(
        required=True,
        widget=forms.CheckboxInput(attrs={'class': 'focus:ring-blue-500 h-4 w-4 text-blue-600 border-gray-500 rounded'})
    )

    class Meta:
        model = AccessRequest
        fields = ['requester', 'patient', 'purpose', 'requested_duration', 'supporting_document']

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super(AccessRequestForm, self).__init__(*args, **kwargs)

        if user and not user.is_staff:
            # If the user is not staff, pre-fill and disable the requester field
            self.fields['requester'].initial = user
            self.fields['requester'].disabled = True

        # Hide the model fields that we're handling differently
        self.fields['requester'].widget = forms.HiddenInput()
        self.fields['patient'].widget = forms.HiddenInput()

    def clean(self):
        cleaned_data = super().clean()

        # Handle the purpose field based on the dropdown selection
        purpose_value = cleaned_data.get('purpose')
        other_purpose = cleaned_data.get('other_purpose')

        if purpose_value == 'other' and other_purpose:
            # If "Other" is selected, use the text from other_purpose
            cleaned_data['purpose'] = f"Other: {other_purpose}"
        elif purpose_value == 'other' and not other_purpose:
            # If "Other" is selected but no reason is provided, raise an error
            self.add_error('other_purpose', 'Please specify your reason for access.')

        # Validate requested_duration field
        requested_duration = cleaned_data.get('requested_duration')
        if requested_duration:
            if requested_duration < 1 or requested_duration > 365:
                self.add_error('requested_duration', 'Duration must be between 1 and 365 days.')

        return cleaned_data


class AccessGrantForm(forms.ModelForm):
    """Form for granting access to medical records"""

    class Meta:
        model = AccessGrant
        fields = ['request', 'granted_by', 'granted_to', 'validity_days', 'access_level', 'grant_notes']
        widgets = {
            'validity_days': forms.NumberInput(attrs={'min': 1, 'max': 365}),
            'grant_notes': forms.Textarea(attrs={'rows': 3})
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        request_id = kwargs.pop('request_id', None)
        super(AccessGrantForm, self).__init__(*args, **kwargs)

        if user:
            # Pre-fill the granted_by field with the current user
            self.fields['granted_by'].initial = user
            self.fields['granted_by'].disabled = True

        if request_id:
            try:
                # Get the request and pre-fill related fields
                access_request = AccessRequest.objects.get(pk=request_id)
                self.fields['request'].initial = access_request
                self.fields['request'].disabled = True
                self.fields['granted_to'].initial = access_request.requester
                self.fields['granted_to'].disabled = True
            except AccessRequest.DoesNotExist:
                pass


class InsuranceClaimForm(forms.ModelForm):
    class Meta:
        model = InsuranceClaim
        fields = [
            'patient',
            'insurance_provider',
            'claim_reference',
            'description',
            'amount',
            'medical_records'
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
            'amount': forms.NumberInput(attrs={'step': '0.01'}),
        }