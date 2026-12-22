#if FIXTURE
import Foundation
import CryptoKit
import SQLite3

// Only the test harness owns the authenticated-backend side of this adapter.
// No production credentials, HTTP endpoint or writable browser surface.
struct FixtureApprovalBackend {
    let path: String

    private func transaction<T>(_ action: (OpaquePointer) throws -> T) throws -> T {
        var db: OpaquePointer?
        let result = sqlite3_open(path, &db)
        guard result == SQLITE_OK, let db else {
            if let db { sqlite3_close(db) }
            throw DraftFailure.journal
        }
        defer { sqlite3_close(db) }
        sqlite3_busy_timeout(db, 5000)
        func exec(_ sql: String) throws {
            guard sqlite3_exec(db,sql,nil,nil,nil) == SQLITE_OK else { throw DraftFailure.journal }
        }
        try exec("BEGIN IMMEDIATE")
        do {
            try exec("CREATE TABLE IF NOT EXISTS fixture_approval (id TEXT PRIMARY KEY, manifest TEXT NOT NULL)")
            try exec("CREATE TABLE IF NOT EXISTS fixture_dispatch_claim (id TEXT PRIMARY KEY,"
                     + " revision TEXT NOT NULL, agenda INTEGER NOT NULL, status TEXT NOT NULL)")
            let value = try action(db)
            try exec("COMMIT")
            return value
        } catch {
            try? exec("ROLLBACK")
            throw error
        }
    }

    private struct Record: Codable {
        let obligation: String
        let revision: String
        let agenda: Int
        let scheduled: Date
        let until: Date
        let revoked: Bool
        let payload: Data
    }

    private func query<T>(_ db: OpaquePointer,_ sql: String,_ parameters: [String],
                          _ action: (OpaquePointer) throws -> T) throws -> T {
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db,sql,-1,&stmt,nil) == SQLITE_OK, let stmt else { throw DraftFailure.journal }
        defer { sqlite3_finalize(stmt) }
        for (index,value) in parameters.enumerated() {
            guard sqlite3_bind_text(stmt,Int32(index+1),value,-1,
                                   unsafeBitCast(-1,to:sqlite3_destructor_type.self)) == SQLITE_OK
            else { throw DraftFailure.journal }
        }
        return try action(stmt)
    }

    func seed(_ payload: Data, job: DraftJob, agenda: Int, scheduled: Date, until: Date) throws {
        let record = Record(obligation:job.obligation,revision:job.revision,agenda:agenda,
                            scheduled:scheduled,until:until,revoked:false,payload:payload)
        let manifest = try JSONEncoder().encode(record).base64EncodedString()
        try transaction { db in
            try query(db,"INSERT INTO fixture_approval VALUES (?,?)",[job.obligation,manifest]) {
                guard sqlite3_step($0) == SQLITE_DONE else { throw DraftFailure.journal }
            }
        }
    }

    private func read(_ db: OpaquePointer, _ obligation: String) throws -> Record {
        try query(db,"SELECT manifest FROM fixture_approval WHERE id=?",[obligation]) {
            guard sqlite3_step($0) == SQLITE_ROW,
                  let row = sqlite3_column_text($0,0),
                  let data = Data(base64Encoded:String(cString:row))
            else { throw DraftFailure.approval }
            return try JSONDecoder().decode(Record.self,from:data)
        }
    }

    func revoke(_ obligation: String) throws {
        try transaction { db in
            let row = try read(db,obligation)
            let revoked = Record(obligation:row.obligation,revision:row.revision,agenda:row.agenda,
                                 scheduled:row.scheduled,until:row.until,revoked:true,payload:row.payload)
            let updated = try JSONEncoder().encode(revoked).base64EncodedString()
            try query(db,"UPDATE fixture_approval SET manifest=? WHERE id=?",[updated,obligation]) {
                guard sqlite3_step($0) == SQLITE_DONE,sqlite3_changes(db) == 1 else { throw DraftFailure.journal }
            }
        }
    }

    // Only accept the identifiers; destination, PDFs and scope come from backend storage.
    func authorize(_ obligation: String, revision: String, agenda: Int, now: Date,
                   key: Curve25519.Signing.PrivateKey) throws -> Data {
        try transaction { db in
            let row = try read(db,obligation)
            guard row.revision == revision else { throw DraftFailure.approval }
            let approval = DraftApproval(obligation:row.obligation,revision:row.revision,
                payloadHash:SHA256.hash(data:row.payload),agendaRevision:row.agenda,
                scheduledAt:row.scheduled,validUntil:row.until,revoked:row.revoked)
            return try issueDraftEnvelope(row.payload,approval:approval,agendaRevision:agenda,now:now,key:key)
        }
    }

    func revalidate(_ job: DraftJob, agenda: Int, now: Date,
                    key: Curve25519.Signing.PrivateKey) throws {
        let current = try authorize(job.obligation,revision:job.revision,agenda:agenda,now:now,key:key)
        let decision = try DraftJob.validated(current,now:now,publicKey:key.publicKey.rawRepresentation)
        guard decision.contentSeal == job.contentSeal, decision.expiresAt == job.expiresAt else {
            throw DraftFailure.approval
        }
    }

    /// Claim issuance and current approval in one transaction. A returned
    /// envelope is not replayable as a new dispatch on restart.
    func claim(_ obligation: String, revision: String, agenda: Int, now: Date,
               key: Curve25519.Signing.PrivateKey, afterInsert: () throws -> Void = {}) throws -> Data? {
        try transaction { db in
            let row = try read(db,obligation)
            guard row.revision == revision, row.agenda == agenda, !row.revoked,
                  now >= row.scheduled, now < row.until else { throw DraftFailure.approval }
            let existing = try query(db,"SELECT revision,agenda FROM fixture_dispatch_claim WHERE id=?",
                                     [obligation]) { stmt -> Bool in
                switch sqlite3_step(stmt) {
                case SQLITE_DONE: return false
                case SQLITE_ROW:
                    guard let prior = sqlite3_column_text(stmt,0), String(cString:prior) == revision,
                          sqlite3_column_int64(stmt,1) == Int64(agenda) else { throw DraftFailure.conflict }
                    return true
                default: throw DraftFailure.journal
                }
            }
            if existing { return nil }
            let approval = DraftApproval(obligation:row.obligation,revision:row.revision,
                payloadHash:SHA256.hash(data:row.payload),agendaRevision:row.agenda,
                scheduledAt:row.scheduled,validUntil:row.until,revoked:row.revoked)
            let envelope = try issueDraftEnvelope(row.payload,approval:approval,agendaRevision:agenda,now:now,key:key)
            try query(db,"INSERT INTO fixture_dispatch_claim VALUES (?,?,?,'claimed')",
                      [obligation,revision,String(agenda)]) {
                guard sqlite3_step($0) == SQLITE_DONE else { throw DraftFailure.journal }
            }
            // Test a crash/error between INSERT and COMMIT without a side effect.
            try afterInsert()
            return envelope
        }
    }
}
#endif
