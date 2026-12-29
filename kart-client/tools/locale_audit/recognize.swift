// Offline check, run from kart-client. Pass a JSON object of asset key to source path, and an output path.
// Small controls are laid out on a contrasting atlas before recognition so tiny glyphs stay legible.
import Foundation
import Vision
import ImageIO

let args = CommandLine.arguments
let jobs = try JSONDecoder().decode([String:String].self, from: Data(contentsOf: URL(fileURLWithPath:args[1])))
let out = URL(fileURLWithPath:args[2])
var result = [String:[[Any]]]()
var boxes = [(name:String, rect:CGRect, zoom:Double)]()
let size = 1800
let ctx = CGContext(data:nil, width:size, height:size, bitsPerComponent:8, bytesPerRow:0, space:CGColorSpaceCreateDeviceRGB(), bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
var x = 20, y = 20, bottom = 20, right = 20, sheets = 0
let languages = args.count>3 ? args[3].components(separatedBy:",") : ["zh-Hans","en-US"]
func reset() {
    ctx.setFillColor(gray:0.28,alpha:1)
    ctx.fill(CGRect(x:0,y:0,width:size,height:size))
    x=20; y=20; bottom=20; right=20; boxes.removeAll()
}
func save() throws {
    try JSONSerialization.data(withJSONObject:result,options:[.sortedKeys,.withoutEscapingSlashes]).write(to:out,options:.atomic)
    print("Scanned",result.count,"of",jobs.count)
    fflush(stdout)
}
func flush() throws {
    if boxes.isEmpty { return }
    try autoreleasepool {
        let width = min(size, max(128,right+20)), height = min(size,max(128,bottom+20))
        let image = ctx.makeImage()!.cropping(to:CGRect(x:0,y:0,width:width,height:height))!
        let req = VNRecognizeTextRequest()
        req.revision = VNRecognizeTextRequestRevision2
        req.usesCPUOnly = true
        req.recognitionLevel = .accurate
        req.recognitionLanguages = languages
        req.minimumTextHeight = 0.006
        req.usesLanguageCorrection = false
        do { try VNImageRequestHandler(cgImage:image,options:[:]).perform([req]) } catch {print("ERROR",error,boxes.first!.name); fflush(stdout); throw error}
        for obs in req.results ?? [] {
            guard let candidate = obs.topCandidates(1).first else {continue}
            let f = obs.boundingBox
            let line = CGRect(x:f.minX*Double(width), y:(1-f.maxY)*Double(height),width:f.width*Double(width),height:f.height*Double(height))
            guard let b=boxes.max(by: { a,c in a.rect.intersection(line).width*a.rect.intersection(line).height < c.rect.intersection(line).width*c.rect.intersection(line).height }), b.rect.intersects(line) else {continue}
            func q(_ n:Double)->Int {Int((n/b.zoom).rounded())}
            result[b.name,default:[]].append([candidate.string,q(line.minX-b.rect.minX),q(line.minY-b.rect.minY),q(line.width),q(line.height),candidate.confidence])
        }
    }
    sheets += 1
    if sheets % 8 == 1 { try save() }
    reset()
}
reset()
let order = ["entry","ui","season","events","garage","lottery","social","myroom","school","touch","city","solo","map","tacho","emblems"]
func rank(_ s:String)->Int { order.firstIndex(of:String(s.split(separator:"/").first!)) ?? 100 }
let sorted = jobs.keys.sorted {a,b in rank(a)==rank(b) ? a<b : rank(a)<rank(b)}
for name in sorted {
    try autoreleasepool {
        let url=URL(fileURLWithPath: jobs[name]!)
        guard let src = CGImageSourceCreateWithURL(url as CFURL,nil), let image=CGImageSourceCreateImageAtIndex(src,0,nil) else {throw CocoaError(.fileReadCorruptFile)}
        let factor = min(1750.0/Double(max(image.width,image.height)),image.height < 70 ? 3 : (image.height < 230 ? 2 : 1.35))
        let w=Int(Double(image.width)*factor), h=Int(Double(image.height)*factor)
        if x+w>size-20 {x=20; y=bottom+22}
        if y+h>size-20 {try flush()}
        result[name]=[]
        if image.height < 7 || image.width < 7 { return }
        ctx.draw(image,in:CGRect(x:x,y:size-y-h,width:w,height:h))
        boxes.append((name,CGRect(x:x,y:y,width:w,height:h),factor))
        right=max(right,x+w); x+=w+34; bottom=max(bottom,y+h)
    }
}
try flush()
try save()
