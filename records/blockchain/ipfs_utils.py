import base64
import os
import hashlib
import requests
from cryptography.fernet import Fernet
from django.conf import settings
from io import BytesIO
import logging
from django.utils import timezone

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('ipfs_client')


def add_to_ipfs(file_data):
    """Add data to IPFS using HTTP API directly."""
    ipfs_host = os.environ.get('IPFS_HOST', '127.0.0.1')
    ipfs_port = os.environ.get('IPFS_PORT', '5001')
    ipfs_url = f"http://{ipfs_host}:{ipfs_port}/api/v0/add"

    # Prepare the file for multipart upload
    files = {'file': BytesIO(file_data)}

    # Send the request
    try:
        logger.info(f"Attempting to upload to IPFS at: {ipfs_url}")
        response = requests.post(ipfs_url, files=files, timeout=60)
        logger.info(f"IPFS upload response status: {response.status_code}")

        if response.status_code == 200:
            result = response.json()
            logger.info(f"Upload successful. IPFS hash: {result.get('Hash', 'unknown')}")
            return result
        else:
            error_msg = f"Failed to add to IPFS: Status {response.status_code}, Response: {response.text[:100]}"
            logger.error(error_msg)
            raise Exception(error_msg)
    except requests.exceptions.RequestException as e:
        error_msg = f"IPFS connection error during upload: {str(e)}"
        logger.error(error_msg)
        raise Exception(error_msg)


def get_from_ipfs(ipfs_hash):
    """Get data from IPFS using HTTP API directly."""
    ipfs_host = os.environ.get('IPFS_HOST', '127.0.0.1')
    ipfs_port = os.environ.get('IPFS_PORT', '5001')
    ipfs_url = f"http://{ipfs_host}:{ipfs_port}/api/v0/cat?arg={ipfs_hash}"

    try:
        logger.info(f"Attempting to retrieve from IPFS at: {ipfs_url}")
        headers = {"Accept": "application/json"}
        response = requests.post(ipfs_url, headers=headers, timeout=60)
        logger.info(f"IPFS retrieval response status: {response.status_code}")

        if response.status_code == 200:
            content_length = len(response.content)
            logger.info(f"Retrieved {content_length} bytes from IPFS")
            if content_length == 0:
                raise Exception("Empty response from IPFS")
            return response.content
        else:
            error_msg = f"Failed to retrieve from IPFS: Status {response.status_code}, Response: {response.text[:100]}"
            logger.error(error_msg)
            raise Exception(error_msg)
    except requests.exceptions.RequestException as e:
        error_msg = f"IPFS connection error during retrieval: {str(e)}"
        logger.error(error_msg)
        raise Exception(error_msg)


def generate_encryption_key(patient_id):
    """Generate encryption key based on patient ID and server secret."""
    seed = f"{patient_id}{settings.SECRET_KEY}"
    key_material = hashlib.sha256(seed.encode()).digest()
    return base64.urlsafe_b64encode(key_material)


def encrypt_file(file_data, encryption_key):
    """Encrypt file data before storing in IPFS."""
    try:
        f = Fernet(encryption_key)
        if not isinstance(file_data, bytes):
            file_data = file_data.encode()
        encrypted_data = f.encrypt(file_data)
        logger.info(f"Successfully encrypted {len(file_data)} bytes of data")
        return encrypted_data
    except Exception as e:
        logger.error(f"Encryption error: {str(e)}")
        raise Exception(f"Failed to encrypt data: {str(e)}")


def decrypt_file(encrypted_data, encryption_key):
    """Decrypt file data retrieved from IPFS."""
    try:
        f = Fernet(encryption_key)
        decrypted_data = f.decrypt(encrypted_data)
        logger.info(f"Successfully decrypted {len(encrypted_data)} bytes of data")
        return decrypted_data
    except Exception as e:
        logger.error(f"Decryption error: {str(e)}")
        raise Exception(f"Failed to decrypt data: {str(e)}")


def retrieve_from_ipfs(ipfs_hash, patient_id, stored_encryption_key=None):
    """Retrieve and decrypt file from IPFS with multiple key attempts."""
    logger.info(f"Retrieving file with hash: {ipfs_hash}, patient_id: {patient_id}")

    try:
        # Get data from IPFS first
        encrypted_data = get_from_ipfs(ipfs_hash)
        decryption_errors = []

        # Try with the stored key if provided
        if stored_encryption_key:
            logger.info("Attempting decryption with stored key")
            try:
                if isinstance(stored_encryption_key, str):
                    try:
                        key1 = stored_encryption_key.encode()
                        return decrypt_file(encrypted_data, key1)
                    except Exception as e1:
                        decryption_errors.append(f"Stored key direct encoding: {str(e1)}")

                        try:
                            key2 = base64.urlsafe_b64decode(stored_encryption_key)
                            return decrypt_file(encrypted_data, key2)
                        except Exception as e2:
                            decryption_errors.append(f"Stored key base64 decode: {str(e2)}")
                else:
                    return decrypt_file(encrypted_data, stored_encryption_key)
            except Exception as e:
                decryption_errors.append(f"Stored key (raw): {str(e)}")

        # Try regenerating key with various methods
        logger.info("Attempting decryption with generated key")
        try:
            key = generate_encryption_key(patient_id)
            return decrypt_file(encrypted_data, key)
        except Exception as e:
            decryption_errors.append(f"Generated key: {str(e)}")

            try:
                seed = f"{patient_id}_{settings.SECRET_KEY}"
                key_material = hashlib.sha256(seed.encode()).digest()
                alt_key = base64.urlsafe_b64encode(key_material)
                return decrypt_file(encrypted_data, alt_key)
            except Exception as e2:
                decryption_errors.append(f"Alternative key: {str(e2)}")

        # If all decryption attempts failed
        error_msg = "All decryption attempts failed. Errors: " + "; ".join(decryption_errors)
        logger.error(error_msg)
        raise Exception(error_msg)

    except Exception as e:
        if "All decryption attempts failed" in str(e):
            raise
        else:
            logger.error(f"IPFS retrieval error: {str(e)}")
            raise Exception(f"Error retrieving record: {str(e)}")


def upload_to_ipfs(file_data, patient_id):
    """Encrypt and upload file to IPFS."""
    try:
        # Generate encryption key
        encryption_key = generate_encryption_key(patient_id)
        key_str = encryption_key.decode()
        logger.info(f"Generated encryption key for patient {patient_id}")

        # Encrypt file
        encrypted_data = encrypt_file(file_data, encryption_key)

        # Upload to IPFS using direct HTTP API
        ipfs_result = add_to_ipfs(encrypted_data)

        # Calculate original file hash for verification
        if not isinstance(file_data, bytes):
            file_data = file_data.encode()
        file_hash = hashlib.sha256(file_data).hexdigest()

        # Return result
        result = {
            'ipfs_hash': ipfs_result['Hash'],
            'file_hash': file_hash,
            'encryption_key': key_str
        }
        logger.info(f"Successfully uploaded file to IPFS: {result['ipfs_hash']}")
        return result
    except Exception as e:
        logger.error(f"Error in upload_to_ipfs: {str(e)}")
        raise


def verify_ipfs_hash(ipfs_hash, expected_file_hash):
    """
    Verify the integrity of an IPFS file by comparing its hash to the expected hash.

    Args:
        ipfs_hash (str): The IPFS hash of the file.
        expected_file_hash (str): The expected hash of the file.

    Returns:
        dict: A dictionary containing the verification result.
    """
    try:
        # Fetch the file from IPFS
        file_data = get_from_ipfs(ipfs_hash)

        # Calculate the hash of the fetched file
        file_hash = hashlib.sha256(file_data).hexdigest()
        logger.info(f"Calculated file hash: {file_hash}")
        logger.info(f"Expected file hash: {expected_file_hash}")

        # Compare the hashes
        if file_hash == expected_file_hash:
            result = {
                'verified': True,
                'message': "IPFS file hash matches the expected hash.",
                'ipfs_hash': ipfs_hash,
                'file_hash': file_hash
            }
            logger.info("IPFS verification succeeded.")
            return result
        else:
            result = {
                'verified': False,
                'message': "IPFS file hash does not match the expected hash.",
                'ipfs_hash': ipfs_hash,
                'file_hash': file_hash,
                'expected_file_hash': expected_file_hash
            }
            logger.warning("IPFS verification failed.")
            return result

    except Exception as e:
        error_msg = f"Error during IPFS verification: {str(e)}"
        logger.error(error_msg)
        return {
            'verified': False,
            'message': error_msg,
            'ipfs_hash': ipfs_hash,
            'expected_file_hash': expected_file_hash
        }