from django.urls import path
from . import views

app_name = 'records'

urlpatterns = [
    # Patient views
    path('dashboard/', views.patient_dashboard, name='patient_dashboard'),
    path('upload/', views.upload_medical_record, name='upload_medical_record'),
    path('view-record/<int:record_id>/', views.view_medical_record, name='view_medical_record'),
    path('upload/<int:patient_id>/', views.upload_medical_record, name='upload_medical_record'),

    path('download/<int:record_id>/', views.download_record, name='download_record'),
    path('<int:record_id>/share/', views.share_medical_record, name='share_record_link'),
    path('<int:record_id>/share-form/', views.share_record_form, name='share_record_form'),
    path('shared/<str:token>/', views.access_shared_record, name='access_shared_record'),
    path('revoke-share/<int:link_id>/', views.revoke_share_link, name='revoke_share_link'),
    path('my-records/', views.patient_medical_records, name='my_records'),

    # Access management
    path('access/requests/', views.manage_access_requests, name='manage_access_requests'),
    path('access/request/<int:patient_id>/', views.request_access, name='request_access'),
    path('access/grant/<int:request_id>/', views.grant_access, name='grant_access'),
    path('access/deny/<int:request_id>/', views.deny_access, name='deny_access'),
    path('access/revoke/<int:access_id>/', views.revoke_access, name='revoke_access'),
    path('access/logs/', views.access_activity_logs, name='access_logs'),
    path('access-requests/', views.access_requests_view, name='access_requests'),
    path('access-request/<int:patient_id>/', views.request_access, name='request_access'),

    path('patients/',views.get_associated_users, name='get_associated_users'),
    path('patients/all/', views.get_all_patients, name='all_patients'),

    # Doctor views
    path('doctor/dashboard/', views.doctor_dashboard, name='doctor_dashboard'),

    path('doctor/diagnosis/<int:record_id>/', views.add_diagnosis, name='add_diagnosis'),

    # Insurance views
    path('insurance/dashboard/', views.insurance_dashboard, name='insurance_dashboard'),
    path('insurance/claim/<int:record_id>/', views.submit_insurance_claim, name='submit_insurance_claim'),


    # Admin views
    path('admin/dashboard/', views.admin_dashboard, name='admin_dashboard'),
    path('admin/audit-log/', views.audit_log, name='audit_log'),
    path('export-audit-log/', views.export_audit_log, name='export_audit_log'),
    path('admin/system-health/', views.system_health, name='system_health'),

    # Blockchain
    path('blockchain/refresh-auth/', views.refresh_blockchain_authentication, name='refresh_blockchain_auth'),
    path('verify/', views.verify_blockchain_record, name='verify_blockchain_record'),
    path('verify/<int:record_id>/', views.verify_blockchain_record, name='verify_blockchain_record'),
]