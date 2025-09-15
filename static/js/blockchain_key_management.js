// Generate new Ethereum account
function generateAccount() {
    const account = web3.eth.accounts.create();
    return {
        address: account.address,
        privateKey: account.privateKey
    };
}

// Save private key to secure storage
function savePrivateKey(privateKey) {
    // Encrypt private key before storing
    const password = prompt("Create a password to encrypt your private key:");
    const encryptedKey = web3.eth.accounts.encrypt(privateKey, password);

    // Store encrypted key in local storage
    localStorage.setItem('encryptedPrivateKey', JSON.stringify(encryptedKey));

    return true;
}

// Retrieve and decrypt private key when needed
function getPrivateKey() {
    const encryptedKey = JSON.parse(localStorage.getItem('encryptedPrivateKey'));
    if (!encryptedKey) {
        return null;
    }

    const password = prompt("Enter your password to decrypt your private key:");
    try {
        const decryptedAccount = web3.eth.accounts.decrypt(encryptedKey, password);
        return decryptedAccount.privateKey;
    } catch (error) {
        alert("Incorrect password or corrupted key.");
        return null;
    }
}

// Sign transaction with private key
async function signTransaction(txData) {
    const privateKey = getPrivateKey();
    if (!privateKey) {
        return null;
    }

    const signedTx = await web3.eth.accounts.signTransaction(txData, privateKey);
    return signedTx;
}