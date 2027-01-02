import Capacitor
import Foundation
import Photos

/// 완성 영상을 사진 앱에 넣습니다.
@objc(PhotosSavePlugin)
public class PhotosSavePlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "PhotosSavePlugin"
    public let jsName = "PhotosSave"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "saveVideo", returnType: CAPPluginReturnPromise)
    ]

    @objc func saveVideo(_ call: CAPPluginCall) {
        guard let data = call.getString("data"), !data.isEmpty else {
            call.reject("저장할 영상이 없습니다.")
            return
        }
        let filename = call.getString("filename") ?? "Smart-PIC.mp4"
        let ext = (filename as NSString).pathExtension.lowercased()
        guard ext == "mp4" || ext == "mov" else {
            call.reject("사진 앱에는 mp4 영상만 저장할 수 있습니다.")
            return
        }
        guard let bytes = Data(base64Encoded: data) else {
            call.reject("영상 자료를 읽지 못했습니다.")
            return
        }

        let fileURL = FileManager.default.temporaryDirectory.appendingPathComponent(filename)
        do {
            try bytes.write(to: fileURL, options: .atomic)
        } catch {
            call.reject("임시 영상 파일을 만들지 못했습니다.")
            return
        }

        let finish: (Bool, Error?) -> Void = { ok, error in
            try? FileManager.default.removeItem(at: fileURL)
            if ok {
                call.resolve(["saved": true])
            } else {
                call.reject(error?.localizedDescription ?? "사진 앱에 저장하지 못했습니다.")
            }
        }

        let save = {
            PHPhotoLibrary.shared().performChanges({
                PHAssetChangeRequest.creationRequestForAssetFromVideo(atFileURL: fileURL)
            }, completionHandler: finish)
        }

        if #available(iOS 14, *) {
            PHPhotoLibrary.requestAuthorization(for: .addOnly) { status in
                if status == .authorized || status == .limited {
                    save()
                } else {
                    try? FileManager.default.removeItem(at: fileURL)
                    call.reject("사진 앱에 저장하려면 사진 추가를 허용해 주세요.")
                }
            }
        } else {
            PHPhotoLibrary.requestAuthorization { status in
                if status == .authorized {
                    save()
                } else {
                    try? FileManager.default.removeItem(at: fileURL)
                    call.reject("사진 앱에 저장하려면 사진 접근을 허용해 주세요.")
                }
            }
        }
    }
}
