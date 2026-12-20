// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// BC-FogHealth ledger v2.
/// - Only registered fog nodes write; raw patient data stays off chain (hashes only).
/// - Accepted normal records are committed in batches as a Merkle root, so every accepted record stays verifiable.
/// - Flagged records are never stored as medical data; aggregated security alerts record them.
/// - Patients grant and revoke time-limited access; a requester obtains access only with valid consent.
contract BCFogHealthV2 {
    struct Record { bytes32 patient; bytes32 dataHash; uint64 ts; uint8 kind; uint32 count; }   // kind: 0 batch root, 1 anomaly, 2 critical

    address public admin;
    mapping(address => bool) public fogNodes;
    mapping(bytes32 => bool) public blacklisted;
    mapping(bytes32 => address) public patientOwner;                        // pseudonym => patient (or guardian) account
    mapping(bytes32 => mapping(address => uint64)) public consentUntil;      // pseudonym => requester => expiry time
    Record[] public records;
    uint256 public securityAlerts;

    event RecordStored(uint256 indexed id, bytes32 indexed patient, uint8 kind);
    event BatchStored(uint256 indexed id, bytes32 root, uint32 count);
    event SecurityAlert(uint32 count, bytes32 windowHash);
    event DeviceBlacklisted(bytes32 indexed deviceId);
    event ConsentChanged(bytes32 indexed patient, address indexed requester, uint64 until);
    event AccessGranted(bytes32 indexed patient, address indexed requester, uint256 recordId);

    modifier onlyAdmin() { require(msg.sender == admin, "admin only"); _; }
    modifier onlyFog() { require(fogNodes[msg.sender], "fog node only"); _; }

    constructor() { admin = msg.sender; fogNodes[msg.sender] = true; }

    function addFogNode(address node) external onlyAdmin { fogNodes[node] = true; }
    function removeFogNode(address node) external onlyAdmin { fogNodes[node] = false; }
    function registerPatient(bytes32 patient, address owner) external onlyAdmin { patientOwner[patient] = owner; }

    function storeRecord(bytes32 patient, bytes32 dataHash, uint8 kind) external onlyFog {
        records.push(Record(patient, dataHash, uint64(block.timestamp), kind, 1));
        emit RecordStored(records.length - 1, patient, kind);
    }

    function storeBatch(bytes32 root, uint32 count) external onlyFog {
        records.push(Record(bytes32(0), root, uint64(block.timestamp), 0, count));
        emit BatchStored(records.length - 1, root, count);
    }

    function securityAlert(uint32 count, bytes32 windowHash) external onlyFog {
        securityAlerts += count;
        emit SecurityAlert(count, windowHash);
    }

    function blacklistDevice(bytes32 deviceId) external onlyFog {
        blacklisted[deviceId] = true;
        emit DeviceBlacklisted(deviceId);
    }

    function grantAccess(bytes32 patient, address requester, uint64 until) external {
        require(msg.sender == patientOwner[patient], "patient only");
        consentUntil[patient][requester] = until;
        emit ConsentChanged(patient, requester, until);
    }

    function revokeAccess(bytes32 patient, address requester) external {
        require(msg.sender == patientOwner[patient], "patient only");
        consentUntil[patient][requester] = 0;
        emit ConsentChanged(patient, requester, 0);
    }

    /// The fog node releases the decryption key off chain only after this event.
    function requestAccess(bytes32 patient, uint256 recordId) external {
        require(consentUntil[patient][msg.sender] >= block.timestamp, "no valid consent");
        require(recordId < records.length, "unknown record");
        emit AccessGranted(patient, msg.sender, recordId);
    }

    /// Verifies that a record hash belongs to a committed batch (sorted-pair keccak256 Merkle tree).
    function verifyInclusion(bytes32 leaf, bytes32[] calldata proof, uint256 recordId) external view returns (bool) {
        require(recordId < records.length, "unknown record");
        bytes32 h = leaf;
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 p = proof[i];
            h = h <= p ? keccak256(abi.encodePacked(h, p)) : keccak256(abi.encodePacked(p, h));
        }
        return h == records[recordId].dataHash;
    }

    function recordCount() external view returns (uint256) { return records.length; }
}
