from django.urls import path
from . import views

app_name = 'insurance'

urlpatterns = [
    # Patient Routes
    path('submit/', views.submit_claim, name='submit_claim'),
    path('claims/<int:claim_id>/appeal/', views.appeal_claim_view, name='appeal_claim'),
    path('appeals/<int:appeal_id>/process/', views.process_appeal_view, name='process_appeal'),
    path('claims/<int:claim_id>/verify/', views.doctor_verify_claim_view, name='verify_claim'),
    path('claims/', views.claims_list, name='claims'),
    path('claim/<int:claim_id>/', views.claim_detail, name='claim_detail'),
    path('claim/<int:claim_id>/add-comment', views.add_comment, name='add_comment'),
    path('claim-history/', views.claim_history, name='claim_history'),
    # Insurance Provider Routes
    path('process/<int:claim_id>/', views.process_claim_view, name='process_claim'),
   

    # Blockchain Verification
    path('verify/<int:claim_id>/', views.verify_blockchain_record, name='verify_blockchain_record'),
]
