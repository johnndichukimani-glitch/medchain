import os
import sys

# Add the project root directory to the Python path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'medchain.settings')
django.setup()

from django.contrib.auth import get_user_model


def create_admin_user(email, first_name, last_name, password):
    """
    Programmatically create a superuser

    Args:
        email (str): Admin email address
        first_name (str): First name
        last_name (str): Last name
        password (str): User password

    Returns:
        User: Created admin user
    """
    User = get_user_model()

    try:
        # Check if user already exists
        existing_user = User.objects.filter(email=email).first()
        if existing_user:
            print(f"User with email {email} already exists.")
            return existing_user

        # Create superuser
        admin_user = User.objects.create_superuser(
            username=email.split('@')[0],  # Generate username from email
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            role='ADMIN'
        )

        print(f"Admin user {email} created successfully.")
        return admin_user

    except Exception as e:
        print(f"Error creating admin user: {e}")
        return None


# Example usage
if __name__ == '__main__':
    create_admin_user(
        email='admin2@gmail.com',
        first_name='MedChain',
        last_name='Admin',
        password='@Med12345'
    )