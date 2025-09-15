from django.urls import path
from . import views

app_name = 'core'  # Namespacing the app

urlpatterns = [
    path('', views.index, name='home'),
    path('features/', views.features, name='features'),
    path('pricing/', views.pricing, name='pricing'),
    path('contact/', views.contact, name='contact'),
]
