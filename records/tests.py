from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from records.models import MedicalRecord, AccessRequest


class MedicalRecordTests(TestCase):
    def setUp(self):
        # Create test users
        self.patient = User.objects.create_user(
            email='patient@example.com',
            password='testpassword',
            role='PATIENT',
            first_name='Patient',
            last_name='Test',
            is_approved=True
        )

        self.doctor = User.objects.create_user(
            email='doctor@example.com',
            password='testpassword',
            role='DOCTOR',
            first_name='Doctor',
            last_name='Test',
            is_approved=True
        )

        # Create test record
        self.record = MedicalRecord.objects.create(
            patient=self.patient,
            title='Test Record',
            description='Test Description',
            record_type='PDF',
            ipfs_hash='test_hash',
            blockchain_hash='test_blockchain_hash',
            encryption_key='test_key',
            uploaded_by=self.patient
        )

    def test_patient_can_view_own_record(self):
        self.client.login(email='patient@example.com', password='testpassword')
        response = self.client.get(reverse('view_record', args=[self.record.id]))
        self.assertEqual(response.status_code, 200)

    def test_doctor_cannot_view_record_without_access(self):
        self.client.login(email='doctor@example.com', password='testpassword')
        response = self.client.get(reverse('view_record', args=[self.record.id]))
        self.assertEqual(response.status_code, 302)  # Redirects to dashboard

    def test_doctor_can_request_access(self):
        self.client.login(email='doctor@example.com', password='testpassword')
        response = self.client.post(reverse('request_access', args=[self.record.id]))

        # Check if access request created
        access_request = AccessRequest.objects.filter(
            record=self.record,
            requester=self.doctor
        ).first()

        self.assertIsNotNone(access_request)
        self.assertEqual(access_request.status, 'PENDING')

    def test_patient_can_approve_access(self):
        # Create access request
        access_request = AccessRequest.objects.create(
            record=self.record,
            requester=self.doctor,
            status='PENDING'
        )

        self.client.login(email='patient@example.com', password='testpassword')

        # Mock blockchain interaction
        with patch('blockchain.web3_utils.grant_access') as mock_grant:
            mock_grant.return_value = 'test_tx_hash'

            response = self.client.post(reverse('approve_access', args=[access_request.id]))

            # Refresh from database
            access_request.refresh_from_db()

            self.assertEqual(access_request.status, 'APPROVED')
            self.assertEqual(access_request.blockchain_tx, 'test_tx_hash')