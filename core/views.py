from django.shortcuts import render

# Create your views here.

def index(request):
    return render(request,'landing/home.html')

def features(request):
    return render(request,'landing/features.html')

def pricing(request):
    return render(request,'landing/pricing.html')

def contact(request):
    return render(request,'landing/contact.html')