from django.urls import path

from doctor import views
app_name = 'doctor'
# Dashboard
urlpatterns = [
    # Prescriptions
    path('prescriptions/', views.doctor_prescriptions, name='prescriptions'),
    path('prescriptions/<int:prescription_id>/', views.prescription_detail, name='prescription_detail'),
    path('api/get-patient-record-types/', views.get_patient_record_types, name='get_patient_record_types'),

    ]