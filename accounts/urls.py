from django.urls import path
from . import views
from django.contrib.auth import views as auth_views

app_name = 'accounts'
urlpatterns = [
    # User registration
    path('register/', views.register, name='register'),

    # Custom login and logout
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # Custom password reset
    path('password-reset/',
         views.password_reset_view,
         name='password_reset'),

    path('password-reset/done/',
         views.password_reset_done_view,
         name='password_reset_done'),

    path('password-reset-confirm/<uidb64>/<token>/',
         views.password_reset_confirm_view,
         name='password_reset_confirm'),

    path('password-reset-complete/',
         views.password_reset_complete_view,
         name='password_reset_complete'),

    path('settings/', views.settings_view, name='settings'),
    path('settings/reset-token/', views.reset_security_token, name='reset_security_token'),
    path('settings/reset-security/', views.reset_security_settings, name='reset_security_settings'),

    # Dashboard and approval

    path('approval-list/', views.approval_list, name='approval_list'),
    path('approve/<int:user_id>/', views.approve_user, name='approve_user'),

    path('patient-profile/<int:patient_id>/', views.patient_profile, name='patient_profile'),

    path('all-users',views.user_list_view,name='user_list'),


]