import Foundation
import CryptoKit

// An approval record is trusted input from a future private backend. It
// cannot be inferred from the worker request or a visible card.
struct DraftApproval {
    let obligation: String
    let revision: String
    let payloadHash: SHA256.Digest
    let agendaRevision: Int
    let scheduledAt: Date
    let validUntil: Date
    let revoked: Bool
}

func issueDraftEnvelope(_ payload: Data, approval: DraftApproval, agendaRevision: Int,
                        now: Date, key: Curve25519.Signing.PrivateKey) throws -> Data {
    guard !approval.revoked, agendaRevision > 0, agendaRevision == approval.agendaRevision,
          now >= approval.scheduledAt, now < approval.validUntil,
          SHA256.hash(data:payload) == approval.payloadHash else { throw DraftFailure.approval }
    let signature = try key.signature(for: payload)
    let envelope = try JSONSerialization.data(withJSONObject: [
        "payload":payload.base64EncodedString(),"signature":signature.base64EncodedString()])
    let job = try DraftJob.validated(envelope,now:now,publicKey:key.publicKey.rawRepresentation)
    guard job.obligation == approval.obligation, job.revision == approval.revision,
          Double(job.expiresAt) <= approval.validUntil.timeIntervalSince1970
    else { throw DraftFailure.approval }
    return envelope
}
