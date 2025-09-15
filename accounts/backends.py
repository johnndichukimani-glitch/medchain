from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend
from web3 import Web3
from eth_account.messages import encode_defunct

class BlockchainBackend(BaseBackend):
    def authenticate(self, request, address=None, signature=None):
        if not address or not signature:
            return None

        # Message that was signed
        message = "Please sign this message to authenticate."
        message_encoded = encode_defunct(text=message)

        # Web3 instance
        w3 = Web3()

        try:
            # Recover the address from the signed message
            recovered_address = w3.eth.account.recover_message(message_encoded, signature=signature)

            if recovered_address.lower() == address.lower():
                User = get_user_model()

                user = User.objects.filter(eth_address__iexact=address).first()

                print("The user details: ", user)

                #Ensure user has a role
                if not user.role:
                    print(f'Assigning default role to {user.username}')
                    user.role = "PATIENT"  # Default role
                    user.save(update_fields=['role'])


                user.refresh_from_db()

                return user
        except Exception as e:
            print(f"Signature verification failed: {e}")
            return None

    def get_user(self, user_id):
        User = get_user_model()
        try:
            return User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None
