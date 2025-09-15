from django.contrib.auth.models import BaseUserManager,AbstractUser
from django.db import models
import uuid


class CustomUserManager(BaseUserManager):
    def _create_user(self, username, email, password=None, **extra_fields):
        """
        Create and save a user with the given username, email, and password.
        """
        if not email:
            raise ValueError('The Email must be set')

        # Normalize the email
        email = self.normalize_email(email)

        # Use email as username if not provided
        if not username:
            username = email.split('@')[0]  # Use part before @ as username

        user = self.model(
            username=username,
            email=email,
            **extra_fields
        )

        if password:
            user.set_password(password)

        user.save(using=self._db)
        return user

    def create_user(self, username, email, password=None, **extra_fields):
        """
        Create a standard user
        """
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        extra_fields.setdefault('is_active', True)

        return self._create_user(username, email, password, **extra_fields)

    def create_superuser(self, username, email, password=None, **extra_fields):
        """
        Create a superuser
        """
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('role', 'ADMIN')

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self._create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    ROLE_CHOICES = (
        ('PATIENT', 'Patient'),
        ('DOCTOR', 'Doctor'),
        ('INSURANCE', 'Insurance Provider'),
        ('ADMIN', 'Admin'),
    )

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    eth_address = models.CharField(max_length=42, blank=True, null=True)  # Blockchain public key
    eth_private_key = models.CharField(max_length=66, blank=True, null=True)  # Encrypted in production
    is_approved = models.BooleanField(default=False)

    profile_picture = models.ImageField(upload_to='profiles/', blank=True, null=True,default="https://img.freepik.com/free-photo/doctor-performing-medical-checkup-patient_23-2151196794.jpg")

    two_factor_enabled = models.BooleanField(default=False)
    biometric_enabled = models.BooleanField(default=False)
    last_password_change = models.DateTimeField(null=True, blank=True)
    security_token = models.UUIDField(default=uuid.uuid4, editable=False)
    encryption_enabled = models.BooleanField(default=True)
    access_notifications_enabled = models.BooleanField(default=True)

    objects = CustomUserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name', 'last_name']

    def generate_security_token(self):
        """Generate a new security token"""
        self.security_token = uuid.uuid4()
        self.save()

    def reset_security_settings(self):
        """Reset security settings to default"""
        self.two_factor_enabled = False
        self.biometric_enabled = False
        self.encryption_enabled = True
        self.access_notifications_enabled = True
        self.save()

    def save(self, *args, **kwargs):
        # Ensure username is set if not already set
        if not self.username:
            self.username = self.email.split('@')[0]
        super().save(*args, **kwargs)


class PatientProfile(models.Model):
    BLOOD_GROUP_CHOICES = (
        ('A+', 'A positive'),
        ('A-', 'A negative'),
        ('B+', 'B positive'),
        ('B-', 'B negative'),
        ('AB+', 'AB positive'),
        ('AB-', 'AB negative'),
        ('O+', 'O positive'),
        ('O-', 'O negative'),
    )

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='patient_profile')
    doctors = models.ManyToManyField('DoctorProfile', related_name='patients', blank=True)
    date_of_birth = models.DateField()
    blood_group = models.CharField(max_length=5, choices=BLOOD_GROUP_CHOICES)
    allergies = models.TextField(blank=True)
    emergency_contact = models.CharField(max_length=15)


class DoctorProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='doctor_profile')
    specialty = models.CharField(max_length=100)
    license_number = models.CharField(max_length=50, unique=True)
    years_of_experience = models.PositiveIntegerField()


class InsuranceProviderProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='insurance_profile')
    company_name = models.CharField(max_length=100)
    license_number = models.CharField(max_length=50, unique=True)


