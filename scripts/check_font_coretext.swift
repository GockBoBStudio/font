// macOS CoreText로 TTF를 열어 글자마다 글리프 존재와 윤곽 bbox를 출력한다.
// 사용: swift scripts/check_font_coretext.swift <ttf> <글자들>
// 글리프가 없거나 윤곽이 비어 있으면 종료 코드 1.
import CoreText
import Foundation

let args = CommandLine.arguments
guard args.count == 3, let data = FileManager.default.contents(atPath: args[1]) else {
    FileHandle.standardError.write("사용: check_font_coretext.swift <ttf> <글자들>\n".data(using: .utf8)!)
    exit(2)
}
guard let descriptor = CTFontManagerCreateFontDescriptorFromData(data as CFData) else {
    print("CoreText가 폰트를 읽지 못함")
    exit(1)
}
let font = CTFontCreateWithFontDescriptor(descriptor, 1000, nil)
print("family: \(CTFontCopyFamilyName(font)), glyphs: \(CTFontGetGlyphCount(font))")

var failed = false
for ch in args[2] {
    let utf16 = Array(String(ch).utf16)
    var glyphs = [CGGlyph](repeating: 0, count: utf16.count)
    let found = CTFontGetGlyphsForCharacters(font, utf16, &glyphs, utf16.count)
    let path = found ? CTFontCreatePathForGlyph(font, glyphs[0], nil) : nil
    let box = path?.boundingBoxOfPath ?? .null
    let ok = found && glyphs[0] != 0 && !box.isEmpty
    failed = failed || !ok
    let bbox = box.isNull ? "-" : String(format: "(%.0f, %.0f, %.0f, %.0f)", box.minX, box.minY, box.maxX, box.maxY)
    print("\(ch) gid=\(glyphs[0]) bbox=\(bbox) \(ok ? "OK" : "실패")")
}
exit(failed ? 1 : 0)
