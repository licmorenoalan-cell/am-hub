import Foundation
import CryptoKit

@main enum ReadbackFixture {
    static func main() async throws {
        let payload=Data("placeholder pdf".utf8)
        let hash=SHA256.hash(data:payload).map{String(format:"%02x",$0)}.joined()
        let target=ExistingDraft(id:"9876543210123456789",sender:Binding.address,subject:"Fixture",
                                 name:"fixture.pdf",hash:hash,html:"<p>Fixture &amp; data</p>")
        let wrapped = #"<meta content="text/html;charset=UTF-8" /><div><div style="font-family: Verdana, Arial; font-size: 10pt"><p><span>Fixture</span> &#38; data</p></div></div>"#
        for mode in ["valid","wrapped","wrongID","wrongRecipient","wrongHash","wrongHTML","extraText","hidden"] {
            var calls=0
            do {
                try await readExisting(target,requestedID:mode=="wrongID" ? "43" : target.id,token:"synthetic",request:{ q in
                    calls += 1
                    precondition(q.httpMethod=="GET" && q.httpBody==nil)
                    func json(_ body:Any) throws -> (Data,Int) {
                        (try JSONSerialization.data(withJSONObject:["data":body]),200)
                    }
                    let path=q.url!.path
                    if path.hasSuffix("/folders") { return try json([["folderType":"Drafts","folderId":"12"]]) }
                    if path.hasSuffix("/details") {
                        precondition(path.contains("/"+target.id+"/"))
                        return try json(["messageId":target.id,"folderId":"12","subject":target.subject,
                            "fromAddress":target.sender,"toAddress":mode=="wrongRecipient" ? "other@example.com" : target.sender])
                    }
                    if path.hasSuffix("/attachmentinfo") {
                        return try json(["attachments":[["attachmentName":target.name,"attachmentId":"1"]]])
                    }
                    if path.hasSuffix("/attachments/1") { return (mode=="wrongHash" ? Data("wrong".utf8) : payload,200) }
                    if path.hasSuffix("/content") {
                        let bodies = ["wrapped":wrapped, "wrongHTML":"<p>Altered</p>",
                                      "extraText":wrapped + "<p>Extra</p>",
                                      "hidden":wrapped.replacingOccurrences(of:"10pt",with:"0pt")]
                        return try json(["content":bodies[mode] ?? target.html])
                    }
                    fatalError("unexpected endpoint")
                })
                precondition(["valid","wrapped"].contains(mode) && calls==5)
            } catch let error as ReadbackFailure {
                switch (mode,error) {
                case ("wrongID",.scope): precondition(calls==0)
                case ("wrongRecipient",.metadata),("wrongHash",.bytes),("wrongHTML",.html),
                     ("extraText",.html),("hidden",.html): break
                default: fatalError("unexpected result")
                }
            }
        }
        let table = #"<table border="1"><tbody><tr><td>IVA</td><td><a href="https://example.com/?date=18&amp;tax=iva">Fecha</a></td></tr><tr><td>IIBB</td><td>Sin saldo</td></tr></tbody></table>"#
        precondition(matchesReadbackHTML("<div>"+table+"</div>",table))
        for bad in [
            table.replacingOccurrences(of:"date=18",with:"date=19"),
            table.replacingOccurrences(of:"<td>IVA</td>",with:"<td>IVA </td>"),
            table.replacingOccurrences(of:"</td><td>",with:" "),
            table.replacingOccurrences(of:"<td>IVA</td>",with:#"<td colspan="2">IVA</td>"#),
            table.replacingOccurrences(of:"<a href",with:#"<a onclick="x()" href"#),
            "<!DOCTYPE fixture><div>"+table+"</div>",
            "<div><img src=\"https://example.com/track\"/>"+table+"</div>"
        ] { precondition(!matchesReadbackHTML(bad,table)) }
        precondition(!matchesReadbackHTML("<p>Uno</p><p>Dos</p>","<p>Uno Dos</p>"))
        precondition(!matchesReadbackHTML("<p>Fixture</p><p>Extra</p>","<p>Fixture</p>"))
        let schedule = #"<table><tbody><tr><td>IVA</td><td>18/12</td><td><a href="https://example.com/vep-a">VEP</a></td><td><a href="https://example.com/date-a">Calendario</a></td></tr><tr><td>IIBB</td><td>21/12</td><td><a href="https://example.com/vep-b">VEP</a></td><td><a href="https://example.com/date-b">Calendario</a></td></tr></tbody></table>"#
        for prefix in ["vep","date"] {
            let swapped = schedule.replacingOccurrences(of:prefix+"-a",with:"__test__")
                .replacingOccurrences(of:prefix+"-b",with:prefix+"-a")
                .replacingOccurrences(of:"__test__",with:prefix+"-b")
            precondition(!matchesReadbackHTML(swapped,schedule))
        }
        precondition(!matchesReadbackHTML(schedule.replacingOccurrences(of:"18/12",with:""),schedule))
        precondition(!matchesReadbackHTML(schedule.replacingOccurrences(of:">IVA<",with:"><"),schedule))
        precondition(!matchesReadbackHTML("<div hidden=\"hidden\">"+schedule+"</div>",schedule))
        print("Readback fixtures passed: wrappers, exact text, row and link integrity, GET only")
    }
}
