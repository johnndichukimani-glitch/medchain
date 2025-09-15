from django import forms
from django.contrib.auth.forms import UserCreationForm, PasswordChangeForm
from .models import User, PatientProfile, DoctorProfile, InsuranceProviderProfile


class UserRegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=30, required=True)
    last_name = forms.CharField(max_length=30, required=True)
    role = forms.ChoiceField(choices=User.ROLE_CHOICES, required=True)

    class Meta:
        model = User
        fields = ['email', 'first_name', 'last_name', 'role', 'password1', 'password2']

    def clean_email(self):
        email = self.cleaned_data.get('email').strip()

        # Check if email already exists
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")

        return email

    def save(self, commit=True):
        user = super().save(commit=False)

        # Generate a unique username based on email
        base_username = self.cleaned_data['email'].split('@')[0]
        username = base_username
        counter = 1

        # Ensure username is unique
        while User.objects.filter(username=username).exists():
            username = f"{base_username}_{counter}"
            counter += 1

        user.username = username
        user.email = self.cleaned_data['email']

        if commit:
            user.save()
        return user


class PatientProfileForm(forms.ModelForm):
    date_of_birth = forms.DateField(
        widget=forms.DateInput(attrs={'type': 'date'}),
        required=True
    )
    blood_group = forms.ChoiceField(choices=PatientProfile.BLOOD_GROUP_CHOICES, required=True)
    allergies = forms.CharField(widget=forms.Textarea, required=False)
    emergency_contact = forms.CharField(max_length=15, required=True)

    class Meta:
        model = PatientProfile
        fields = ['date_of_birth', 'blood_group', 'allergies', 'emergency_contact']


class DoctorProfileForm(forms.ModelForm):
    specialty = forms.CharField(max_length=100, required=True)
    license_number = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={'id': 'id_doctor_license_number'})
    )
    years_of_experience = forms.IntegerField(min_value=0, required=True)

    class Meta:
        model = DoctorProfile
        fields = ['specialty', 'license_number', 'years_of_experience']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_instance = kwargs.get('instance')

    def clean_license_number(self):
        license_number = self.cleaned_data.get('license_number')

        # If this is an update and license number hasn't changed, it's valid
        if self.original_instance and license_number == self.original_instance.license_number:
            return license_number

        # Check for existing license numbers excluding the current instance
        existing = DoctorProfile.objects.exclude(
            pk=self.original_instance.pk if self.original_instance else None
        ).filter(license_number=license_number)

        if existing.exists():
            raise forms.ValidationError("This license number is already in use.")

        return license_number


class InsuranceProfileForm(forms.ModelForm):
    company_name = forms.CharField(max_length=100, required=True)
    license_number = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={'id': 'id_insurance_license_number'})
    )

    class Meta:
        model = InsuranceProviderProfile
        fields = ['company_name', 'license_number']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original_instance = kwargs.get('instance')

    def clean_license_number(self):
        license_number = self.cleaned_data.get('license_number')

        # If this is an update and license number hasn't changed, it's valid
        if self.original_instance and license_number == self.original_instance.license_number:
            return license_number

        # Check for existing license numbers excluding the current instance
        existing = InsuranceProviderProfile.objects.exclude(
            pk=self.original_instance.pk if self.original_instance else None
        ).filter(license_number=license_number)

        if existing.exists():
            raise forms.ValidationError("This license number is already in use.")

        return license_number

class UserSettingsForm(forms.ModelForm):

    profile_picture = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'w-full p-2 rounded-lg bg-gray-700 text-gray-100 file:mr-4 file:rounded-md file:border-0 file:bg-blue-600 file:px-4 file:py-2 file:text-sm file:text-white hover:file:bg-blue-700',
            'accept': 'image/*'
        })
    )

    class Meta:
        model = User
        fields = [
            'first_name',
            'last_name',
            'email',
            'profile_picture',

        ]
        widgets = {
            'first_name': forms.TextInput(attrs={'class': 'w-full p-2  rounded-lg bg-gray-700 text-gray-100'}),
            'last_name': forms.TextInput(attrs={'class': 'w-full p-2  rounded-lg bg-gray-700 text-gray-100'}),
            'email': forms.EmailInput(attrs={'class': 'w-full p-2  rounded-lg bg-gray-700 text-gray-100'}),
        }

    def clean_email(self):
        email = self.cleaned_data.get('email').strip()

        if User.objects.exclude(pk=self.instance.pk).filter(email=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)

        # Handle profile picture
        if 'profile_picture' in self.cleaned_data:
            user.profile_picture = self.cleaned_data['profile_picture']

        if commit:
            user.save()
        return user

class CustomPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Apply Tailwind classes to form fields
        for field_name, field in self.fields.items():
            field.widget.attrs.update({
                'class': 'w-full p-2  rounded-lg bg-gray-700 text-gray-100'
            })