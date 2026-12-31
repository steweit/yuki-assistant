// Yukikoe — Apple Vision OCR, based on the separately tested native adapter.
// stdin only, no temporary document/image files. Output: bounded JSON.
import Foundation
import CoreGraphics
import ImageIO
import Vision
import Darwin

struct PageResult: Codable {
    let page: Int
    let status: String
    let text: String
}
struct Output: Codable {
    let pages: [PageResult]
}
enum OCRError: Error {
    case invalid
}
func readBounded(_ limit: Int) throws -> Data {
    var data = Data()
    while let chunk = try FileHandle.standardInput.read(upToCount: min(65536, limit + 1 - data.count)), !chunk.isEmpty {
        data.append(chunk)
        if data.count > limit { throw OCRError.invalid }
    }
    guard !data.isEmpty else { throw OCRError.invalid }
    return data
}
func recognize(_ image: CGImage, _ languages: [String], _ page: Int, _ budget: inout Int) throws -> PageResult {
    guard image.width > 0, image.height > 0,
          image.width <= 2400, image.height <= 2400,
          image.width * image.height <= 5_760_000 else { throw OCRError.invalid }
    guard budget > 0 else { return PageResult(page: page, status: "limit", text: "") }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    let supported = try request.supportedRecognitionLanguages()
    let selected = languages.filter { supported.contains($0) }
    guard selected.count == languages.count, !selected.isEmpty else { throw OCRError.invalid }
    request.recognitionLanguages = selected
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    var lines: [String] = []
    var truncated = false
    for obs in request.results ?? [] {
        guard let value = obs.topCandidates(1).first?.string, !value.isEmpty else { continue }
        // Bounded Unicode scalars, including separators. No invented substitutions.
        let scalars = value.unicodeScalars
        let available = max(0, budget - 1)
        if scalars.count > available {
            if available > 0 {
                var partial = ""
                partial.unicodeScalars.append(contentsOf: scalars.prefix(available))
                lines.append(partial)
            }
            budget = 0
            truncated = true
            break
        }
        lines.append(value)
        budget -= scalars.count + 1
    }
    let text = lines.joined(separator: "\n")
    return PageResult(page: page, status: truncated ? "limit" : (text.isEmpty ? "empty" : "ok"), text: text)
}
func render(_ page: CGPDFPage) throws -> CGImage {
    let box = page.getBoxRect(.cropBox)
    guard box.width.isFinite, box.height.isFinite, box.width > 0, box.height > 0 else { throw OCRError.invalid }
    let rotated = abs(page.rotationAngle) % 180 == 90
    let w = rotated ? box.height : box.width
    let h = rotated ? box.width : box.height
    let scale = 2400.0 / max(w, h)
    guard scale.isFinite else { throw OCRError.invalid }
    let width = Int(max(1, min(2400, (w * scale).rounded())))
    let height = Int(max(1, min(2400, (h * scale).rounded())))
    guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                              bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { throw OCRError.invalid }
    let rect = CGRect(x: 0, y: 0, width: CGFloat(width), height: CGFloat(height))
    ctx.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
    ctx.fill(rect)
    ctx.concatenate(page.getDrawingTransform(.cropBox, rect: rect, rotate: 0, preserveAspectRatio: true))
    ctx.drawPDFPage(page)
    guard let image = ctx.makeImage() else { throw OCRError.invalid }
    return image
}
do {
    // Don't retain a crash dump containing private document bytes.
    var limits = rlimit(rlim_cur: 0, rlim_max: 0)
    _ = setrlimit(RLIMIT_CORE, &limits)
    let args = CommandLine.arguments
    guard args.count == 4, ["image", "pdf"].contains(args[1]) else { throw OCRError.invalid }
    let langs = args[2].split(separator: ",").map(String.init)
    guard !langs.isEmpty, langs.count <= 3,
          langs.allSatisfy({ ["ja-JP", "it-IT", "en-US"].contains($0) }),
          Set(langs).count == langs.count else { throw OCRError.invalid }
    let bytes = try readBounded(args[1] == "pdf" ? 10 * 1024 * 1024 : 4 * 1024 * 1024)
    var budget = 12000
    var results: [PageResult] = []
    if args[1] == "image" {
        guard args[3] == "0",
              let source = CGImageSourceCreateWithData(bytes as CFData, nil),
              CGImageSourceGetCount(source) == 1,
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw OCRError.invalid }
        results.append(try recognize(image, langs, 0, &budget))
    } else {
        let pages = args[3].split(separator: ",").compactMap { Int($0) }
        guard !pages.isEmpty, pages.count <= 4, Set(pages).count == pages.count,
              let provider = CGDataProvider(data: bytes as CFData),
              let pdf = CGPDFDocument(provider), !pdf.isEncrypted else { throw OCRError.invalid }
        for number in pages {
            let item: PageResult = autoreleasepool {
                do {
                    guard number > 0, number <= pdf.numberOfPages, let page = pdf.page(at: number) else { throw OCRError.invalid }
                    return try recognize(render(page), langs, number, &budget)
                } catch { return PageResult(page: number, status: "error", text: "") }
            }
            results.append(item)
        }
    }
    let out = try JSONEncoder().encode(Output(pages: results))
    FileHandle.standardOutput.write(out)
} catch {
    // No filenames, OS parser diagnostics or private text in stderr.
    exit(1)
}
