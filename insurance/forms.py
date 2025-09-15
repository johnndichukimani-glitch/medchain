from django import forms

from insurance.models import AppealDocument, Appeal


class CommentForm(forms.Form):
    """
    Form for adding comments to a claim
    """
    content = forms.CharField(
        widget=forms.Textarea(
            attrs={
                'class': 'w-full p-3 bg-gray-700 text-white rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500',
                'rows': '3',
                'placeholder': 'Type your message here...'
            }
        ),
        required=True,
        error_messages={'required': 'Comment content cannot be empty.'}
    )


class ClaimVerificationForm(forms.Form):
    doctor_notes = forms.CharField(
        widget=forms.Textarea,
        required=False,
        help_text="Add any additional information that might be helpful for the insurance provider."
    )
    verified_records = forms.MultipleChoiceField(
        widget=forms.CheckboxSelectMultiple,
        required=True,
        error_messages={'required': 'You must verify at least one medical record'}
    )

    def __init__(self, *args, **kwargs):
        medical_records = kwargs.pop('medical_records', None)
        super().__init__(*args, **kwargs)

        if medical_records:
            self.fields['verified_records'].choices = [
                (str(record.id), str(record.record_type)) for record in medical_records
            ]

class ClaimAppealForm(forms.Form):
    """Form for submitting an appeal for a rejected claim."""
    reason = forms.ChoiceField(
        choices=Appeal.REASON_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
        label="Reason for Appeal"
    )

    additional_information = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
        required=True,
        label="Explanation",
        help_text="Please provide details about why you believe this claim should be reconsidered."
    )

    # Changed to MultipleFileField instead of FileField with multiple=True
    supporting_documents = forms.FileField(
        widget=forms.ClearableFileInput(attrs={'class': 'form-control'}),
        required=False,
        label="Supporting Documents",
        help_text="Upload any relevant documents that support your appeal (doctor's notes, receipts, additional information, etc.)"
    )

    document_types = forms.MultipleChoiceField(
        choices=AppealDocument.DOCUMENT_TYPES,
        widget=forms.CheckboxSelectMultiple(),
        required=False,
        label="Document Types",
        help_text="Select the types of documents you are uploading"
    )

    def clean(self):
        cleaned_data = super().clean()
        supporting_documents = self.files.getlist('supporting_documents')
        document_types = cleaned_data.get('document_types')

        if supporting_documents and not document_types:
            self.add_error('document_types', "Please select at least one document type for your uploads")

        if document_types and not supporting_documents:
            self.add_error('supporting_documents', "You selected document types but didn't upload any files")

        return cleaned_data