import CoreText
import UIKit

/// 앱 안 미리보기용 폰트 로딩. 메모리의 TTF 바이트로 바로 만들며 시스템 등록(Fonts entitlement)과는 별개다.
enum FontPreview {
    enum LoadError: Error { case invalidFont }

    static func makeFont(data: Data, size: CGFloat) throws -> UIFont {
        guard let descriptor = CTFontManagerCreateFontDescriptorFromData(data as CFData) else {
            throw LoadError.invalidFont
        }
        return CTFontCreateWithFontDescriptor(descriptor, size, nil) as UIFont
    }
}
