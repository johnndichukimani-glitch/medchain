
from django.http import HttpResponseForbidden
from django.urls import resolve


class RoleBasedPermissionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            url_name = resolve(request.path_info).url_name
            user_role = request.user.role

            # Define role-based permissions for URLs
            role_permissions = {
                'patient': ['dashboard', 'profile', 'upload_record', 'view_record',
                            'manage_access', 'grant_access', 'revoke_access'],
                'doctor': ['dashboard', 'profile', 'patient_records', 'add_medical_report',
                           'prescribe_medication'],
                'insurance': ['dashboard', 'profile', 'claims', 'approvals'],
                'admin': ['dashboard', 'profile', 'user_management', 'system_logs'],
            }

            # Check if user has permission to access the URL
            if url_name not in role_permissions.get(user_role, []) and not request.user.is_superuser:
                return HttpResponseForbidden("You don't have permission to access this page.")

        response = self.get_response(request)
        return response