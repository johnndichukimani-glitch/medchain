from datetime import datetime, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.http import JsonResponse
from django.shortcuts import redirect, render, get_object_or_404
from django.utils import timezone

from records.models import AccessControl, MedicalRecord, RecordTypes, PrescriptionStatus, AccessLog, AccessRequest



@login_required
def doctor_prescriptions(request):
    if request.user.role != 'DOCTOR':
        return redirect('home')

    # Get prescriptions created by this doctor
    prescriptions = MedicalRecord.objects.filter(
        uploaded_by=request.user,
        record_type=RecordTypes.PRESCRIPTION
    ).select_related('patient').order_by('-record_date')

    # Apply filters based on request parameters
    # 1. Status filter
    status = request.GET.get('status')
    if status:
        prescriptions = prescriptions.filter(prescription_status=status)

    # 2. Search filter
    search_query = request.GET.get('search')
    if search_query:
        prescriptions = prescriptions.filter(
            Q(patient__first_name__icontains=search_query) |
            Q(patient__last_name__icontains=search_query)
        )

    # 3. Date range filter
    date_range = request.GET.get('date_range')
    today = datetime.now().date()
    if date_range == 'today':
        prescriptions = prescriptions.filter(record_date=today)
    elif date_range == 'week':
        week_start = today - timedelta(days=today.weekday())
        prescriptions = prescriptions.filter(record_date__gte=week_start)
    elif date_range == 'month':
        month_start = today.replace(day=1)
        prescriptions = prescriptions.filter(record_date__gte=month_start)

    # Pagination
    paginator = Paginator(prescriptions, 9)  # Show 9 prescriptions per page
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'prescriptions': page_obj,
        'statuses': PrescriptionStatus.choices(),
        'current_filters': {
            'status': status,
            'search': search_query,
            'date_range': date_range
        }
    }

    return render(request, 'doctor/prescriptions.html', context)


@login_required
def prescription_detail(request, prescription_id):
    # Get the specific prescription, with permissions based on user role
    try:
        if request.user.role == 'DOCTOR':
            # Doctors can only view prescriptions they created
            prescription = MedicalRecord.objects.get(
                id=prescription_id,
                uploaded_by=request.user,
                record_type=RecordTypes.PRESCRIPTION
            )
        elif request.user.role == 'PATIENT':
            # Patients can only view their own prescriptions
            prescription = MedicalRecord.objects.get(
                id=prescription_id,
                patient=request.user,
                record_type=RecordTypes.PRESCRIPTION
            )
        else:
            # Other roles aren't allowed
            return redirect('home')
    except MedicalRecord.DoesNotExist:
        messages.error(request, "Prescription not found or you don't have permission to view it.")
        if request.user.role == 'DOCTOR':
            return redirect('doctor:prescriptions')
        else:
            return redirect('patient:prescriptions')

    patient = prescription.patient
    doctor = prescription.uploaded_by

    context = {
        'prescription': prescription,
        'patient': patient,
        'doctor': doctor,
    }

    return render(request, 'doctor/prescription_detail.html', context)

User = get_user_model()




@login_required
def get_patient_record_types(request):
    """API endpoint to get record types for a specific patient."""
    if request.user.role != 'DOCTOR':
        return JsonResponse({'error': 'Access denied'}, status=403)

    patient_id = request.GET.get('patient_id')
    if not patient_id:
        return JsonResponse({'error': 'Patient ID is required'}, status=400)

    try:
        patient = User.objects.get(id=patient_id, role='PATIENT')

        # Get record types for this patient's medical records
        record_types = RecordTypes.choices().filter(medicalrecord__patient=patient).distinct()

        # If no specific record types for the patient, return all available record types
        if not record_types.exists():
            record_types = RecordTypes.choices()

        return JsonResponse({
            'record_types': [{'id': rt.id, 'name': rt.name} for rt in record_types]
        })
    except User.DoesNotExist:
        return JsonResponse({'error': 'Patient not found'}, status=404)
    except Exception as e:
        # Log the error server-side
        print(f"Error in get_patient_record_types: {str(e)}")
        return JsonResponse({'error': 'Internal server error'}, status=500)







