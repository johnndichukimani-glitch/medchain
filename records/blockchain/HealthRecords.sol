pragma solidity ^0.8.0;

contract HealthRecords {
    struct Record {
        string dataHash;
        address uploader;
        uint256 timestamp;
        string recordType;
        string metadata;
    }

    struct AccessRequest {
        address requester;    // Doctor or insurance provider
        string purpose;       // Purpose for requesting access
        uint256 requestTime;  // When the request was made
        bool isApproved;      // Whether the request is approved
        uint256 validUntil;
    }

    // Patient address => array of their records
    mapping(address => Record[]) private patientRecords;

    // Patient address => requester address => access permission
    mapping(address => mapping(address => bool)) public accessControl;

    // Patient address => requester address => access expiration time
    mapping(address => mapping(address => uint256)) public accessExpiration;

    // Patient address => array of access requests
    mapping(address => AccessRequest[]) private accessRequests;

    // Record hash => record existence verification
    mapping(string => bool) public recordExists;

    // Insurance claim hashes
    mapping(string => bool) public verifiedClaims;

    // Events
    event RecordAdded(address indexed patient, string dataHash, string recordType, uint256 timestamp);
    event AccessRequested(address indexed patient, address indexed requester, string purpose, uint256 timestamp);
    event AccessGranted(address indexed patient, address indexed requester, uint256 validUntil);
    event AccessRevoked(address indexed patient, address indexed requester, uint256 timestamp);
    event ClaimVerified(address indexed patient, address indexed insurer, string claimHash);

    // Add a medical record
    function addRecord(string memory _dataHash, string memory _recordType, string memory _metadata) public {
        patientRecords[msg.sender].push(
            Record(_dataHash, msg.sender, block.timestamp, _recordType, _metadata)
        );
        recordExists[_dataHash] = true;
        emit RecordAdded(msg.sender, _dataHash, _recordType, block.timestamp);
    }

    // Request access to a patient's records
    function requestAccess(address _patient, string memory _purpose) public {
        AccessRequest memory request = AccessRequest(
            msg.sender,
            _purpose,
            block.timestamp,
            false,
            0
        );
        accessRequests[_patient].push(request);
        emit AccessRequested(_patient, msg.sender, _purpose, block.timestamp);
    }

    // Grant access to a requester (doctor or insurance)
    function grantAccess(address _requester, uint256 _validUntil) public {
        require(_validUntil > block.timestamp, "Expiration time must be in the future");

        accessControl[msg.sender][_requester] = true;
        accessExpiration[msg.sender][_requester] = _validUntil;

        emit AccessGranted(msg.sender, _requester, _validUntil);
    }

    // Revoke access from a requester
    function revokeAccess(address _requester) public {
        // Check if there's actually access to revoke
        require(accessControl[msg.sender][_requester], "No access currently granted to revoke");

        // Revoke access
        accessControl[msg.sender][_requester] = false;
        accessExpiration[msg.sender][_requester] = 0;

        emit AccessRevoked(msg.sender, _requester, block.timestamp);
    }

    // Verify insurance claim
    function verifyInsuranceClaim(address _patient, string memory _claimHash) public {
        // Check if requester has valid access
        (bool hasAccess,) = checkAccess(_patient, msg.sender);
        require(hasAccess, "No access rights to verify claim");

        verifiedClaims[_claimHash] = true;
        emit ClaimVerified(_patient, msg.sender, _claimHash);
    }

    // Get patient's records (only if authorized)
    function getRecords(address _patient) public view returns (Record[] memory) {
        (bool hasAccess,) = checkAccess(_patient, msg.sender);
        require(msg.sender == _patient || hasAccess, "Access Denied");

        return patientRecords[_patient];
    }

    // Get pending access requests for a patient
    function getAccessRequests() public view returns (AccessRequest[] memory) {
        return accessRequests[msg.sender];
    }

    // Check if a requester has access to a patient's records
    function checkAccess(address _patient, address _requester) public view returns (bool, uint256) {
        bool hasAccess = accessControl[_patient][_requester];
        uint256 expirationTime = accessExpiration[_patient][_requester];

        // Return whether access is granted and not expired
        return (hasAccess && block.timestamp <= expirationTime, expirationTime);
    }

    // Get raw access control status for debugging
    function getRawAccessStatus(address _patient, address _requester) public view returns (bool, uint256) {
        return (accessControl[_patient][_requester], accessExpiration[_patient][_requester]);
    }

    // Verify if a record exists on the blockchain (data integrity check)
    function verifyRecord(string memory _dataHash) public view returns (bool) {
        return recordExists[_dataHash];
    }

    // Verify if an insurance claim has been approved
    function verifyClaimStatus(string memory _claimHash) public view returns (bool) {
        return verifiedClaims[_claimHash];
    }
}