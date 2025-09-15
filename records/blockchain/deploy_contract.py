import os
import json
import sys
import logging
from web3 import Web3
from dotenv import load_dotenv
from pathlib import Path
from typing import Optional

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()

# Fix import paths
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent.parent  # This should point to the 'medchain' directory
sys.path.append(str(project_root))

# Now try to import - if web3_utils.py is in the same directory, import directly
if (current_dir / 'web3_utils.py').exists():
    logger.info("Found web3_utils.py in the current directory, importing directly")
    sys.path.append(str(current_dir))
    from web3_utils import get_web3_connection
else:
    logger.info(f"Looking for web3_utils.py in project structure")
    try:
        from records.blockchain.web3_utils import get_web3_connection
    except ImportError:
        logger.error("Could not import get_web3_connection from records.blockchain.web3_utils")
        logger.info("Attempting alternative import paths...")

        # Create a fallback implementation if the import fails
        def get_web3_connection():
            """Fallback implementation if the real one can't be imported."""
            logger.info("Using fallback web3 connection method")

            # Check for environment variables
            infura_url = os.environ.get('INFURA_URL')
            alchemy_url = os.environ.get('ALCHEMY_URL')
            local_url = os.environ.get('LOCAL_NODE_URL', 'http://127.0.0.1:7545')

            # Try different connection options
            if infura_url:
                logger.info(f"Connecting to Infura")
                return Web3(Web3.HTTPProvider(infura_url))
            elif alchemy_url:
                logger.info(f"Connecting to Alchemy")
                return Web3(Web3.HTTPProvider(alchemy_url))
            else:
                logger.info(f"Connecting to local node at {local_url}")
                return Web3(Web3.HTTPProvider(local_url))


def deploy_health_records_contract() -> Optional[str]:
    """Deploy the HealthRecords smart contract and return its address."""

    # Get web3 connection
    try:
        w3 = get_web3_connection()
        logger.info(f"Connected to Ethereum node: {w3.provider.endpoint_uri}")
    except Exception as e:
        logger.error(f"Error connecting to Ethereum node: {e}")
        return None

    # Load contract source code
    contract_path = current_dir / 'HealthRecords.sol'
    if not contract_path.exists():
        logger.error(f"Contract file not found at {contract_path}")
        logger.info(f"Searching for contract in alternative locations...")

        # Try alternative locations
        alt_paths = [
            current_dir / 'contracts' / 'HealthRecords.sol',
            project_root / 'records' / 'blockchain' / 'HealthRecords.sol',
            project_root / 'contracts' / 'HealthRecords.sol',
            Path.cwd() / 'HealthRecords.sol'
        ]

        for path in alt_paths:
            if path.exists():
                contract_path = path
                logger.info(f"Found contract at: {contract_path}")
                break
        else:
            logger.error("Contract file not found in any expected location")
            return None

    with open(contract_path, 'r') as f:
        contract_source = f.read()

    # Compile contract
    try:
        logger.info("Compiling contract...")
        try:
            from solcx import compile_standard, install_solc
        except ImportError:
            logger.error("solcx package not found. Installing...")
            import pip
            pip.main(['install', 'py-solc-x'])
            from solcx import compile_standard, install_solc

        # Install solc if needed
        install_solc(version='0.8.0')

        compiled_sol = compile_standard({
            "language": "Solidity",
            "sources": {
                "HealthRecords.sol": {
                    "content": contract_source
                }
            },
            "settings": {
                "outputSelection": {
                    "*": {
                        "*": ["abi", "metadata", "evm.bytecode", "evm.sourceMap"]
                    }
                }
            }
        }, solc_version="0.8.0")

        # Get contract data
        contract_data = compiled_sol['contracts']['HealthRecords.sol']['HealthRecords']
        abi = contract_data['abi']
        bytecode = contract_data['evm']['bytecode']['object']

        # Ensure directory exists before saving ABI
        abi_dir = current_dir
        abi_dir.mkdir(parents=True, exist_ok=True)

        abi_file = abi_dir / 'HealthRecords.json'
        with open(abi_file, 'w') as f:
            json.dump({
                'abi': abi,
                'bytecode': bytecode
            }, f, indent=2)

        logger.info(f"Contract ABI saved to {abi_file}")

    except Exception as e:
        logger.error(f"Error compiling contract: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return None

    # Get deployment account with better error handling
    try:
        # Use the first account from Ganache
        accounts = w3.eth.accounts
        if not accounts:
            logger.error("No accounts found in Ganache. Ensure Ganache is running.")
            return None

        account_address = accounts[0]  # Use the first pre-funded account
        logger.info(f"Using Ganache account: {account_address}")

        # Check account balance
        balance = w3.eth.get_balance(account_address)
        balance_eth = w3.from_wei(balance, 'ether')
        logger.info(f"Account balance: {balance_eth} ETH")

        if balance == 0:
            logger.error("Error: Account has no ETH. Please fund the account in Ganache.")
            return None

    except Exception as e:
        logger.error(f"Error setting up account: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return None

    # Deploy contract with error handling for each step
    logger.info("Deploying contract...")
    try:
        HealthRecords = w3.eth.contract(abi=abi, bytecode=bytecode)
    except Exception as e:
        logger.error(f"Error creating contract object: {e}")
        return None

    # Estimate gas with proper error handling
    try:
        gas_estimate = HealthRecords.constructor().estimate_gas({'from': account_address}) + 100000  # Add buffer
        logger.info(f"Estimated gas: {gas_estimate}")
    except Exception as e:
        logger.warning(f"Error estimating gas, using default: {e}")
        gas_estimate = 3000000  # Default gas limit

    # Prepare transaction with proper error handling
    try:
        nonce = w3.eth.get_transaction_count(account_address)

        # Get current gas price
        gas_price = w3.eth.gas_price
        # Use slightly higher gas price for faster confirmation
        suggested_gas_price = int(gas_price * 1.1)

        logger.info(f"Current gas price: {w3.from_wei(gas_price, 'gwei')} gwei")
        logger.info(f"Using gas price: {w3.from_wei(suggested_gas_price, 'gwei')} gwei")

        transaction = HealthRecords.constructor().build_transaction({
            'from': account_address,
            'gas': gas_estimate,
            'gasPrice': suggested_gas_price,
            'nonce': nonce,
            'chainId':1337
        })
    except Exception as e:
        logger.error(f"Error preparing transaction: {e}")
        return None

    # Sign and send transaction
    try:
        # Send the transaction directly (no need to sign manually)
        tx_hash = w3.eth.send_transaction(transaction)

        logger.info(f"Transaction sent! Hash: {w3.to_hex(tx_hash)}")
        logger.info("Waiting for transaction receipt...")

        tx_receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=300)
        contract_address = tx_receipt.contractAddress

        logger.info(f"✅ Contract deployed successfully!")
        logger.info(f"Contract Address: {contract_address}")
        logger.info(f"Block Number: {tx_receipt.blockNumber}")
        logger.info(f"Gas Used: {tx_receipt.gasUsed}")

        # Update .env file with the contract address
        env_path = current_dir / '.env'
        if not env_path.exists():
            env_path = project_root / '.env'

        try:
            try:

                checksummed_address = w3.to_checksum_address(contract_address)

                if env_path.exists():
                    with open(env_path, 'r') as f:
                        env_content = f.read()

                    if 'CONTRACT_ADDRESS=' in env_content:
                        # Replace existing CONTRACT_ADDRESS with exact string
                        import re
                        env_content = re.sub(
                            r'CONTRACT_ADDRESS=.*\n',
                            f'CONTRACT_ADDRESS={checksummed_address}\n',
                            env_content
                        )
                    else:
                        # Add CONTRACT_ADDRESS to end of file
                        env_content += f'\nCONTRACT_ADDRESS={checksummed_address}\n'

                    with open(env_path, 'w') as f:
                        f.write(env_content)
                else:
                    # Create new .env file
                    with open(env_path, 'w') as f:
                        f.write(f'CONTRACT_ADDRESS={checksummed_address}\n')

                logger.info(f"✅ Updated .env file with CONTRACT_ADDRESS={checksummed_address}")

                # Also set it in current environment with the correct checksummed address
                os.environ['CONTRACT_ADDRESS'] = checksummed_address

            except Exception as e:
                logger.warning(f"Failed to update .env file: {e}")
                logger.info(f"Please manually add CONTRACT_ADDRESS={checksummed_address} to your .env file")
            else:
                # Create new .env file
                with open(env_path, 'w') as f:
                    f.write(f'CONTRACT_ADDRESS={contract_address}\n')

            logger.info(f"✅ Updated .env file with CONTRACT_ADDRESS={contract_address}")
        except Exception as e:
            logger.warning(f"Failed to update .env file: {e}")
            logger.info(f"Please manually add CONTRACT_ADDRESS={contract_address} to your .env file")

        # Also set it in current environment
        os.environ['CONTRACT_ADDRESS'] = contract_address

        return contract_address

    except Exception as e:
        logger.error(f"Error deploying contract: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return None


if __name__ == "__main__":
    contract_address = deploy_health_records_contract()
    if contract_address:
        logger.info("\nDeployment successful! You can now use this contract in your application.")
        logger.info(f"CONTRACT_ADDRESS={contract_address}")
    else:
        logger.error("\nDeployment failed. Please check the errors above.")