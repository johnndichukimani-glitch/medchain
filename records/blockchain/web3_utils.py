import datetime
import os
import json
import hashlib
import secrets
import uuid

from web3 import Web3
from dotenv import load_dotenv

from medchain.settings import LOCAL_NODE_URL

from web3.exceptions import TransactionNotFound
from django.utils import timezone
from django.conf import settings
import logging

logger = logging.getLogger(__name__)


load_dotenv()
logger = logging.getLogger(__name__)

w3 = Web3(Web3.HTTPProvider(LOCAL_NODE_URL))

# Create a custom POA middleware function
def custom_poa_middleware(make_request, web3_instance):
    """Custom implementation of geth_poa_middleware for compatibility with POA chains"""

    def middleware(method, params):
        # Handle the specific case that the middleware normally handles
        if method == "eth_getBlockByNumber" or method == "eth_getBlockByHash":
            result = make_request(method, params)
            # No need to modify the result in most cases
            return result
        return make_request(method, params)

    return middleware


def get_web3_connection():
    """Establish connection to the blockchain (Ethereum node) with fallbacks"""
    # List of possible provider URLs to try
    provider_urls = [
        os.environ.get('LOCAL_NODE_URL', 'http://localhost:8545'),
        f"https://mainnet.infura.io/v3/{os.environ.get('INFURA_PROJECT_ID')}",  # Infura
        'http://localhost:7545',  # Default Ganache UI port
        'http://localhost:8545',  # Default Ganache CLI port
        'http://127.0.0.1:7545',
        'http://127.0.0.1:8545'
    ]

    # Remove duplicates and empty values
    provider_urls = list(dict.fromkeys(filter(None, provider_urls)))

    # Try each provider until one works
    connection_errors = []

    for provider_url in provider_urls:
        try:
            w3 = Web3(Web3.HTTPProvider(provider_url))

            if w3.is_connected():
                print(f"Successfully connected to Ethereum node at {provider_url}")
                return w3
        except Exception as e:
            connection_errors.append(f"Failed to connect to {provider_url}: {str(e)}")
            continue

    # If we reach here, all connections failed
    error_msg = "Failed to connect to any Ethereum node. Errors: " + "; ".join(connection_errors)
    raise ConnectionError(error_msg)


def get_contract():
    """Get the Ethereum contract instance and Web3 connection"""
    # Connect to the local Ethereum node
    w3 = Web3(Web3.HTTPProvider(settings.LOCAL_NODE_URL))

    # Ensure the connection is successful
    if not w3.is_connected():
        raise Exception("Failed to connect to Ethereum node")

    # DEBUGGING: Print network information
    print(f"Connected to network with chain ID: {w3.eth.chain_id}")
    print(f"Current block number: {w3.eth.block_number}")

    # Get the contract instance
    contract_address = settings.CONTRACT_ADDRESS
    print(f"Contract address: {contract_address}")

    # DEBUGGING: Verify contract existence
    code = w3.eth.get_code(contract_address)
    print(f"Contract code exists: {len(code) > 2}")

    contract = w3.eth.contract(
        address=contract_address,
        abi=settings.CONTRACT_ABI
    )

    return contract, w3



# Function to encrypt private key
def encrypt_private_key(private_key, passphrase):
    """Encrypt a private key before storing in database"""
    from cryptography.fernet import Fernet
    from django.conf import settings

    key = hashlib.sha256(passphrase.encode()).digest()[:32]
    f = Fernet(settings.ENCRYPTION_KEY)
    encrypted_key = f.encrypt(private_key.encode())
    return encrypted_key.decode()


# Function to decrypt private key
def decrypt_private_key(encrypted_key, passphrase):
    """Decrypt a stored private key"""
    from cryptography.fernet import Fernet
    from django.conf import settings

    key = hashlib.sha256(passphrase.encode()).digest()[:32]
    f = Fernet(settings.ENCRYPTION_KEY)
    decrypted_key = f.decrypt(encrypted_key.encode())
    return decrypted_key.decode()


def create_ethereum_account(fallback_mode=False):
    """
    Create a new Ethereum account (address and private key)

    Args:
        fallback_mode: If True, returns a placeholder account when node connection fails
    """
    try:
        w3 = get_web3_connection()

        # Create a new account with a random private key
        private_key = secrets.token_hex(32)
        account = w3.eth.account.from_key('0x' + private_key)

        return {
            'address': account.address,
            'private_key': '0x' + private_key
        }
    except ConnectionError as e:
        if fallback_mode:
            # Return a placeholder in fallback mode for later processing
            temp_id = str(uuid.uuid4())
            return {
                'address': f"PENDING_{temp_id[:8]}",
                'private_key': None,
                'error': str(e)
            }
        else:
            raise e

if not w3.is_connected():
    raise Exception("Failed to connect to Ganache")

#Funtion to add record to blockchain
def add_record_to_blockchain(eth_private_key, ipfs_hash, record_type, metadata):
    """Add a medical record to the blockchain using Ganache"""
    try:
        # Get the contract instance and web3 connection
        contract, w3 = get_contract()

        # First, check if we should use a Ganache account or fund the patient account
        patient_account = w3.eth.account.from_key(eth_private_key)
        balance = w3.eth.get_balance(patient_account.address)

        # If the patient account has no funds, we'll use a Ganache account directly
        if balance == 0:
            print(f"Patient account {patient_account.address} has no funds.")
            print("Using a pre-funded Ganache account instead.")

            # Get the first Ganache account (which should have 100 ETH)
            ganache_accounts = w3.eth.accounts
            if not ganache_accounts:
                raise Exception("No Ganache accounts available. Is Ganache running?")

            sender_address = ganache_accounts[0]
            sender_balance = w3.eth.get_balance(sender_address)
            print(f"Using Ganache account {sender_address} with {w3.from_wei(sender_balance, 'ether')} ETH")

            # Prepare transaction using the Ganache account
            transaction = contract.functions.addRecord(
                ipfs_hash,
                record_type,
                json.dumps(metadata)
            ).build_transaction({
                'from': sender_address,
                'gas': 2000000,
                'gasPrice': w3.to_wei('10', 'gwei'),
                'nonce': w3.eth.get_transaction_count(sender_address),
                'chainId': 1337
            })

            # Send the transaction directly (no need to sign, as we're using a Ganache account)
            tx_hash = w3.eth.send_transaction(transaction)
        else:
            # Use the patient's account since it has funds
            print(f"Patient account has {w3.from_wei(balance, 'ether')} ETH")

            # Prepare transaction
            transaction = contract.functions.addRecord(
                ipfs_hash,
                record_type,
                json.dumps(metadata)
            ).build_transaction({
                'from': patient_account.address,
                'gas': 2000000,
                'gasPrice': w3.to_wei('10', 'gwei'),
                'nonce': w3.eth.get_transaction_count(patient_account.address),
                'chainId': 1337
            })

            # Sign and send the transaction
            signed_tx = w3.eth.account.sign_transaction(transaction, eth_private_key)
            tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)

        # Wait for transaction receipt
        tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash)

        if tx_receipt.status == 1:
            return {
                'tx_hash': w3.to_hex(tx_hash),
                'block_number': tx_receipt['blockNumber'],
                'status': tx_receipt['status']
            }
        else:
            raise Exception("Transaction failed: Status 0")

    except Exception as e:
        raise Exception(f"Failed to add record to blockchain: {str(e)}")


def request_access_to_records(requester_private_key, patient_address, purpose):
    """Request access to a patient's medical records"""
    try:
        contract, w3 = get_contract()

        # Get user account from private key
        account = w3.eth.account.from_key(requester_private_key)
        balance = w3.eth.get_balance(account.address)

        # If the requester account has no funds, use a Ganache account instead
        if balance == 0:
            print(f"Requester account {account.address} has no funds.")
            print("Using a pre-funded Ganache account instead.")

            # Get the first Ganache account (which should have 100 ETH)
            ganache_accounts = w3.eth.accounts
            if not ganache_accounts:
                raise Exception("No Ganache accounts available. Is Ganache running?")

            sender_address = ganache_accounts[0]
            sender_balance = w3.eth.get_balance(sender_address)
            print(f"Using Ganache account {sender_address} with {w3.from_wei(sender_balance, 'ether')} ETH")

            # Prepare transaction using the Ganache account
            transaction = contract.functions.requestAccess(
                patient_address,
                purpose
            ).build_transaction({
                'from': sender_address,
                'gas': 500000,
                'gasPrice': w3.to_wei('1', 'gwei'),
                'nonce': w3.eth.get_transaction_count(sender_address),
                'chainId': 1337
            })

            # Send the transaction directly (no need to sign, as we're using a Ganache account)
            tx_hash = w3.eth.send_transaction(transaction)
        else:
            # Use the requester's account since it has funds
            print(f"Requester account has {w3.from_wei(balance, 'ether')} ETH")

            # Prepare transaction
            transaction = contract.functions.requestAccess(
                patient_address,
                purpose
            ).build_transaction({
                'from': account.address,
                'nonce': w3.eth.get_transaction_count(account.address),
                'gas': 500000,
                'gasPrice': w3.to_wei('1', 'gwei'),
                'chainId': 1337
            })

            # Sign and send transaction
            signed_tx = w3.eth.account.sign_transaction(transaction, requester_private_key)
            tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)

        # Wait for transaction receipt
        tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash)

        if tx_receipt.status == 1:
            return {
                'tx_hash': w3.to_hex(tx_hash),
                'block_number': tx_receipt['blockNumber'],
                'status': tx_receipt['status'],

            }
        else:
            raise Exception("Transaction failed: Status 0")

    except Exception as e:
        raise Exception(f"Failed to request access: {str(e)}")

#funtion to grant access
def grant_access_to_records(patient_private_key, requester_address, valid_until_timestamp):
    """Grant access to medical records for a specified period"""
    try:
        # Get the contract instance and web3 connection
        contract, w3 = get_contract()

        # Ensure the timestamp is an integer
        valid_until_timestamp = int(valid_until_timestamp)

        # Get the patient account from private key
        patient_account = w3.eth.account.from_key(patient_private_key)
        balance = w3.eth.get_balance(patient_account.address)

        # If the patient account has no funds, we'll use a Ganache account directly
        if balance == 0:
            print(f"Patient account {patient_account.address} has no funds.")
            print("Using a pre-funded Ganache account instead.")

            # Get the first Ganache account (which should have 100 ETH)
            ganache_accounts = w3.eth.accounts
            if not ganache_accounts:
                raise Exception("No Ganache accounts available. Is Ganache running?")

            sender_address = ganache_accounts[0]
            sender_balance = w3.eth.get_balance(sender_address)
            print(f"Using Ganache account {sender_address} with {w3.from_wei(sender_balance, 'ether')} ETH")

            # Prepare transaction using the Ganache account
            transaction = contract.functions.grantAccess(
                requester_address,
                valid_until_timestamp
            ).build_transaction({
                'from': sender_address,
                'gas': 2000000,
                'gasPrice': w3.to_wei('10', 'gwei'),
                'nonce': w3.eth.get_transaction_count(sender_address),
                'chainId': 1337
            })

            # Send the transaction directly (no need to sign, as we're using a Ganache account)
            tx_hash = w3.eth.send_transaction(transaction)
        else:
            # Use the patient's account since it has funds
            print(f"Patient account has {w3.from_wei(balance, 'ether')} ETH")

            # Prepare transaction
            transaction = contract.functions.grantAccess(
                requester_address,
                valid_until_timestamp
            ).build_transaction({
                'from': patient_account.address,
                'gas': 2000000,
                'gasPrice': w3.to_wei('10', 'gwei'),
                'nonce': w3.eth.get_transaction_count(patient_account.address),
                'chainId': 1337
            })

            # Sign and send the transaction
            signed_tx = w3.eth.account.sign_transaction(transaction, patient_private_key)
            tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)

        # Wait for transaction receipt
        tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash)

        if tx_receipt.status == 1:
            return {
                'tx_hash': w3.to_hex(tx_hash),
                'block_number': tx_receipt['blockNumber'],
                'status': tx_receipt['status']
            }
        else:
            raise Exception("Transaction failed: Status 0")

    except Exception as e:
        raise Exception(f"Failed to grant access: {str(e)}")


def revoke_access_to_records(patient_private_key, requester_address):
    """Revoke previously granted access to medical records"""
    try:
        # Get the contract instance and web3 connection
        contract, w3 = get_contract()

        # Get the patient account from private key
        patient_account = w3.eth.account.from_key(patient_private_key)
        patient_address = patient_account.address
        balance = w3.eth.get_balance(patient_address)

        print(f"Patient address: {patient_address}")
        print(f"Revoking access for requester: {requester_address}")

        # Verify contract has the required function
        if not hasattr(contract.functions, 'revokeAccess'):
            print("ERROR: revokeAccess function not found in contract!")
            # Check similar function names
            possible_functions = [f for f in dir(contract.functions) if 'revoke' in f.lower() or 'access' in f.lower()]
            if possible_functions:
                print(f"Similar functions found: {possible_functions}")
            return {
                'status': "error",
                'message': "Contract does not have a revokeAccess function"
            }

        # Verify contract bytecode is present
        bytecode = w3.eth.get_code(contract.address)
        if len(bytecode) <= 2:  # '0x' or empty
            return {
                'status': "error",
                'message': f"No contract bytecode found at address {contract.address}"
            }

        # Check if there's actually access to revoke
        try:
            has_access, expiration = contract.functions.checkAccess(patient_address, requester_address).call()
            expiration_date = datetime.datetime.fromtimestamp(expiration).strftime(
                '%Y-%m-%d %H:%M:%S') if expiration > 0 else "Not set"
            print(f"Current access status - HasAccess: {has_access}, Expiration: {expiration_date}")

            # Don't proceed if there's no access to revoke
            if not has_access:
                print("No active access to revoke")
                return {'status': "success", 'message': "No active access to revoke"}
        except Exception as e:
            print(f"Warning: Could not check current access status: {str(e)}")
            # Continue anyway as this is just informational

        # Try dry run first to catch potential issues
        try:
            # Use call() instead of transact() to simulate the call
            contract.functions.revokeAccess(requester_address).call({'from': patient_address})
            print("Dry run succeeded")
        except Exception as e:
            error_msg = str(e)
            print(f"ERROR: Dry run failed with error: {error_msg}")
            # Don't continue if dry run fails - this indicates a fundamental issue
            return {
                'status': "error",
                'message': f"Transaction would fail: {error_msg}"
            }

        # Determine which account to use based on gas requirements
        sender_address = patient_address
        if balance == 0:
            print(f"Patient account {patient_address} has no funds.")

            # Get the first Ganache account (which should have funds)
            ganache_accounts = w3.eth.accounts
            if not ganache_accounts:
                return {
                    'status': "error",
                    'message': "No Ganache accounts available. Is Ganache running?"
                }

            sender_address = ganache_accounts[0]
            sender_balance = w3.eth.get_balance(sender_address)
            if sender_balance == 0:
                return {
                    'status': "error",
                    'message': f"Ganache account {sender_address} also has no funds"
                }
            print(f"Using Ganache account {sender_address} with {w3.from_wei(sender_balance, 'ether')} ETH")
        else:
            print(f"Patient account has {w3.from_wei(balance, 'ether')} ETH")

        # Get current gas price with fallback
        try:
            gas_price = w3.eth.gas_price
            print(f"Current gas price: {w3.from_wei(gas_price, 'gwei')} gwei")
        except Exception as e:
            print(f"Error getting gas price: {str(e)}, using default")
            gas_price = w3.to_wei('50', 'gwei')

        # Prepare transaction
        nonce = w3.eth.get_transaction_count(sender_address)
        print(f"Using account {sender_address} with nonce {nonce}")

        # Try to get chainId dynamically, fallback to 1337 for Ganache
        try:
            chain_id = w3.eth.chain_id
            print(f"Using chain ID: {chain_id}")
        except Exception as e:
            print(f"Error getting chain ID: {str(e)}, using default 1337")
            chain_id = 1337

        # Estimate gas for this specific transaction
        try:
            estimated_gas = contract.functions.revokeAccess(requester_address).estimate_gas({'from': sender_address})
            gas_limit = int(estimated_gas * 1.2)  # Add 20% buffer
            print(f"Estimated gas: {estimated_gas}, using limit: {gas_limit}")
        except Exception as e:
            print(f"Error estimating gas: {str(e)}, using default")
            gas_limit = 500000  # Higher gas limit for safety

        tx_params = {
            'from': sender_address,
            'gas': gas_limit,
            'gasPrice': gas_price,
            'nonce': nonce,
            'chainId': chain_id
        }

        # Build transaction
        transaction = contract.functions.revokeAccess(requester_address).build_transaction(tx_params)

        # Send transaction - different methods based on using patient key or Ganache account
        tx_hash = None  # Initialize variable to avoid reference errors
        try:
            if sender_address == patient_address:
                # Sign and send transaction with patient's key
                print("Signing transaction with patient's private key...")
                signed_tx = w3.eth.account.sign_transaction(transaction, patient_private_key)
                print("Sending signed transaction...")
                tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)
            else:
                # Use Ganache account directly
                print("Sending transaction from Ganache account...")
                tx_hash = w3.eth.send_transaction(transaction)

            # Make sure tx_hash is properly converted to hex string
            tx_hash_hex = w3.to_hex(tx_hash)
            print(f"Transaction sent with hash: {tx_hash_hex}")
        except Exception as e:
            error_msg = str(e)
            print(f"Error sending transaction: {error_msg}")
            return {
                'status': "error",
                'message': f"Failed to send transaction: {error_msg}"
            }

        # Wait for transaction receipt with timeout
        try:
            print("Waiting for transaction receipt...")
            tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60)
            print(f"Transaction mined in block: {tx_receipt['blockNumber']}")

            if tx_receipt.status == 1:
                print("Transaction successful!")

                # Verify the revocation
                try:
                    new_access_status, new_expiration = contract.functions.checkAccess(
                        patient_address, requester_address).call()
                    print(f"New access status - HasAccess: {new_access_status}, Expiration: {new_expiration}")

                    if new_access_status:
                        print("WARNING: Access still shows as true after revocation!")
                except Exception as e:
                    print(f"Error verifying revocation: {str(e)}")

                return {
                    'status': "success",
                    'tx_hash': w3.to_hex(tx_hash),
                    'block_number': tx_receipt['blockNumber'],
                    'gas_used': tx_receipt['gasUsed'],
                }
            else:
                # Improve error reporting for failed transactions
                try:
                    # Try to get more detailed error from blockchain
                    debug_info = None
                    if hasattr(w3, 'provider') and hasattr(w3.provider, 'make_request'):
                        try:
                            debug_info = w3.provider.make_request("debug_traceTransaction", [w3.to_hex(tx_hash)])
                            print(f"Debug trace: {debug_info}")
                        except Exception as debug_err:
                            print(f"Could not get debug trace: {str(debug_err)}")

                    return {
                        'status': "error",
                        'message': f"Transaction failed with status: {tx_receipt.status}. Debug info: {debug_info}"
                    }
                except Exception as inner_e:
                    return {
                        'status': "error",
                        'message': f"Transaction failed with status: {tx_receipt.status}"
                    }
        except TimeoutError:
            return {
                'status': "error",
                'message': "Transaction pending for too long. Check blockchain explorer for status."
            }

    except Exception as e:
        error_msg = str(e)
        print(f"Error revoking access: {error_msg}")
        return {
            'status': "error",
            'message': error_msg
        }


# Function to verify insurance claim
def verify_insurance_claim(insurer_private_key, patient_address, claim_hash):
    """Verify an insurance claim on the blockchain"""
    contract, w3 = get_contract()

    # Get user account from private key
    account = w3.eth.account.from_key(insurer_private_key)

    # Prepare transaction
    transaction = contract.functions.verifyInsuranceClaim(
        patient_address,
        claim_hash
    ).build_transaction({
        'from': account.address,
        'nonce': w3.eth.get_transaction_count(account.address),
        'gas': 2000000,
        'gasPrice': w3.to_wei('50', 'gwei')
    })

    # Sign and send transaction
    signed_tx = w3.eth.account.sign_transaction(transaction, insurer_private_key)
    tx_hash = w3.eth.send_raw_transaction(signed_tx.rawTransaction)

    # Wait for transaction receipt
    tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash)

    return {
        'tx_hash': w3.to_hex(tx_hash),
        'block_number': tx_receipt['blockNumber'],
        'status': tx_receipt['status']
    }

def process_claim(claim_id, patient_address, insurer_private_key, claim_details, ipfs_hash=None):

    try:
        # Get the contract instance and web3 connection
        contract, w3 = get_contract()

        # Get insurer account from private key
        insurer_account = w3.eth.account.from_key(insurer_private_key)
        insurer_address = insurer_account.address

        # Check if insurer has access to patient's records
        access_status = check_record_access(patient_address, insurer_address)

        if not access_status['has_access']:
            return {
                'status': 'failed',
                'message': 'Insurer does not have access to patient records',
                'claim_id': claim_id
            }

        # Create a hash of the claim details for verification
        claim_hash = hashlib.sha256(
            json.dumps(claim_details, sort_keys=True).encode()
        ).hexdigest()

        # Current timestamp for the claim
        timestamp = int(datetime.datetime.now().timestamp())

        # Create metadata for the blockchain record
        metadata = {
            'claim_id': claim_id,
            'patient_address': patient_address,
            'insurer_address': insurer_address,
            'claim_hash': claim_hash,
            'timestamp': timestamp,
            'status': 'pending',
            'ipfs_hash': ipfs_hash or '',
            'claim_type': claim_details.get('claim_type', 'standard'),
            'amount': claim_details.get('amount', 0),
            'procedure_code': claim_details.get('procedure_code', ''),
            'diagnosis_code': claim_details.get('diagnosis_code', '')
        }

        # Record the claim verification on the blockchain
        tx_result = verify_insurance_claim(
            insurer_private_key,
            patient_address,
            claim_hash
        )

        # If we have an IPFS hash, add a record to blockchain
        if ipfs_hash:
            record_result = add_record_to_blockchain(
                insurer_private_key,
                ipfs_hash,
                'insurance_claim',
                metadata
            )

            tx_result['record_tx_hash'] = record_result.get('tx_hash')
            tx_result['record_block_number'] = record_result.get('block_number')

        # Verify the transaction completed successfully
        verification = verify_blockchain_transaction(tx_result['tx_hash'])

        if verification['verified']:
            # Get detailed transaction information
            tx_details = get_transaction_details(tx_result['tx_hash'])

            return {
                'status': 'success',
                'message': 'Claim processed successfully',
                'claim_id': claim_id,
                'claim_hash': claim_hash,
                'tx_hash': tx_result['tx_hash'],
                'block_number': tx_result['block_number'],
                'timestamp': timestamp,
                'verification': verification,
                'transaction_details': tx_details
            }
        else:
            return {
                'status': 'failed',
                'message': verification['message'],
                'claim_id': claim_id,
                'tx_hash': tx_result.get('tx_hash')
            }

    except Exception as e:
        logger.error(f"Error processing claim {claim_id}: {str(e)}")
        return {
            'status': 'error',
            'message': f"Failed to process claim: {str(e)}",
            'claim_id': claim_id
        }

# Function to check access rights
def check_record_access(patient_address, requester_address):
    """Check if a requester has access to a patient's records"""
    contract, w3 = get_contract()

    # Call the contract function (read-only)
    has_access, expiration_time = contract.functions.checkAccess(
        patient_address,
        requester_address
    ).call()

    return {
        'has_access': has_access,
        'expiration_time': expiration_time
    }

def verify_blockchain_transaction(tx_hash):
    """
    Verify a blockchain transaction by its hash.

    Args:
        tx_hash (str): The transaction hash to verify.

    Returns:
        dict: A dictionary containing the verification result, message, and additional details.
    """
    # Validate transaction hash format
    if not tx_hash or not isinstance(tx_hash, str) or not tx_hash.startswith('0x') or len(tx_hash) != 66:
        return {
            'verified': False,
            'message': "Invalid transaction hash format. Must be a 66-character hexadecimal string starting with '0x'.",
            'timestamp': timezone.now()
        }

    try:
        # Fetch transaction receipt and details
        tx_receipt = w3.eth.get_transaction_receipt(tx_hash)
        tx = w3.eth.get_transaction(tx_hash)

        # Check if transaction exists
        if not tx_receipt:
            return {
                'verified': False,
                'message': "Transaction not found on blockchain.",
                'timestamp': timezone.now()
            }

        # Check transaction status (1 = success, 0 = failure)
        if tx_receipt.status != 1:
            return {
                'verified': False,
                'message': "Transaction failed on blockchain.",
                'timestamp': timezone.now(),
                'status': tx_receipt.status
            }

        # Verify transaction was sent to the expected contract address
        if tx.to.lower() != settings.CONTRACT_ADDRESS.lower():
            return {
                'verified': False,
                'message': f"Transaction was not sent to the expected contract. Expected: {settings.CONTRACT_ADDRESS}, Found: {tx.to}",
                'timestamp': timezone.now(),
                'contract': tx.to
            }

        # Additional verification (optional)
        # Example: Decode transaction input data or check event logs
        # if tx.input:
        #     decoded_input = decode_transaction_input(tx.input)
        #     if not validate_decoded_input(decoded_input):
        #         return {
        #             'verified': False,
        #             'message': "Transaction input data is invalid.",
        #             'timestamp': timezone.now()
        #         }

        # Return success response
        return {
            'verified': True,
            'message': "Transaction verified successfully.",
            'timestamp': timezone.now(),
            'block_number': tx_receipt.blockNumber,
            'block_hash': tx_receipt.blockHash.hex(),
            'from_address': tx['from'],
            'to_address': tx.to,
            'gas_used': tx_receipt.gasUsed,
            'gas_price': w3.from_wei(tx.gasPrice, 'gwei'),
            'transaction_fee': w3.from_wei(tx_receipt.gasUsed * tx.gasPrice, 'ether')
        }

    except TransactionNotFound:
        logger.error(f"Transaction not found: {tx_hash}")
        return {
            'verified': False,
            'message': "Transaction not found on blockchain.",
            'timestamp': timezone.now()
        }
    except Exception as e:
        logger.error(f"Error during blockchain verification: {str(e)}")
        return {
            'verified': False,
            'message': f"Verification error: {str(e)}",
            'timestamp': timezone.now()
        }

def get_transaction_details(tx_hash):
    """
    Get detailed information about a blockchain transaction.

    Args:
        tx_hash (str): The transaction hash

    Returns:
        dict: Transaction details
    """
    try:
        # Get transaction and receipt from blockchain
        tx = w3.eth.get_transaction(tx_hash)
        tx_receipt = w3.eth.get_transaction_receipt(tx_hash)
        block = w3.eth.get_block(tx.blockNumber)

        # Calculate gas used and fee
        gas_used = tx_receipt.gasUsed
        gas_price = tx.gasPrice
        gas_fee = w3.from_wei(gas_used * gas_price, 'ether')

        # Format timestamp - fixed to use the datetime module that's imported
        timestamp = datetime.datetime.fromtimestamp(block.timestamp)

        # Try to decode input data if it's a contract interaction
        input_data = "Contract interaction data (raw)"
        try:
            # If you have your contract ABI, you can decode the input data
            # contract_instance = web3.eth.contract(address=settings.CONTRACT_ADDRESS, abi=CONTRACT_ABI)
            # decoded_input = contract_instance.decode_function_input(tx.input)
            pass
        except:
            pass

        return {
            'hash': tx_hash,
            'block_number': tx.blockNumber,
            'block_hash': block.hash.hex(),
            'timestamp': timestamp,
            'from_address': tx['from'],
            'to_address': tx.to,
            'value': w3.from_wei(tx.value, 'ether'),
            'gas_limit': tx.gas,
            'gas_used': gas_used,
            'gas_price': w3.from_wei(gas_price, 'gwei'),
            'gas_fee': gas_fee,
            'nonce': tx.nonce,
            'status': tx_receipt.status,
            'input_data': input_data,
            'logs': tx_receipt.logs
        }
    except TransactionNotFound:
        logger.error(f"Transaction not found: {tx_hash}")
        return {
            'error': f"Transaction not found: {tx_hash}"
        }
    except Exception as e:
        logger.error(f"Error getting transaction details: {str(e)}")
        return {
            'error': str(e)
        }